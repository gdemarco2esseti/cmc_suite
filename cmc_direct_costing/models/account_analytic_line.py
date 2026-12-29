from odoo import fields, models

from .cmc_cost_element import SPECIFICITY


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_specificity = fields.Selection(SPECIFICITY, string="Fixed Cost Specificity", help="Prevails on the one of the nature.")
    cmc_categ_id = fields.Many2one(
        "product.category", string="Cost Product Family", index="btree_not_null",
        help="Family the cost belongs to when it names no product; it prevails on the category of the product.",
    )
