from odoo import fields, models


class CmcOfferCheck(models.Model):
    _inherit = "cmc.offer.check"

    sale_order_id = fields.Many2one("sale.order", string="Quotation", readonly=True, copy=False, ondelete="cascade", index="btree_not_null")

    def _cmc_together(self):
        # the lines of one quotation ask for the same free hours
        return self.sale_order_id.sudo().cmc_offer_check_ids if self.sale_order_id else super()._cmc_together()  # why sudo: ids of the same analysis
