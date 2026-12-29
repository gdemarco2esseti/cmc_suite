from odoo import api, models


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        return {
            **super()._cmc_perimeter_rule_xmlids(),
            "cmc_full_costing.cmc_costing_capacity_responsible_rule": "center",
            "cmc_full_costing.cmc_costing_sheet_line_responsible_rule": "center",
        }
