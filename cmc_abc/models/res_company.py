from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_abc_campaign_ids = fields.One2many("cmc.abc.campaign", "company_id", string="ABC Campaigns")
