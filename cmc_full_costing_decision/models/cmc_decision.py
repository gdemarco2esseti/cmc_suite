"""The confirmed cost sheet of the product feeds make or buy (FS-0309) and special order (FS-0310)."""

from odoo import models


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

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
        return [
            {"name": self.env._("Variable industrial cost"), "unit_cost": sheet.unit_variable, "cost_behavior": "variable"},
            {"name": self.env._("Fixed industrial cost"), "unit_cost": sheet.unit_industrial - sheet.unit_variable, "cost_behavior": "fixed"},
        ]
