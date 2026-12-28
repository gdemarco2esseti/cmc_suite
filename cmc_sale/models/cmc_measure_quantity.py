from odoo import api, models


class CmcMeasureQuantity(models.Model):
    _inherit = "cmc.measure.quantity"

    @api.model
    def _cmc_feeder_profiles(self):
        return super()._cmc_feeder_profiles() + [{
            "key": "sale_orders",
            "model": "sale.order",
            "domain": [("state", "=", "sale")],
            "date_field": "date_order",
            "quantity": "__count",
            "driver": "cmc_sale.cmc_measure_sale_orders",
            "center_field": False,
            "object_field": "partner_id",
            "object_type": "customer",
        }]
