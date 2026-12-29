from odoo import api, models


class CmcMeasureQuantity(models.Model):
    _inherit = "cmc.measure.quantity"

    @api.model
    def _cmc_feeder_profiles(self):
        return super()._cmc_feeder_profiles() + [{
            "key": "stock_moves",
            "model": "stock.move",
            "domain": [("state", "=", "done")],
            "date_field": "date",
            "quantity": "__count",
            "driver": "cmc_stock.cmc_measure_stock_moves",
            "center_field": False,
            "object_field": False,
        }]
