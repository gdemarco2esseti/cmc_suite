from odoo import fields, models


class ProductCategory(models.Model):
    _inherit = "product.category"

    # CdG configuration: a Stock manager reads the category but does not write these two (the bridge reads them in sudo)
    cmc_consumption_element_id = fields.Many2one(
        "cmc.cost.element", string="Consumption Nature", company_dependent=True, groups="cmc_base.group_cmc_manager",
        help="Nature of the cost when the products of the category are consumed. Empty: the category is not booked.",
    )
    cmc_consumption_timing = fields.Selection(
        selection=[("pick", "At picking"), ("delivery", "At customer delivery")], string="Consumption Timing",
        default="pick", groups="cmc_base.group_cmc_manager",
    )
