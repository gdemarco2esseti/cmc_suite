from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_decision_approval_threshold = fields.Float(
        string="Second Approval Threshold", default=100000.0,
        help="Differential result, in absolute value, from which a decision needs a second approval.",
    )
    cmc_discount_rate = fields.Float(string="Discount Rate %", digits=(16, 4), help="Proposed on a replacement decision; 0 = none.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_decision_approval_threshold = fields.Float(related="company_id.cmc_decision_approval_threshold", readonly=False)
    cmc_discount_rate = fields.Float(related="company_id.cmc_discount_rate", readonly=False)
