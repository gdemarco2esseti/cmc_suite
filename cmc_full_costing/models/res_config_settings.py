from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_cross_subsidy_threshold = fields.Float(related="company_id.cmc_cross_subsidy_threshold", readonly=False)
    cmc_valuation_level = fields.Selection(related="company_id.cmc_valuation_level", readonly=False, required=True)
    cmc_flow_criterion = fields.Selection(related="company_id.cmc_flow_criterion", readonly=False, required=True)
    cmc_income_scheme = fields.Selection(related="company_id.cmc_income_scheme", readonly=False, required=True)
