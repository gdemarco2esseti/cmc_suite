from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .cmc_profit_run import THRESHOLD_KINDS


class ResCompany(models.Model):
    _inherit = "res.company"

    # no default: without a choice each statement keeps its own (average for the layered one, median for the ABC one)
    cmc_profit_threshold_kind = fields.Selection(THRESHOLD_KINDS, string="Quadrant Thresholds")
    cmc_profit_threshold_margin = fields.Float(string="Margin Threshold %", digits=(16, 2))
    cmc_profit_threshold_cost = fields.Float(string="Cost-to-serve Threshold %", digits=(16, 2))

    @api.constrains("cmc_profit_threshold_kind", "cmc_profit_threshold_margin", "cmc_profit_threshold_cost")
    def _check_cmc_profit_thresholds(self):
        if any(company.cmc_profit_threshold_kind == "fixed"
               and not (company.cmc_profit_threshold_margin and company.cmc_profit_threshold_cost) for company in self):
            raise ValidationError(self.env._("Enter the value of the threshold."))


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_profit_threshold_kind = fields.Selection(related="company_id.cmc_profit_threshold_kind", readonly=False)
    cmc_profit_threshold_margin = fields.Float(related="company_id.cmc_profit_threshold_margin", readonly=False)
    cmc_profit_threshold_cost = fields.Float(related="company_id.cmc_profit_threshold_cost", readonly=False)
