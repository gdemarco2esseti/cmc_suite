from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_labour_rate_mode = fields.Selection(related="company_id.cmc_labour_rate_mode", readonly=False)
    cmc_labour_rate_base = fields.Selection(related="company_id.cmc_labour_rate_base", readonly=False)
    cmc_labour_project_scope = fields.Selection(related="company_id.cmc_labour_project_scope", readonly=False)
    cmc_hours_tolerance = fields.Float(related="company_id.cmc_hours_tolerance", readonly=False)
