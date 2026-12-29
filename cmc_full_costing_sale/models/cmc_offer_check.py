from odoo import api, fields, models


class CmcOfferCheck(models.Model):
    _inherit = "cmc.offer.check"

    sale_order_id = fields.Many2one("sale.order", string="Quotation", readonly=True, copy=False, ondelete="cascade", index="btree_not_null")

    @api.model
    def _cmc_engine_fields(self):
        return super()._cmc_engine_fields() | {"sale_order_id"}

    def _cmc_together(self):
        # the lines of one quotation ask for the same free hours
        return self.sale_order_id.sudo().cmc_offer_check_ids if self.sale_order_id else super()._cmc_together()  # why sudo: ids of the same analysis
