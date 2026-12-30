from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_quadrant_volume = fields.Float(string="Volume Threshold", help="Above it a product has a high volume. 0 = median of the products.")
    cmc_quadrant_complexity = fields.Float(
        string="Complexity Threshold", help="Batch and product level cost per unit from which a product is complex. 0 = median of the products.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_quadrant_volume = fields.Float(related="company_id.cmc_quadrant_volume", readonly=False)
    cmc_quadrant_complexity = fields.Float(related="company_id.cmc_quadrant_complexity", readonly=False)
