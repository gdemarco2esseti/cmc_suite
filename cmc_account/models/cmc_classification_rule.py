import re
from collections import defaultdict
from datetime import date

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_start

FAR = date(9999, 12, 31)


def _check_centers_company(env, pairs):
    """Refuse a destination of another company BEFORE the write: the core check_company says it later, in other words."""
    pairs = [(center_id, company_id) for center_id, company_id in pairs if center_id and company_id]
    # why sudo: the center of another company is not readable by a user who sees one company only
    centers = env["account.analytic.account"].sudo().browse([center_id for center_id, _company in pairs])
    companies = dict(pairs)
    if any(center.company_id and center.company_id.id != companies[center.id] for center in centers):
        raise ValidationError(env._("The center belongs to another company"))


class CmcClassificationRule(models.Model):
    _name = "cmc.classification.rule"
    _description = "CMC Cost Classification Rule"
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True
    )

    # --- match criteria (blank = wildcard; AND across the set ones) ---
    #
    # ondelete="cascade" on every criterion is deliberate. With the ORM default
    # ('set null') PostgreSQL blanks the column without the ORM noticing, so
    # _check_has_criterion -- an @api.constrains -- never re-fires and the rule
    # survives with every criterion empty. _matches() then returns True for
    # EVERY line: deleting or merging one account would silently reclassify the
    # whole cost base. A rule whose only criterion is gone has no reason to live.
    general_account_id = fields.Many2one(
        "account.account", string="Financial Account", ondelete="cascade"
    )
    account_code_prefix = fields.Char(
        help="Match if the financial account code starts with this prefix."
    )
    product_category_id = fields.Many2one("product.category", ondelete="cascade")
    partner_id = fields.Many2one("res.partner", ondelete="cascade")
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", check_company=True,
        ondelete="cascade",
    )

    journal_id = fields.Many2one("account.journal", string="Journal", ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Product", ondelete="cascade")
    label = fields.Char(help="Matches when the label of the line contains this text (case-insensitive).")

    # --- routing of the general ledger lines without distribution (FS-0106, DL-038) ---
    code = fields.Char(index="btree_not_null")
    rule_type = fields.Selection(
        selection=[("account", "By account"), ("split", "Fixed percentage split")], required=True, default="account",
    )
    destination_id = fields.Many2one(
        "account.analytic.account", string="Destination", check_company=True, ondelete="restrict",
        help="Center (or job) that receives the share of the line the accountant did not distribute.",
    )
    split_line_ids = fields.One2many("cmc.classification.rule.split", "rule_id", string="Split")
    date_from = fields.Date(string="Valid From")
    date_to = fields.Date(string="Valid To")
    classified_count = fields.Integer(string="Classified Lines", compute="_compute_classified", groups="cmc_base.group_cmc_user")
    classified_amount = fields.Monetary(
        string="Classified Amount", compute="_compute_classified", currency_field="currency_id", groups="cmc_base.group_cmc_user",
    )
    currency_id = fields.Many2one("res.currency", compute="_compute_currency_id")

    # --- assignments (fill-only on the line, see _cmc_auto_classify) ---
    cmc_behavior = fields.Selection(
        [("fixed", "Fixed"), ("variable", "Variable"), ("semi_variable", "Semi-variable")]
    )
    cmc_directness = fields.Selection([("direct", "Direct"), ("indirect", "Indirect")])
    cmc_cost_element_id = fields.Many2one("cmc.cost.element")

    @api.depends("company_id")
    def _compute_currency_id(self):
        for rule in self:
            rule.currency_id = (rule.company_id or self.env.company).currency_id

    @api.depends_context("allowed_company_ids")
    def _compute_classified(self):
        # the lines of the open months only: a closed month is history, not what the rule does today
        # why sudo: the figure is an aggregate of the CdG lines, shown to whoever reads the rule
        rows = self.env["account.analytic.line"].sudo()._read_group(
            Domain("cmc_rule_id", "in", self.ids) & Domain("company_id", "in", self.env.companies.ids),
            ["cmc_rule_id", "company_id", "date:month"], ["__count", "amount:sum"],
        )
        closed = self.env["cmc.control.period"]._cmc_closed_keys([(company.id, False, month) for _rule, company, month, _n, _a in rows])
        count, amount = defaultdict(int), defaultdict(float)
        for rule, company, month, lines, total in rows:
            if (company.id, False, month_start(month)) not in closed:
                count[rule.id] += lines
                amount[rule.id] -= total
        for rule in self:
            rule.classified_count = count[rule.id]
            rule.classified_amount = amount[rule.id]

    @api.constrains(
        "general_account_id", "account_code_prefix",
        "product_category_id", "partner_id", "center_id", "journal_id", "product_id", "label",
    )
    def _check_has_criterion(self):
        for rule in self:
            if not any((
                rule.general_account_id, rule.account_code_prefix,
                rule.product_category_id, rule.partner_id, rule.center_id,
                rule.journal_id, rule.product_id, rule.label,
            )):
                raise ValidationError(self.env._(
                    "Classification rule '%s' must set at least one match "
                    "criterion, otherwise it matches every cost line.",
                    rule.name,
                ))

    @api.constrains("cmc_cost_element_id")
    def _check_cmc_nature_not_figurative(self):
        if any(rule.cmc_cost_element_id.cmc_kind == "figurative" for rule in self):
            raise self.env["cmc.cost.element"]._cmc_figurative_gl_error()

    @api.constrains("rule_type", "split_line_ids")
    def _check_split_total(self):
        for rule in self.filtered(lambda r: r.rule_type == "split"):
            total = sum(rule.split_line_ids.mapped("percentage"))
            if abs(total - 100.0) > 0.005:
                raise ValidationError(self.env._(
                    "The split percentages add up to %(total)s%%: they must add up to 100%%.", total="%g" % round(total, 2),
                ))

    @api.model_create_multi
    def create(self, vals_list):
        company = self.env.company.id
        _check_centers_company(self.env, [
            (vals.get("destination_id"), vals["company_id"] if "company_id" in vals else company) for vals in vals_list
        ])
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() & {"destination_id", "company_id"}:
            _check_centers_company(self.env, [
                (vals["destination_id"] if "destination_id" in vals else rule.destination_id.id,
                 vals["company_id"] if "company_id" in vals else rule.company_id.id)
                for rule in self
            ])
        return super().write(vals)

    @api.constrains("destination_id", "split_line_ids")
    def _check_destination(self):
        for rule in self:
            for center in rule.destination_id | rule.split_line_ids.destination_id:
                if center._cmc_is_summary_only():
                    raise ValidationError(self.env._(
                        "Center %(center)s only sums its children and receives no cost: choose a child center.",
                        center=center.display_name,
                    ))

    def _cmc_routes(self):
        """The rule sends the undistributed share somewhere (DL-038); the other rules only fill attributes."""
        self.ensure_one()
        return bool(self.destination_id or self.split_line_ids or self.rule_type not in ("account", "split"))

    def _cmc_criteria_overlap(self, other):
        """True when a line could match both rules: every criterion is empty in one of them or compatible."""
        for fname in ("general_account_id", "product_category_id", "partner_id", "center_id", "journal_id", "product_id"):
            if self[fname] and other[fname] and self[fname] != other[fname]:
                return False
        if self.label and other.label and self.label.lower() not in other.label.lower() and other.label.lower() not in self.label.lower():
            return False
        for rule, peer in ((self, other), (other, self)):
            prefixes = rule._cmc_prefixes()
            if prefixes and peer.general_account_id and not peer.general_account_id.code.startswith(prefixes):
                return False
        mine, theirs = self._cmc_prefixes(), other._cmc_prefixes()
        if mine and theirs and not any(a.startswith(b) or b.startswith(a) for a in mine for b in theirs):
            return False
        return True

    def _cmc_prefixes(self):
        return tuple(prefix.strip() for prefix in re.split(r"[,;]", self.account_code_prefix or "") if prefix.strip())

    @api.constrains(
        "active", "sequence", "company_id", "date_from", "date_to", "rule_type", "destination_id", "split_line_ids",
        "general_account_id", "account_code_prefix", "product_category_id", "partner_id", "center_id", "journal_id",
        "product_id", "label",
    )
    def _check_overlap(self):
        routing = self.filtered(lambda r: r.active and r._cmc_routes())
        if not routing:
            return
        # why sudo: the overlap is judged on every rule of the company, whoever the user can see
        others = self.sudo().search(
            Domain("active", "=", True) & Domain("sequence", "in", routing.mapped("sequence"))
        ).filtered(lambda r: r._cmc_routes())
        for rule in routing.sudo():
            for other in others:
                if (
                    other == rule or other.sequence != rule.sequence or other.company_id != rule.company_id
                    or (other.date_from or date.min) > (rule.date_to or FAR) or (rule.date_from or date.min) > (other.date_to or FAR)
                    or not rule._cmc_criteria_overlap(other)
                ):
                    continue
                raise ValidationError(self.env._(
                    "Rule %(rule)s overlaps %(other)s with the same priority %(priority)s: change the priority.",
                    rule=rule.code or rule.name, other=other.code or other.name, priority=rule.sequence,
                ))

    def _matches_move_line(self, move_line, day=None):
        """Pure-Python match of a journal item (the undistributed share of a cost line) at its reference date (DL-054)."""
        self.ensure_one()
        if self.center_id:
            # the residue has no center: a criterion on the center never routes it
            return False
        day = day or move_line.date
        if (self.date_from and day < self.date_from) or (self.date_to and day > self.date_to):
            return False
        account = move_line.account_id
        if self.general_account_id and self.general_account_id != account:
            return False
        prefixes = self._cmc_prefixes()
        if prefixes and not (account.code or "").startswith(prefixes):
            return False
        category = move_line.product_id.categ_id
        if self.product_category_id and not (category and category.parent_path.startswith(self.product_category_id.parent_path)):
            return False
        if self.partner_id and self.partner_id != move_line.partner_id:
            return False
        if self.journal_id and self.journal_id != move_line.journal_id:
            return False
        if self.product_id and self.product_id != move_line.product_id:
            return False
        return not self.label or self.label.lower() in (move_line.name or "").lower()

    def _matches(self, line, center=None):
        """Pure-Python match. ``center`` may be precomputed by the caller to
        avoid re-evaluating the non-stored ``cmc_center_id`` per rule."""
        self.ensure_one()
        if self.general_account_id and self.general_account_id != line.general_account_id:
            return False
        prefixes = self._cmc_prefixes()
        if prefixes and not (line.general_account_id.code or "").startswith(prefixes):
            return False
        if self.product_category_id and not (
            line.product_id.categ_id
            and line.product_id.categ_id.parent_path.startswith(self.product_category_id.parent_path)
        ):
            return False
        if self.partner_id and self.partner_id != line.partner_id:
            return False
        if (self.date_from and line.date < self.date_from) or (self.date_to and line.date > self.date_to):
            return False
        if self.journal_id and self.journal_id != line.move_line_id.journal_id:
            return False
        if self.product_id and self.product_id != line.product_id:
            return False
        if self.label and self.label.lower() not in (line.name or "").lower():
            return False
        if self.center_id:
            if center is None:
                center = line.cmc_center_id
            if self.center_id != center:
                return False
        return True

    @api.model
    def _rules_for_company(self, company):
        """Rules applicable to ``company``: its own plus its parents' plus the
        company-less ones.

        No sudo. Classification rules are non-sensitive configuration and every
        internal user has a read-only ACL row on them, so the record rule in
        security/cmc_account_security.xml stays the single security boundary
        and cannot drift from a hand-written sudo domain. The domain below is a
        BUSINESS filter (only the rules of the line's own company may classify
        it), not a security one.
        """
        return self.with_company(company).search(
            ["|", ("company_id", "=", False), ("company_id", "parent_of", company.id)]
        )


class CmcClassificationRuleSplit(models.Model):
    _name = "cmc.classification.rule.split"
    _description = "Classification Rule Split Line"
    _order = "rule_id, id"
    _check_company_auto = True

    rule_id = fields.Many2one("cmc.classification.rule", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="rule_id.company_id", store=True, index=True)
    destination_id = fields.Many2one("account.analytic.account", string="Destination", required=True, check_company=True, ondelete="restrict")
    percentage = fields.Float(required=True, digits=(16, 2))

    @api.model_create_multi
    def create(self, vals_list):
        rules = self.env["cmc.classification.rule"].browse([vals["rule_id"] for vals in vals_list if vals.get("rule_id")])
        companies = {rule.id: rule.company_id.id for rule in rules}
        _check_centers_company(self.env, [(vals.get("destination_id"), companies.get(vals.get("rule_id"))) for vals in vals_list])
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() & {"destination_id", "rule_id"}:
            rules = self.env["cmc.classification.rule"].browse(vals["rule_id"]) if vals.get("rule_id") else None
            _check_centers_company(self.env, [
                (vals["destination_id"] if "destination_id" in vals else split.destination_id.id,
                 (rules or split.rule_id).company_id.id)
                for split in self
            ])
        return super().write(vals)
