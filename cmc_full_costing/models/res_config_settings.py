from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_cross_subsidy_threshold = fields.Float(related="company_id.cmc_cross_subsidy_threshold", readonly=False)
