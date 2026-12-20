from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_labour_rate_mode = fields.Selection(related="company_id.cmc_labour_rate_mode", readonly=False)
