from odoo import api, fields, models

from odoo.addons.cmc_direct_costing.models.cmc_cost_element import SPECIFICITY


class CmcBudgetLine(models.Model):
    _inherit = "cmc.budget.line"

    product_id = fields.Many2one("product.product", check_company=True, index="btree_not_null")
    quantity = fields.Float(digits="Product Unit")
    cmc_specificity = fields.Selection(SPECIFICITY, string="Fixed Cost Specificity", help="Prevails on the one of the nature.")
    cmc_categ_id = fields.Many2one(
        "product.category", string="Cost Product Family", help="Family of a cost that names no product; it prevails on the category of the product.",
    )
    cmc_cost_amount_company = fields.Monetary(
        string="Cost", compute="_compute_cmc_cost_amount_company", currency_field="company_currency_id",
        help="The converted amount, a cost read as a positive figure.",
    )

    _quantity_positive = models.Constraint("CHECK(quantity >= 0)", "The quantity of a budget line cannot be negative.")

    @api.depends("amount_company")
    def _compute_cmc_cost_amount_company(self):
        for line in self:
            line.cmc_cost_amount_company = -line.amount_company
