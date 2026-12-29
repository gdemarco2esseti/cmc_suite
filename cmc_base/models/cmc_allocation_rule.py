from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, format_date

from .cmc_utils import month_end, month_start

VERSION_FLAGS = {
    False: "use_actual", "budget": "use_budget", "forecast": "use_forecast", "standard": "use_standard", "simulation": "use_simulation",
}


class CmcRuleMixin(models.AbstractModel):
    """What a localization rule and a closing rule share (FS-0201, FS-0203): the criterion that justifies the base, the
    validity by month and by version, and the lock of a rule a confirmed run was computed with."""

    _name = "cmc.rule.mixin"
    _description = "CMC allocation rule"
    _inherit = ["mail.thread"]
    _order = "sequence, id"

    # field of cmc.closing.quota that points to this rule
    _cmc_quota_field = None
    # what may still change once a confirmed run read the rule: nothing here moves a figure of that run
    _cmc_free_fields = frozenset(("name", "date_to", "active"))

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    sequence = fields.Integer(string="Priority", default=10, required=True, tracking=True)
    criterion = fields.Selection(
        selection=lambda self: self.env["cmc.cost.driver"]._fields["allocation_criterion"]._description_selection(self.env),
        tracking=True, help="Criterion that justifies this base.",
    )
    rationale = fields.Text(tracking=True, help="Why this base represents the use of the cost.")
    date_from = fields.Date(
        string="Valid From", required=True, tracking=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1),
    )
    date_to = fields.Date(string="Valid To", tracking=True, help="Empty = valid forever.")
    use_actual = fields.Boolean(string="Actual", default=True, tracking=True)
    use_budget = fields.Boolean(string="Budget", default=True, tracking=True)
    use_forecast = fields.Boolean(string="Forecast", default=True, tracking=True)
    use_standard = fields.Boolean(string="Standard", default=True, tracking=True)
    use_simulation = fields.Boolean(string="Simulation", default=True, tracking=True)
    confirmed_until = fields.Date(
        compute="_compute_confirmed_until", help="End of the last confirmed run computed with this rule: its figures no longer change.",
    )

    def _compute_confirmed_until(self):
        ends = self._cmc_confirmed_ends()
        for rule in self:
            rule.confirmed_until = ends.get(rule.id, False)

    def _cmc_confirmed_ends(self):
        """{rule id: end of its last confirmed run}. Read at each check: a run confirmed meanwhile does not refresh the field."""
        ends = {}
        # why sudo: the lock must hold whatever runs the user may read
        rows = self.env["cmc.closing.quota"].sudo()._read_group(
            Domain(self._cmc_quota_field, "in", self.ids) & Domain("run_id.cmc_confirmed", "=", True),
            [self._cmc_quota_field, "run_id"],
        )
        for rule, run in rows:
            ends[rule.id] = max(ends.get(rule.id, run.date_to), run.date_to)
        return ends

    # ---- constraints ----------------------------------------------------

    def _cmc_missing_reason_message(self):
        raise NotImplementedError

    # why "name": it is always given, so the check also runs when the two fields are not even sent
    @api.constrains("name", "criterion", "rationale")
    def _check_reason(self):
        if self.filtered(lambda rule: not rule.criterion or not (rule.rationale or "").strip()):
            raise ValidationError(self._cmc_missing_reason_message())

    @api.constrains("date_from", "date_to")
    def _check_whole_months(self):
        for rule in self:
            if rule.date_to and rule.date_to < rule.date_from:
                raise ValidationError(self.env._("The end of the validity cannot precede its start."))
            if rule.date_from.day != 1 or (rule.date_to and rule.date_to != month_end(rule.date_to)):
                raise ValidationError(self.env._("A rule is valid by whole months: from the first day of a month to the last day of a month."))

    @api.constrains(*VERSION_FLAGS.values())
    def _check_some_version(self):
        if self.filtered(lambda rule: not any(rule[flag] for flag in VERSION_FLAGS.values())):
            raise ValidationError(self.env._("Choose at least one version the rule applies to."))

    def _cmc_overlaps(self, other):
        """Both rules apply to the same day of the same version."""
        return (
            (self.date_from or date.min) <= (other.date_to or date.max)
            and (other.date_from or date.min) <= (self.date_to or date.max)
            and any(self[flag] and other[flag] for flag in VERSION_FLAGS.values())
        )

    # ---- lock of a used rule --------------------------------------------

    def _cmc_check_unused(self):
        for rule_id, end in self._cmc_confirmed_ends().items():
            raise UserError(self.env._(
                "The rule %(rule)s is used by confirmed periods: use New Validity, the change applies from %(date)s.",
                rule=self.browse(rule_id).name, date=format_date(self.env, end + timedelta(days=1)),
            ))

    def write(self, vals):
        locked = self._fields.keys() & vals.keys() - self._cmc_free_fields
        if any(name for name in locked if not name.startswith(("message_", "activity_"))):
            self._cmc_check_unused()
        if vals.get("date_to"):
            end = fields.Date.to_date(vals["date_to"])
            for rule_id, used_until in self._cmc_confirmed_ends().items():
                if end < used_until:
                    raise UserError(self.env._(
                        "The rule %(rule)s is used by confirmed periods until %(date)s: it cannot end before.",
                        rule=self.browse(rule_id).name, date=format_date(self.env, used_until),
                    ))
        return super().write(vals)

    def unlink(self):
        self._cmc_check_unused()
        return super().unlink()

    def action_new_validity(self):
        """Close this rule at its last confirmed period (else at the end of this month) and open its copy from the next day."""
        self.ensure_one()
        last = self._cmc_confirmed_ends().get(self.id) or month_end(max(self.date_from, fields.Date.context_today(self)))
        if self.date_to and self.date_to <= last:
            raise UserError(self.env._("The rule %(rule)s already ends on %(date)s.", rule=self.name, date=format_date(self.env, self.date_to)))
        end = self.date_to
        self.date_to = month_end(last)
        new = self.copy({"name": self.name, "date_from": month_start(last) + relativedelta(months=1), "date_to": end})
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": new.id, "view_mode": "form"}

    @api.model
    def _cmc_valid_for(self, run):
        """The rules a closing run applies: company, span and version."""
        flag = VERSION_FLAGS[run.version_id.version_type or False]
        return self.search(
            Domain("company_id", "=", run.company_id.id) & Domain(flag, "=", True) & Domain("date_from", "<=", run.date_to)
            & (Domain("date_to", "=", False) | Domain("date_to", ">=", run.date_from))
        )


class CmcLocalizationRule(models.Model):
    _name = "cmc.localization.rule"
    _inherit = ["cmc.rule.mixin"]
    _description = "Localization Rule"
    _check_company_auto = True
    _cmc_quota_field = "localization_rule_id"

    element_ids = fields.Many2many("cmc.cost.element", string="Cost Elements", required=True, check_company=True)
    source = fields.Selection(
        selection=[("unassigned", "Lines without center"), ("collection", "Collection center")], required=True, default="unassigned", tracking=True,
    )
    source_center_id = fields.Many2one("account.analytic.account", string="Collection Center", check_company=True, tracking=True)
    driver_id = fields.Many2one("cmc.cost.driver", string="Location Parameter", required=True, check_company=True, tracking=True)
    value_source = fields.Selection(
        selection=[("measure", "Measure of the period"), ("fixed", "Fixed reference value"), ("percent", "Set percentages")],
        required=True, default="measure", tracking=True,
        help="Measure of the period: the reference value of a center is used only when its measure is missing.",
    )
    line_ids = fields.One2many("cmc.localization.rule.line", "rule_id", string="Receiving Centers", copy=True)

    def _cmc_missing_reason_message(self):
        return self.env._("Indicate the criterion and the rationale of the localization rule.")

    @api.constrains("source", "source_center_id")
    def _check_source_center(self):
        if self.filtered(lambda rule: rule.source == "collection" and not rule.source_center_id):
            raise ValidationError(self.env._("Indicate the collection center the rule empties."))

    @api.constrains("value_source", "line_ids")
    def _check_percentages(self):
        for rule in self.filtered(lambda rule: rule.value_source == "percent"):
            total = sum(rule.line_ids.mapped("value"))
            if float_compare(total, 100.0, precision_digits=4):
                raise ValidationError(self.env._("The percentages of the rule add up to %(total)g%%: they must make 100%%.", total=total))

    @api.constrains("name", "line_ids")
    def _check_has_lines(self):
        for rule in self:
            if not rule.line_ids:
                raise ValidationError(self.env._("Add the receiving centers of the rule %s.", rule.name))
            if rule.source == "collection" and rule.source_center_id in rule.line_ids.center_id:
                raise ValidationError(self.env._("The collection center %s cannot receive its own cost.", rule.source_center_id.display_name))

    @api.constrains("element_ids", "source", "source_center_id", "sequence", "date_from", "date_to", "company_id", "active", *VERSION_FLAGS.values())
    def _check_one_rule_per_nature(self):
        for rule in self.filtered("active"):
            others = self.search([
                ("id", "!=", rule.id), ("company_id", "=", rule.company_id.id), ("sequence", "=", rule.sequence), ("source", "=", rule.source),
                ("source_center_id", "=", rule.source_center_id.id or False),
                ("element_ids", "in", rule.element_ids.ids),
            ])
            for other in others.filtered(rule._cmc_overlaps):
                raise ValidationError(self.env._(
                    "The nature «%(nature)s» is already allocated by the rule «%(rule)s» with the same priority in the period.",
                    nature=(rule.element_ids & other.element_ids)[:1].name, rule=other.name,
                ))


class CmcLocalizationRuleLine(models.Model):
    _name = "cmc.localization.rule.line"
    _description = "Localization Rule: Receiving Center"
    _order = "sequence, id"
    _check_company_auto = True

    rule_id = fields.Many2one("cmc.localization.rule", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="rule_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", required=True, check_company=True, index=True, ondelete="restrict",
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
    )
    value = fields.Float(digits=(16, 4), help="Reference value of the parameter, or percentage.")
    share = fields.Float(string="Share %", compute="_compute_share", digits=(16, 2))
    value_author_id = fields.Many2one("res.users", string="Value Set By", readonly=True, copy=True)
    value_date = fields.Date(string="Value Set On", readonly=True, copy=True)

    _rule_center_uniq = models.UniqueIndex("(rule_id, center_id)", "A center receives once from a localization rule.")
    _value_positive = models.Constraint("CHECK(value >= 0)", "The value of a location parameter cannot be negative.")

    @api.constrains("center_id")
    def _check_is_center(self):
        for line in self:
            if not (line.center_id.cmc_center_type or line.center_id.cmc_is_period):
                raise ValidationError(self.env._("%s is not a cost center: the cost given to it would be lost.", line.center_id.display_name))

    @api.depends("value", "rule_id.line_ids.value")
    def _compute_share(self):
        for line in self:
            total = sum(line.rule_id.line_ids.mapped("value"))
            line.share = line.value / total * 100 if total else 0.0

    @api.model
    def _cmc_stamp(self, vals):
        return {"value_author_id": self.env.uid, "value_date": fields.Date.context_today(self), **vals} if vals.get("value") else vals

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create([self._cmc_stamp(vals) for vals in vals_list])
        lines.rule_id._cmc_check_unused()
        return lines

    def write(self, vals):
        self.rule_id._cmc_check_unused()
        return super().write(self._cmc_stamp(vals))

    def unlink(self):
        self.rule_id._cmc_check_unused()
        return super().unlink()


class CmcClosingRule(models.Model):
    _name = "cmc.closing.rule"
    _inherit = ["cmc.rule.mixin"]
    _description = "Closing Rule"
    _check_company_auto = True
    _cmc_quota_field = "closing_rule_id"

    provider_id = fields.Many2one(
        "account.analytic.account", string="Center to Close", required=True, check_company=True, index=True, ondelete="restrict", tracking=True,
        domain="['|', ('cmc_center_type', 'in', ('auxiliary', 'intermediate')), ('cmc_is_period', '=', True)]",
        help="An auxiliary or intermediate center; a structure center (administration, sales) only when its cost must go on the productive ones.",
    )
    driver_id = fields.Many2one("cmc.cost.driver", string="Closing Base", required=True, check_company=True, tracking=True)
    base_type = fields.Selection(
        selection=[
            ("direct", "Direct measure of the service"), ("indirect", "Indirect measure of the user center"),
            ("structural", "Structural endowment"), ("percent", "Set percentages"), ("results", "Results (non-insulating)"),
        ],
        required=True, default="direct", tracking=True,
    )
    value_source = fields.Selection(
        selection=[("measure", "Measure of the period"), ("planned", "Planned measure (version)"), ("fixed", "Fixed value")],
        required=True, default="fixed", tracking=True,
    )
    value_version_id = fields.Many2one("cmc.plan.version", string="Planned In", check_company=True, tracking=True)
    structure = fields.Selection(
        selection=[("centers", "Three stages (on the centers)"), ("products", "Two stages (on the products)")],
        required=True, default="centers", tracking=True,
    )
    service_ids = fields.One2many("cmc.center.service", "rule_id", string="Receivers", copy=True)
    product_line_ids = fields.One2many("cmc.closing.rule.product", "rule_id", string="Products", copy=True)
    non_insulating_confirmed = fields.Boolean(
        string="Non-insulating Base Confirmed", tracking=True,
        help="With a base on the results the cost of a center depends on the results of the others.",
    )
    alternative_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Insulating Base to Compare", check_company=True,
        help="The closing says how much cost the base on the results moves compared to this one.",
    )

    @api.onchange("provider_id")
    def _onchange_provider_id(self):
        if self.provider_id and not self.name:
            self.name = self.env._("Closing of %s", self.provider_id.code or self.provider_id.name)

    def _cmc_missing_reason_message(self):
        return self.env._("Indicate the criterion and the rationale of the closing rule.")

    @api.constrains("base_type", "non_insulating_confirmed")
    def _check_non_insulating(self):
        if self.filtered(lambda rule: rule.base_type == "results" and not rule.non_insulating_confirmed):
            raise ValidationError(self.env._(
                "With a base on the results the cost of a center depends on the results of the others: tick the confirmation to use it."
            ))

    @api.constrains("value_source", "value_version_id")
    def _check_planned_version(self):
        if self.filtered(lambda rule: rule.value_source == "planned" and not rule.value_version_id):
            raise ValidationError(self.env._("Indicate the version the planned measure is read from."))

    @api.constrains("name", "structure", "service_ids", "product_line_ids", "base_type", "value_source")
    def _check_receivers(self):
        for rule in self:
            if rule.structure == "products" and rule.service_ids:
                raise ValidationError(self.env._("A two-stage rule charges the products: remove the centers from the receivers."))
            if rule.structure == "centers" and rule.product_line_ids:
                raise ValidationError(self.env._("A three-stage rule charges the centers: remove the products from the receivers."))
            if rule.structure == "centers" and not rule.service_ids:
                raise ValidationError(self.env._("Add the receiving centers of the rule %s.", rule.name))
            if rule.structure == "products" and rule.value_source == "fixed" and not rule.product_line_ids:
                raise ValidationError(self.env._("Add the products of the rule %s, or read them from a measure.", rule.name))
            if rule.base_type == "percent":
                total = sum((rule.service_ids or rule.product_line_ids).mapped("quantity"))
                if rule.value_source != "fixed" or float_compare(total, 100.0, precision_digits=4):
                    raise ValidationError(self.env._("The percentages of the rule add up to %(total)g%%: they must make 100%%.", total=total))

    @api.constrains("provider_id", "date_from", "date_to", "company_id", "active", *VERSION_FLAGS.values())
    def _check_one_rule_per_center(self):
        for rule in self.filtered("active"):
            others = self.search([("id", "!=", rule.id), ("provider_id", "=", rule.provider_id.id), ("company_id", "=", rule.company_id.id)])
            for other in others.filtered(rule._cmc_overlaps):
                raise ValidationError(self.env._(
                    "The center %(center)s already has the closing rule «%(rule)s» in the period.",
                    center=rule.provider_id.display_name, rule=other.name,
                ))

    def _cmc_base_values(self, run):
        """{rule id: {receiver key: base}} for a run; a center is keyed by its id, a product by ("product", id)."""
        Measure = self.env["cmc.measure.quantity"].sudo()  # why sudo: a certified figure must not depend on who presses Compute
        by_version = defaultdict(self.browse)
        for rule in self.filtered(lambda rule: rule.value_source != "fixed"):
            by_version[rule.value_version_id if rule.value_source == "planned" else run.version_id] |= rule
        result = {}
        for version, rules in by_version.items():
            drivers = rules.driver_id
            centers = Measure._cmc_span_quantities(run.company_id, run.date_from, run.date_to, drivers, version)
            products = defaultdict(dict)
            for driver, obj, quantity in Measure._read_group(
                Domain([
                    ("company_id", "=", run.company_id.id), ("version_id", "=", version.id or False),
                    ("driver_id", "in", rules.filtered(lambda rule: rule.structure == "products").driver_id.ids),
                    ("cost_object_id.res_model", "=", "product.product"), ("date", ">=", month_start(run.date_from)), ("date", "<=", run.date_to),
                ]),
                ["driver_id", "cost_object_id"], ["quantity:sum"],
            ):
                products[driver.id][("product", obj.res_id)] = quantity
            for rule in rules:
                if rule.structure == "products":
                    listed = {("product", line.product_id.id) for line in rule.product_line_ids}
                    result[rule.id] = {key: qty for key, qty in products[rule.driver_id.id].items() if not listed or key in listed}
                else:
                    wanted = rule.service_ids.receiver_id | rule.provider_id
                    result[rule.id] = {center.id: centers.get((rule.driver_id.id, center.id), 0.0) for center in wanted}
        for rule in self.filtered(lambda rule: rule.value_source == "fixed"):
            result[rule.id] = {("product", line.product_id.id): line.quantity for line in rule.product_line_ids} if rule.structure == "products" \
                else {service.receiver_id.id: service.quantity for service in rule.service_ids}
        return result


class CmcClosingRuleProduct(models.Model):
    _name = "cmc.closing.rule.product"
    _description = "Closing Rule: Product"
    _order = "sequence, id"

    rule_id = fields.Many2one("cmc.closing.rule", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="rule_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", required=True, ondelete="restrict")
    quantity = fields.Float(string="Value", help="Base used by the product, or percentage.")

    _rule_product_uniq = models.UniqueIndex("(rule_id, product_id)", "A product receives once from a closing rule.")
    _quantity_non_negative = models.Constraint("CHECK(quantity >= 0)", "The base of a product cannot be negative.")

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.rule_id._cmc_check_unused()
        return lines

    def write(self, vals):
        self.rule_id._cmc_check_unused()
        return super().write(vals)

    def unlink(self):
        self.rule_id._cmc_check_unused()
        return super().unlink()
