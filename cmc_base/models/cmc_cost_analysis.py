from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools.misc import format_amount

from .cmc_starter_plan import STARTER_BEHAVIORS, STARTER_PLAN

CONFIGURATIONS = ("cmc_in_prime_cost", "cmc_in_industrial_cost", "cmc_in_full_cost", "cmc_in_economic_cost")
# what a write must re-normalize: the kind and type decide which configurations a nature can have
NORMALIZING_FIELDS = {"cmc_kind", "cmc_nature_type", "cmc_cost_timing", *CONFIGURATIONS}


ECONOMIC_CLASSES = [
    ("materials", "Materials"), ("personnel", "Personnel"), ("services", "Services"),
    ("third_party_assets", "Use of third-party assets"), ("depreciation", "Depreciation"),
    ("other_charges", "Other charges"), ("figurative", "Figurative"),
    ("core_revenue", "Core revenue"), ("other_revenue", "Other revenue"),
]


class CmcCostElement(models.Model):
    _name = "cmc.cost.element"
    _description = "Cost Element (nature)"
    _order = "sequence, name"
    _check_company_domain = models.check_company_domain_parent_of

    name = fields.Char(required=True, translate=True)
    code = fields.Char(index=True)
    sequence = fields.Integer(default=10)
    cmc_kind = fields.Selection(
        selection=[("real", "Real (contabile)"), ("figurative", "Figurative (co.an.)")],
        string="Kind",
        default="real",
        required=True,
        help="Figurative elements never reach co.ge.; they enter only the "
        "economico-tecnico cost level.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True
    )
    parent_id = fields.Many2one(
        "cmc.cost.element", string="Parent Nature", ondelete="restrict", index="btree_not_null", check_company=True,
        domain="[('parent_id', '=', False)]",
    )
    child_ids = fields.One2many("cmc.cost.element", "parent_id", string="Sub-natures")
    cmc_nature_type = fields.Selection(
        selection=[("cost", "Cost"), ("revenue", "Revenue")], string="Nature Type", required=True, default="cost",
    )
    cmc_economic_class = fields.Selection(selection=ECONOMIC_CLASSES, string="Economic Class")
    cmc_group_nature_id = fields.Many2one(
        "cmc.group.nature", string="Group Nature", ondelete="restrict", index="btree_not_null",
        help="Nature shared by the companies of the group; required when the company uses group natures.",
    )
    cmc_default_directness = fields.Selection(
        selection=[("direct", "Direct"), ("indirect", "Indirect")], string="Default Imputation",
        help="Filled on the cost lines of this nature that no rule or user classified.",
    )
    cmc_default_traceability = fields.Selection(
        selection=[("special", "Special"), ("common", "Common")], string="Default Traceability",
    )
    cmc_in_prime_cost = fields.Boolean(string="Prime Cost")
    cmc_in_industrial_cost = fields.Boolean(string="Industrial Cost")
    cmc_in_full_cost = fields.Boolean(string="Full Cost")
    cmc_in_economic_cost = fields.Boolean(string="Economic-technical Cost")
    cmc_cost_timing = fields.Selection(
        selection=[("product", "Product cost"), ("period", "Period cost")], string="Cost Timing",
    )
    cmc_industrial_period_confirmed = fields.Boolean(
        string="Period Cost in Industrial Cost Confirmed",
        help="A period cost does not value inventories: confirm that this nature must enter the industrial cost anyway.",
    )

    cmc_controllable = fields.Boolean(
        string="Controllable",
        default=True,
        help="The manager of the center can influence this cost.",
    )
    cmc_avoidable = fields.Boolean(string="Avoidable", help="Disappears if the activity is dropped.")
    cmc_sunk = fields.Boolean(string="Sunk", help="Already incurred: irrelevant for decisions.")
    cmc_commitment = fields.Selection(
        selection=[("committed", "Committed"), ("discretionary", "Discretionary")],
        string="Commitment",
    )

    _code_company_uniq = models.UniqueIndex(
        "(code, COALESCE(company_id, 0)) WHERE code IS NOT NULL",
        "The cost element code must be unique per company "
        "(shared records included).",
    )

    @api.model
    def _cmc_normalized_vals(self, vals, kind, nature_type):
        """The configurations a nature of this kind and type can have (FS-0101 AC-02, DL-044)."""
        if nature_type == "revenue":
            return {**vals, **dict.fromkeys(CONFIGURATIONS, False), "cmc_cost_timing": False}
        if kind == "figurative":
            return {
                **vals, **dict.fromkeys(CONFIGURATIONS, False), "cmc_in_economic_cost": True, "cmc_cost_timing": "period",
            }
        return vals

    @api.model
    def _cmc_check_codes_free(self, entries, ids=()):
        """Refuse a code already used in the company (or by two shared natures): the unique index would only say
        «duplicate key» (AC-01). `entries` = [(code, company id)]."""
        entries = [(code, company or False) for code, company in entries if code]
        if not entries:
            return
        # why sudo: the code is unique across what the user cannot see too (shared natures hide behind record rules)
        taken = {
            (nature.code, nature.company_id.id or False)
            for nature in self.sudo().with_context(active_test=False).search_fetch(
                [("code", "in", [code for code, _company in entries]), ("id", "not in", list(ids))], ["code", "company_id"],
            )
        }
        seen = set()
        for key in entries:
            if key in taken or key in seen:
                raise ValidationError(self.env._("The code %(code)s is already used in this company", code=key[0]))
            seen.add(key)

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_codes_free([(vals.get("code"), vals["company_id"] if "company_id" in vals else self.env.company.id) for vals in vals_list])
        vals_list = [
            self._cmc_normalized_vals(vals, vals.get("cmc_kind", "real"), vals.get("cmc_nature_type", "cost")) for vals in vals_list
        ]
        return super().create(vals_list)

    def write(self, vals):
        if "code" in vals or "company_id" in vals:
            for nature in self:
                self._cmc_check_codes_free(
                    [(vals.get("code", nature.code), vals["company_id"] if "company_id" in vals else nature.company_id.id)],
                    ids=nature.ids,
                )
        if "cmc_kind" in vals:
            self.filtered(lambda nature: nature.cmc_kind != vals["cmc_kind"])._cmc_check_closed_months()
        if not vals.keys() & NORMALIZING_FIELDS:
            return super().write(vals)
        for (kind, nature_type), group in self.grouped(
            lambda n: (vals.get("cmc_kind", n.cmc_kind), vals.get("cmc_nature_type", n.cmc_nature_type))
        ).items():
            super(CmcCostElement, group).write(self._cmc_normalized_vals(vals, kind, nature_type))
        return True

    @api.model
    def _cmc_nature_fields(self):
        """[(model, field)] that give their nature to lines the system posts (DL-223); the modules extend it."""
        return [("cmc.allocation", "element_id")]

    def _cmc_check_not_figurative(self):
        """The one refusal of the fields of `_cmc_nature_fields`."""
        # why sudo: the kind is read whoever writes the field
        if any(nature.cmc_kind == "figurative" for nature in self.sudo()):
            raise ValidationError(self.env._("A figurative nature cannot be used for the costs the system posts."))

    @api.constrains("cmc_kind")
    def _check_cmc_figurative_uses(self):
        figurative = self.filtered(lambda nature: nature.cmc_kind == "figurative")
        if not figurative:
            return
        # why sudo: the uses in every company, whoever turns the nature figurative
        companies = self.env["res.company"].sudo().search([])
        for model, fname in self._cmc_nature_fields():
            Model = self.env[model].sudo().with_context(active_test=False)
            # a company-dependent value is searched company by company
            scopes = [Model.with_company(company) for company in companies] if Model._fields[fname].company_dependent else [Model]
            if any(scope.search_count([(fname, "in", figurative.ids)], limit=1) for scope in scopes):
                figurative._cmc_check_not_figurative()
        # lines of the ledger or of an operational source, open months included; hand-made ones stay allowed
        Line = self.env["account.analytic.line"].sudo()
        sources = Domain.OR(Domain(fname, "!=", False) for fname in ("general_account_id", *Line._cmc_source_fields()))
        if Line.search_count(Domain("cmc_cost_element_id", "in", figurative.ids) & sources, limit=1):
            figurative._cmc_check_not_figurative()

    @api.ondelete(at_uninstall=False)
    def _unlink_except_cmc_posted(self):
        # why sudo: a line of any company would lose its nature and, if figurative, become a real cost
        if self.env["account.analytic.line"].sudo().search_count([("cmc_cost_element_id", "in", self.ids)], limit=1):
            raise UserError(self.env._("A nature with analytic lines cannot be deleted: archive it."))

    def _cmc_check_closed_months(self):
        """I1: the kind is read live by the cost base, so it cannot change under the lines of a closed month."""
        # why sudo: the lines of every company that use the nature, whoever changes it
        rows = self.env["account.analytic.line"].sudo()._read_group(
            Domain("cmc_cost_element_id", "in", self.ids), ["company_id", "date:month"],
        )
        self.env["cmc.control.period"]._cmc_check_open_many([(company.id, False, month) for company, month in rows])

    @api.constrains("parent_id")
    def _check_parent_level(self):
        if any(nature.parent_id.parent_id or (nature.parent_id and nature.child_ids) for nature in self):
            raise ValidationError(self.env._("A sub-nature can only hang from a first-level nature."))

    @api.constrains("name", "code", "company_id", "cmc_economic_class", "cmc_group_nature_id")
    def _check_cmc_group_nature(self):
        if any(nature.company_id.cmc_group_natures and not nature.cmc_group_nature_id for nature in self):
            raise ValidationError(self.env._("Link the nature to a group nature"))
        if any(
            nature.cmc_group_nature_id and nature.cmc_economic_class
            and nature.cmc_group_nature_id.cmc_economic_class != nature.cmc_economic_class
            for nature in self
        ):
            raise ValidationError(self.env._("The group nature must have the same economic class as the nature"))

    @api.constrains("cmc_cost_timing", "cmc_in_industrial_cost", "cmc_industrial_period_confirmed")
    def _check_period_industrial(self):
        if any(
            nature.cmc_cost_timing == "period" and nature.cmc_in_industrial_cost and not nature.cmc_industrial_period_confirmed
            for nature in self
        ):
            raise ValidationError(self.env._(
                "A period nature does not value inventories: check that it must enter the industrial cost, then confirm it."
            ))

    @api.model
    def _cmc_create_starter_behaviors(self, company, natures):
        """Default behaviors of the natures just created; one whose driver does not exist gets none."""
        drivers = self.env["cmc.cost.driver"].search([
            ("code", "in", [driver for _code, _behavior, driver in STARTER_BEHAVIORS if driver]), ("company_id", "in", [False, company.id]),
        ])
        # the driver of the company wins over the shared one with the same code
        driver_ids = {driver.code: driver.id for driver in drivers.sorted(lambda driver: bool(driver.company_id))}
        by_code = {nature.code: nature for nature in natures}
        year_start = fields.Date.context_today(self).replace(month=1, day=1)
        self.env["cmc.cost.behavior"].create([
            {"company_id": company.id, "element_id": by_code[code].id, "behavior": behavior, "driver_id": driver_ids.get(driver), "date_from": year_start}
            for code, behavior, driver in STARTER_BEHAVIORS if code in by_code and (not driver or driver in driver_ids)
        ])

    @api.model
    def action_load_starter_plan(self, *args):
        # why: the list header button passes the selected ids, which this model-level action ignores
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controller can load the starter nature plan."))
        company = self.env.company
        if company.cmc_group_natures:
            raise UserError(self.env._("Load the starter plan before activating group natures"))
        existing = {
            nature.code: nature
            for nature in self.with_context(active_test=False).search([("company_id", "=", company.id), ("code", "in", [row[0] for row in STARTER_PLAN])])
        }
        to_create = []
        for code, name, economic_class, directness, traceability in STARTER_PLAN:
            nature = existing.get(code)
            vals = {"cmc_economic_class": economic_class, "cmc_default_directness": directness, "cmc_default_traceability": traceability}
            if nature:
                # a nature typed by hand with a plan code only receives what it lacks
                missing = {fname: value for fname, value in vals.items() if not nature[fname]}
                if missing:
                    nature.write(missing)
                continue
            vals.update(code=code, name=name._translate("en_US"), company_id=company.id, sequence=10 * (len(to_create) + 1))
            vals.update(self._cmc_starter_config(economic_class, directness))
            to_create.append(vals)
        created = self.create(to_create)
        self._cmc_translate_starter_names(created)
        self._cmc_create_starter_behaviors(company, created)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Starter nature plan"),
                "message": self.env._("%(count)s natures created.", count=len(to_create)),
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    @api.model
    def _cmc_translate_starter_names(self, natures):
        """The plan names are code terms: write their translation in every active language (they live in the data)."""
        names = {row[0]: row[1] for row in STARTER_PLAN}
        langs = [code for code, _name in self.env["res.lang"].get_installed() if code != "en_US"]
        for nature in natures:
            for lang in langs:
                nature.update_field_translations("name", {lang: names[nature.code]._translate(lang)})

    @api.model
    def _cmc_starter_config(self, economic_class, directness):
        if economic_class in ("core_revenue", "other_revenue"):
            return {"cmc_nature_type": "revenue"}
        if economic_class == "figurative":
            return {"cmc_kind": "figurative"}
        industrial = economic_class != "other_charges"
        return {
            "cmc_in_prime_cost": directness == "direct" and economic_class in ("materials", "personnel", "services"),
            "cmc_in_industrial_cost": industrial, "cmc_in_full_cost": True, "cmc_in_economic_cost": True,
            "cmc_cost_timing": "product" if industrial else "period",
        }

    @api.constrains("cmc_sunk", "cmc_avoidable")
    def _check_cmc_sunk_not_avoidable(self):
        if self.filtered(lambda element: element.cmc_sunk and element.cmc_avoidable):
            raise ValidationError(self.env._("A sunk cost cannot be avoidable."))


class CmcCostAnalysisLine(models.Model):
    _name = "cmc.cost.analysis.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Cost Analysis Matrix Line"
    _order = "run_id, state, center_id"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.closing.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    center_id = fields.Many2one(
        # restrict, as on cmc.closing.line: results of a computed closing stay
        "account.analytic.account", required=True, index=True, ondelete="restrict"
    )
    # frozen by Compute: a related field would be rewritten on the results of
    # a computed closing when the center is reclassified
    center_type = fields.Selection(
        selection=lambda self: self.env["account.analytic.account"]._fields["cmc_center_type"]._description_selection(self.env),
        readonly=True,
    )
    element_id = fields.Many2one(
        "cmc.cost.element", string="Cost Element", index=True, check_company=True
    )
    state = fields.Selection(
        selection=[("pre", "Before Closing"), ("post", "After Closing")],
        required=True,
        index=True,
    )
    amount = fields.Monetary()
    amount_variable = fields.Monetary(help="Part of the amount with variable behavior.")
    localization_rule_id = fields.Many2one(
        "cmc.localization.rule", string="Localization Rule", index="btree_not_null", ondelete="restrict", help="Empty = the cost was booked on the center.",
    )

    def _cmc_open_cells(self):
        return {
            "type": "ir.actions.act_window", "name": self.env._("Cost Analysis"), "res_model": self._name, "view_mode": "list",
            "domain": [("id", "in", self.ids)],
        }

    def action_open_cost_lines(self):
        """TS-008 T3: the elementary costs of this cell; the action runs as the user (no sudo).

        A cell center x element lists the cost-base lines the closing summed into it: same cost base, period,
        company, element and first center (RN-003). The reallocation cell of a final center has no line of its
        own: it opens the closing line, whose received cost is the cell.

        The cell is frozen at Compute and read for the whole company; the list is read now, with the user's
        rights. When the two differ a warning says so before the list opens (ronin RN-001/002, decision 20/12/2026
        «avviso»): the sum of the lines today against the cell, or the lines the user does not see."""
        self.ensure_one()
        run = self.run_id
        center = self.center_id
        # the reallocated cost exists only after closing; a "pre" cell with that element comes from real lines
        if self.state == "post" and self.element_id and self.element_id == self.env.ref("cmc_base.cost_element_ribaltamento", raise_if_not_found=False):
            return {
                "type": "ir.actions.act_window",
                "name": self.env._("Reallocation received by %(center)s", center=center.display_name),
                "res_model": "cmc.closing.line",
                "view_mode": "list",
                "domain": [("run_id", "=", run.id), ("center_id", "=", center.id)],
            }
        if self.localization_rule_id:
            return {
                "type": "ir.actions.act_window",
                "name": "%s - %s" % (self.localization_rule_id.name, center.display_name),
                "res_model": "cmc.closing.quota",
                "view_mode": "list,form",
                "domain": [("run_id", "=", run.id), ("receiver_id", "=", center.id), ("element_id", "=", self.element_id.id),
                           ("localization_rule_id", "=", self.localization_rule_id.id)],
            }
        Line = self.env["account.analytic.line"]
        col = center.plan_id._column_name()
        domain = (
            Domain(Line._cmc_cost_base_domain())
            & Domain(col, "=", center.id)
            & Line._cmc_first_center_domain(col)
            & Domain("cmc_cost_element_id", "=", self.element_id.id or False)
            & Domain("company_id", "in", [False, run.company_id.id])
            & Domain("date", ">=", run.date_from)
            & Domain("date", "<=", run.date_to)
        )
        name = self.env._(
            "Cost lines of %(center)s - %(element)s", center=center.display_name,
            element=self.element_id.display_name or self.env._("no element"),
        )
        notes = self._cmc_cell_drift_notes(domain)
        action = {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "account.analytic.line",
            "view_mode": "list,form",
            # why: with hr_timesheet the default list is the timesheet one (employee, hours), without the amount
            "views": [(self.env.ref("analytic.view_account_analytic_line_tree").id, "list"), (False, "form")],
            "domain": list(domain),
        }
        if not notes:
            return action
        # why a notification: the title of a list is cut in the breadcrumb, the warning would not be read there
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": name, "message": " · ".join(notes), "type": "warning", "sticky": True, "next": action},
        }

    def _cmc_cell_drift_notes(self, domain):
        """What the list of the cell will not show. Facts only: the code sees that two figures differ, not why
        (late lines, a module that changed the cost base, a center reclassified, ronin round 2 RN-001)."""
        Line = self.env["account.analytic.line"]
        # why sudo: only the count and the sum of the cell's lines leave this method, never the lines; the cell
        # itself was read for the whole company (_cmc_cost_groups), so this is the figure to compare it with
        [(amount, count)] = Line.sudo()._read_group(domain, aggregates=["amount:sum", "__count"])
        currency = self.run_id.company_id.currency_id
        notes = []
        now = -(amount or 0.0)
        if currency.compare_amounts(now, self.amount):
            notes.append(self.env._(
                "The lines sum %(now)s today, the closing computed %(cell)s",
                now=format_amount(self.env, now, currency), cell=format_amount(self.env, self.amount, currency),
            ))
        # the closing is company data (RF-BAS-031): whoever reads the cell has its company active, so lines it
        # cannot see are hidden by its profile, never by the company
        hidden = count - Line.search_count(domain)
        if hidden:
            notes.append(self.env._("%(count)s lines not visible to your profile", count=hidden))
        return notes
