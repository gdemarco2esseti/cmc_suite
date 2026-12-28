from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_inventory_center_id = fields.Many2one(
        "account.analytic.account", string="Inventory Differences Center", check_company=True,
        help="Cost center that receives scraps and inventory adjustments.",
    )
    cmc_inventory_element_id = fields.Many2one(
        "cmc.cost.element", string="Inventory Differences Nature", check_company=True,
        help="Nature of scraps and inventory adjustments. Empty: they are not booked.",
    )
    @api.constrains("cmc_inventory_element_id")
    def _check_cmc_inventory_element(self):
        self.cmc_inventory_element_id._cmc_check_not_figurative()

    cmc_goods_center_id = fields.Many2one(
        "account.analytic.account", string="Goods Center", check_company=True,
        help="Cost center that receives the goods delivered to customers.",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_inventory_center_id = fields.Many2one(related="company_id.cmc_inventory_center_id", readonly=False)
    cmc_inventory_element_id = fields.Many2one(related="company_id.cmc_inventory_element_id", readonly=False)
    cmc_goods_center_id = fields.Many2one(related="company_id.cmc_goods_center_id", readonly=False)
