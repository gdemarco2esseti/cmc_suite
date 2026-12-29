from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    # why: DL-498, the record rules of the Responsible ask here whether a blind campaign is open
    cmc_abc_campaign_ids = fields.One2many("cmc.abc.campaign", "company_id", string="ABC Campaigns")
