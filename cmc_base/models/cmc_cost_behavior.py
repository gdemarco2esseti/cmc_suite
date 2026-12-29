import math
from collections import defaultdict
from datetime import date

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import format_date

FAR = date(9999, 12, 31)


class CmcCostBehavior(models.Model):
    _name = "cmc.cost.behavior"
    _description = "Cost Behavior"
    _order = "element_id, center_id, date_from desc"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    element_id = fields.Many2one("cmc.cost.element", string="Nature", required=True, index=True, check_company=True)
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", index=True, check_company=True, help="Empty = every cost center.",
    )
    behavior = fields.Selection(
        selection=[("fixed", "Fixed"), ("variable", "Variable"), ("semi_variable", "Semi-variable"), ("step", "Step")], required=True,
    )
    driver_id = fields.Many2one("cmc.cost.driver", string="Volume Driver", check_company=True)
    date_from = fields.Date(string="Valid From", required=True)
    date_to = fields.Date(string="Valid To")
    step_width = fields.Float(string="Step Width")
    step_cost = fields.Monetary(string="Cost per Step")
    note = fields.Text()
    function_id = fields.Many2one("cmc.cost.function", string="Approved Cost Function", compute="_compute_function_id")

    # ---- compute -----------------------------------------------------------------------------------

    @api.depends("element_id.display_name", "date_from")
    @api.depends_context("lang")
    def _compute_display_name(self):
        for rec in self:
            start = rec.date_from and format_date(self.env, rec.date_from)
            rec.display_name = " - ".join(filter(None, [rec.element_id.display_name, start]))

    @api.depends("element_id", "center_id", "company_id")
    def _compute_function_id(self):
        Function = self.env["cmc.cost.function"]
        today = fields.Date.context_today(self)
        functions = Function.search(
            Domain("center_id", "in", self.center_id.ids) & Domain("element_id", "in", self.element_id.ids + [False])
            & Function._cmc_feeding_domain(today) & Domain("company_id", "in", self.company_id.ids)
        ) if self.center_id else Function
        for rec in self:
            rec.function_id = Function._cmc_pick(functions, rec.company_id, rec.center_id, rec.element_id, today) if rec.center_id else Function

    # ---- constraints -------------------------------------------------------------------------------

    @api.constrains("behavior", "driver_id", "step_width", "step_cost")
    def _check_driver_and_step(self):
        for rec in self:
            if rec.behavior != "fixed" and not rec.driver_id:
                raise ValidationError(self.env._("Indicate the volume driver with respect to which the cost varies."))
            if rec.behavior == "step" and (rec.step_width <= 0 or rec.step_cost <= 0):
                raise ValidationError(self.env._("For a step cost indicate the step width and the cost per step."))

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(rec.date_to and rec.date_to < rec.date_from for rec in self):
            raise ValidationError(self.env._("The end date of the cost behavior cannot be before its start date."))

    @api.constrains("company_id", "element_id", "center_id", "date_from", "date_to")
    def _check_overlap(self):
        others = self.search(
            Domain("company_id", "in", self.company_id.ids) & Domain("element_id", "in", self.element_id.ids)
            & Domain("center_id", "in", self.center_id.ids + [False])
        ).grouped(lambda rec: (rec.company_id.id, rec.element_id.id, rec.center_id.id))
        for rec in self:
            for other in others.get((rec.company_id.id, rec.element_id.id, rec.center_id.id), ()):
                if other != rec and other.date_from <= (rec.date_to or FAR) and rec.date_from <= (other.date_to or FAR):
                    raise ValidationError(self.env._(
                        "%(nature)s already has a cost behavior for %(center)s in this period.",
                        nature=rec.element_id.name,
                        center=rec.center_id.code or rec.center_id.name or self.env._("all centers"),
                    ))

    # ---- lookup (one search per batch, never per line) ---------------------------------------------

    @api.model
    def _cmc_behaviors_for(self, company, keys):
        """{(element id, center id, day): behavior or empty}: the one of the center first, then the generic one, valid at the day."""
        keys = list(keys)
        found = self.search(Domain("company_id", "=", company.id) & Domain("element_id", "in", [key[0] for key in keys]))
        by_element = defaultdict(list)
        for rec in found:
            by_element[rec.element_id.id].append(rec)
        result = {}
        for element_id, center_id, day in keys:
            valid = [rec for rec in by_element.get(element_id, ()) if rec.date_from <= day <= (rec.date_to or FAR)]
            result[(element_id, center_id, day)] = next((rec for rec in valid if center_id and rec.center_id.id == center_id), None) or next(
                (rec for rec in valid if not rec.center_id), self.browse()
            )
        return result

    def _cmc_line_behavior(self):
        """The value of `cmc_behavior` of an analytic line: the line has no step value, inside its step a step cost is fixed."""
        self.ensure_one()
        return "fixed" if self.behavior == "step" else self.behavior

    def _cmc_step_cost(self, quantity):
        self.ensure_one()
        return math.ceil(quantity / self.step_width) * self.step_cost
