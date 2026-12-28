from odoo import api, models


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        return {**super()._cmc_perimeter_rule_xmlids(), "cmc_hr_timesheet.cmc_analytic_line_job_perimeter_rule": "job"}
