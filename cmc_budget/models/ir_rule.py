from odoo import api, models


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        return {
            **super()._cmc_perimeter_rule_xmlids(),
            "cmc_budget.cmc_budget_line_responsible_rule": "center",
            "cmc_budget.cmc_budget_bva_responsible_rule": "center",
        }
