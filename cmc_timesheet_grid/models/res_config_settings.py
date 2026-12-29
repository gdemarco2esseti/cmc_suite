from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_labour_validated_only = fields.Boolean(related="company_id.cmc_labour_validated_only", readonly=False)
