from odoo import api, models


class CmcMeasureQuantity(models.Model):
    _inherit = "cmc.measure.quantity"

    @api.model
    def _cmc_feeder_profiles(self):
        sold = {
            "key": "account_sold_qty",
            "model": "account.move.line",
            "date_field": "date",
            "quantity": "quantity",
            "uom_field": "product_uom_id",
            "driver": "cmc_account.cmc_measure_sold_qty",
            "center_field": False,
            "object_field": "product_id",
            "object_type": "product",
        }
        # one profile per direction: a credit note takes its quantity back in its own month
        sold_profiles = [
            {**sold, "sign": sign, "domain": [
                ("parent_state", "=", "posted"),
                ("move_id.move_type", "=", move_type),
                ("display_type", "=", "product"),
                ("product_id", "!=", False),
            ]}
            for move_type, sign in (("out_invoice", 1), ("out_refund", -1))
        ]
        return super()._cmc_feeder_profiles() + sold_profiles + [{
            "key": "account_customer_invoice_lines",
            "model": "account.move.line",
            "domain": [
                ("parent_state", "=", "posted"),
                ("move_id.move_type", "=", "out_invoice"),
                ("display_type", "=", "product"),
                ("partner_id", "!=", False),
            ],
            "date_field": "date",
            "quantity": "__count",
            "driver": "cmc_account.cmc_measure_customer_invoice_lines",
            "center_field": False,
            "object_field": "partner_id",
            "object_type": "customer",
        }]
