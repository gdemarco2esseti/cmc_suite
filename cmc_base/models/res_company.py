from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_closed_period_count = fields.Integer(
        readonly=True, copy=False, help="Closed control periods of the company: lets the period guards skip the lookup when it is 0.",
    )
