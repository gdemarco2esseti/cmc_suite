"""The confirmed cost sheet of the product feeds make or buy (FS-0309) and special order (FS-0310)."""

from odoo import api, fields, models

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE


class CmcDecision(models.Model):
    _inherit = "cmc.decision"
    # why alone: _cmc_extended joins the tuples of every module that extends the decision
    _cmc_input_fields = ("cost_sheet_run_id",)

    # written by the engine and by the offer check only; Reset keeps it
    _cmc_output_fields = ("cost_sheet_run_id",)

    cost_sheet_run_id = fields.Many2one(
        "cmc.costing.run", string="Cost Sheet Run", readonly=True, check_company=True, index="btree_not_null",
        help="Full costing run whose cost sheet feeds this decision.",
    )

    def write(self, vals):
        res = super().write(vals)
        if {"product_id", "full_cost_unit"} & vals.keys() and self.env.context.get("cmc_run_state") is not CMC_RUN_STATE:
            # another product or a typed cost: the sheet read before feeds nothing
            self.with_context(cmc_run_state=CMC_RUN_STATE).write({"cost_sheet_run_id": False})
        return res

    def _cmc_reset_values(self):
        return {fname: value for fname, value in super()._cmc_reset_values().items() if fname != "cost_sheet_run_id"}

    def _cmc_order_defaults(self):
        vals = super()._cmc_order_defaults()
        if "full_cost_unit" in vals:
            vals["cost_sheet_run_id"] = self._cmc_cost_sheet().run_id.id
        return vals

    def _cmc_compute(self):
        super()._cmc_compute()
        for decision in self.filtered(lambda d: d.cost_sheet_run_id and d.decision_type in ("make_or_buy", "special_order")):
            # why sudo: the usage pins the source run whatever the user's rules show
            decision._cmc_record_usage(decision.cost_sheet_run_id.sudo())

    def _cmc_cost_sheet(self):
        # why sudo: as the offer check, the sheet of the company whatever centers the user follows
        return self.env["cmc.costing.result"].sudo()._cmc_confirmed_sheets(self.company_id, [("product_id", "=", self.product_id.id)])

    def _cmc_full_cost_unit(self):
        return self._cmc_cost_sheet().unit_full or super()._cmc_full_cost_unit()

    def _cmc_component_costs(self):
        sheet = self._cmc_cost_sheet()
        if not sheet:
            return super()._cmc_component_costs()
        if sheet.produced_qty:
            # why: the fixed unit cost of the sheet holds at the volume it was produced in, not at the one asked now
            self.reference_qty = sheet.produced_qty
        self.cost_sheet_run_id = sheet.run_id.id
        return [
            {"name": self.env._("Variable industrial cost"), "unit_cost": sheet.unit_variable, "cost_behavior": "variable"},
            {"name": self.env._("Fixed industrial cost"), "unit_cost": sheet.unit_industrial - sheet.unit_variable, "cost_behavior": "fixed"},
        ]
