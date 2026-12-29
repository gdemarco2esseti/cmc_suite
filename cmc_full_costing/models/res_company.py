from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_cross_subsidy_threshold = fields.Float(
        string="Cross-subsidy Signal %", default=10.0, help="Difference of the indirect unit cost between a single and a multiple base that is flagged.",
    )
