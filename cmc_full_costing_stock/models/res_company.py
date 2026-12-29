from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_standard_cost_threshold = fields.Float(
        string="Standard Cost Difference %", default=2.0, help="Difference between the management and the Odoo unit cost above which an update is proposed.",
    )
