from odoo import api, models


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        return {
            **super()._cmc_perimeter_rule_xmlids(),
            "cmc_budget.cmc_budget_line_responsible_rule": "center",
            "cmc_budget.cmc_budget_bva_responsible_rule": "center",
            "cmc_budget.cmc_capacity_booking_responsible_rule": "center",
            "cmc_budget.cmc_internal_price_responsible_write_rule": "center",
            "cmc_budget.cmc_closing_tariff_responsible_rule": "center",
        }
