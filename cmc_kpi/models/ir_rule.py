from odoo import api, models


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        return {
            **super()._cmc_perimeter_rule_xmlids(),
            "cmc_kpi.cmc_kpi_responsible_rule": "center",
            "cmc_kpi.cmc_kpi_value_responsible_rule": "center",
        }
