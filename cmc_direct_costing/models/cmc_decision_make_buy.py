"""FS-0309 - make or buy (``h6_common`` §3): current = make, alternative = buy."""

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_round

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    _cmc_output_fields = ("make_unit_cost", "buy_unit_cost", "indifference_note", "capacity_warning")

    reference_qty = fields.Float(
        string="Volume of the Unit Costs", digits="Product Unit", help="The fixed unit costs were measured at this volume.",
    )
    unit_cost_ids = fields.One2many("cmc.decision.unit.cost", "decision_id", string="Unit Costs")
    make_unit_cost = fields.Float(readonly=True, copy=False, digits="Product Price")
    buy_unit_cost = fields.Float(readonly=True, copy=False, digits="Product Price")
    indifference_note = fields.Char(readonly=True, copy=False)
    capacity_warning = fields.Char(readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        decisions = super().create(vals_list)
        for decision in decisions.filtered(lambda d: d.decision_type == "make_or_buy" and not d.reference_qty and d.volume):
            # why engine: a default, not a figure the user typed
            decision.with_context(cmc_run_state=CMC_RUN_STATE).reference_qty = decision.volume
        return decisions

    # ---- source (standard and full costing override it) ---------------------

    def _cmc_component_costs(self):
        """[vals of ``unit_cost_ids``] of the product, for the modules that know its cost."""
        return []

    # ---- proposal ----------------------------------------------------------

    def _cmc_alternative_name(self):
        if self.decision_type != "make_or_buy":
            return super()._cmc_alternative_name()
        return self.env._("Buy")

    def _cmc_period_amount(self, row):
        return row.unit_cost * (self.volume if row.cost_behavior == "variable" else self.reference_qty)

    def _cmc_proposal_lines(self):
        if self.decision_type != "make_or_buy":
            return super()._cmc_proposal_lines()
        if self.volume <= 0:
            raise UserError(self.env._("Enter %s greater than zero.", self._fields["volume"]._description_string(self.env)))
        if not self.reference_qty:
            self.reference_qty = self.volume
        if not self.unit_cost_ids.filtered(lambda row: row.side == "make"):
            self.env["cmc.decision.unit.cost"].create([{**vals, "decision_id": self.id} for vals in self._cmc_component_costs()])
        if not self.unit_cost_ids.filtered(lambda row: row.side == "make"):
            raise UserError(self.env._("Enter the internal costs of the component."))
        lines = []
        for row in self.unit_cost_ids:
            amount = self._cmc_period_amount(row)
            if row.side == "buy":
                lines.append((row.name, "cost", "source_cost", 0.0, amount))
            elif row.cost_behavior == "variable" or row.avoidable:
                lines.append((row.name, "cost", "ceasing_cost", amount, 0.0))
            else:
                lines.append((row.name, "cost", "irrelevant", amount, amount))
        return [
            *lines,
            (self.env._("External purchase"), "cost", "source_cost", 0.0, self.buy_price_unit * self.volume),
            (self.env._("Opportunity cost of the capacity"), "cost", "opportunity_cost", self.opportunity_cost, 0.0),
        ]

    # ---- compute ------------------------------------------------------------

    def _cmc_make_buy_terms(self):
        """(internal variable cost per unit, purchase cost per unit, fixed cost that buying saves or frees)."""
        make = self.unit_cost_ids.filtered(lambda row: row.side == "make")
        variable = make.filtered(lambda row: row.cost_behavior == "variable")
        fixed = sum(self._cmc_period_amount(row) for row in make - variable if row.avoidable)
        purchase = self.buy_price_unit + sum((self.unit_cost_ids - make).mapped("unit_cost"))
        # the opportunity cost stays in: the quantity never disagrees with the verdict
        return sum(variable.mapped("unit_cost")), purchase, fixed + self.opportunity_cost

    def _cmc_compute_columns(self):
        if self.decision_type != "make_or_buy" or not self._cmc_is_proposed():
            return super()._cmc_compute_columns()
        current = self.alternative_ids.filtered("is_current")
        other = self.alternative_ids - current
        variable, purchase, fixed = self._cmc_make_buy_terms()
        quantity, note = 0.0, False
        possible = float_compare(purchase, variable, precision_digits=6) > 0
        if not possible:
            note = self.env._("The external price does not exceed the internal variable cost: buying is cheaper at any volume.")
        elif self.currency_id.is_zero(fixed):
            note = self.env._("Making is cheaper at any volume.")
        else:
            # rounded first: the noise of the floats is not one more unit
            quantity = float_round(round(fixed / (purchase - variable), 6), precision_rounding=1.0, rounding_method="UP")
        self._cmc_finish(
            -current.total_cost, -other.total_cost, has_indifference=possible, indifference_qty=quantity, indifference_note=note,
            make_unit_cost=current.relevant_cost / self.volume, buy_unit_cost=other.relevant_cost / self.volume,
            capacity_warning=self._cmc_capacity_shortage(),
        )

    def _cmc_capacity_shortage(self):
        analysis = self.capacity_analysis_id
        excess = self.volume * self.capacity_per_unit - analysis.capacity_practical if analysis else 0.0
        if float_compare(excess, 0.0, precision_digits=2) <= 0:
            return False
        return self.env._(
            "The quantity requires %s h beyond the practical capacity: add the costs of the additional capacity.", self._cmc_number(excess),
        )

    def cmc_cost_lines(self, quantities):
        """[{"quantity", "make", "buy"}]: the two straight lines of the chart."""
        self.ensure_one()
        self.check_access("read")
        variable, purchase, fixed = self._cmc_make_buy_terms()
        currency = self.currency_id
        return [{"quantity": qty, "make": currency.round(fixed + variable * qty), "buy": currency.round(purchase * qty)} for qty in quantities]

    def _cmc_result_names(self):
        if self.decision_type != "make_or_buy":
            return super()._cmc_result_names()
        return (
            "differential", "verdict_label", "current_total", "alternative_total", "make_unit_cost", "buy_unit_cost",
            "has_indifference", "indifference_qty", "indifference_note", "capacity_warning",
        )

    def _cmc_copy_rows(self, new):
        super()._cmc_copy_rows(new)
        self.env["cmc.decision.unit.cost"].create([{
            "decision_id": new.id, "name": row.name, "element_id": row.element_id.id, "side": row.side,
            "cost_behavior": row.cost_behavior, "unit_cost": row.unit_cost, "avoidable": row.avoidable,
        } for row in self.unit_cost_ids])


class CmcDecisionUnitCost(models.Model):
    _name = "cmc.decision.unit.cost"
    _inherit = ["cmc.decision.input.mixin"]
    _description = "Unit cost of a make or buy"
    _order = "side desc, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", check_company=True)
    side = fields.Selection([("make", "Make"), ("buy", "Buy")], required=True, default="make")
    cost_behavior = fields.Selection([("variable", "Variable"), ("fixed", "Fixed")], required=True, default="variable")
    unit_cost = fields.Float(digits="Product Price")
    avoidable = fields.Boolean(compute="_compute_avoidable", store=True, readonly=False)

    # why no dependency on the flag of the nature: a later change there must not rewrite a signed decision
    @api.depends("element_id")
    def _compute_avoidable(self):
        for row in self:
            row.avoidable = row.element_id.cmc_avoidable

    @api.constrains("unit_cost", "side", "cost_behavior")
    def _check_row(self):
        if any(row.unit_cost < 0 for row in self):
            raise ValidationError(self.env._("A unit cost cannot be negative."))
        if any(row.side == "buy" and row.cost_behavior != "variable" for row in self):
            raise ValidationError(self.env._("An extra cost of the purchase is a variable unit cost."))


class ProductProduct(models.Model):
    _inherit = "product.product"

    def action_cmc_make_or_buy(self):
        """A new make or buy of the product, nothing saved."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Make or Buy"), "res_model": "cmc.decision", "view_mode": "form",
            "views": [(False, "form")], "context": {"default_product_id": self.id, "default_decision_type": "make_or_buy"},
        }

    def action_cmc_decisions(self):
        """The approved decisions of the product."""
        return {
            "type": "ir.actions.act_window", "name": self.env._("Decisions"), "res_model": "cmc.decision", "view_mode": "list,form",
            "views": [(False, "list"), (False, "form")], "domain": [("product_id", "in", self.ids), ("document_state", "=", "approved")],
        }
