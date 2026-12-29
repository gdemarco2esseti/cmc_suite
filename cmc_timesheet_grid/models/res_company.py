from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_labour_validated_only = fields.Boolean(
        string="Validated Hours Only", help="The labour transfer reads the validated timesheets only.",
    )
