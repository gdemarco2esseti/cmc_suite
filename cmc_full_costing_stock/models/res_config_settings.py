from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_standard_cost_threshold = fields.Float(related="company_id.cmc_standard_cost_threshold", readonly=False)
