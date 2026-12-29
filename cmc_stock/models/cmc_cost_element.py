from odoo import api, models


class CmcCostElement(models.Model):
    _inherit = "cmc.cost.element"

    @api.model
    def _cmc_nature_fields(self):
        return [*super()._cmc_nature_fields(), ("product.category", "cmc_consumption_element_id"), ("res.company", "cmc_inventory_element_id")]
