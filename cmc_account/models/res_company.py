from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_unclassified_threshold = fields.Monetary(
        string="Unclassified Costs Tolerance", currency_field="currency_id", default=0.0,
        help="A control period cannot be closed while the cost lines without behavior of the month exceed this amount.",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_unclassified_threshold = fields.Monetary(
        related="company_id.cmc_unclassified_threshold", readonly=False, currency_field="currency_id",
    )
