from lxml import etree

from odoo import api, fields, models

from .cmc_cost_element import SPECIFICITY


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_specificity = fields.Selection(SPECIFICITY, string="Fixed Cost Specificity", help="Prevails on the one of the nature.")
    cmc_categ_id = fields.Many2one(
        "product.category", string="Cost Product Family", index="btree_not_null",
        help="Family the cost belongs to when it names no product; it prevails on the category of the product.",
    )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        margin_list = self.env.ref("cmc_direct_costing.view_cmc_margin_line_list", raise_if_not_found=False)
        # why here and not in the XML: the product of a line comes with Accounting, which this module does not depend on
        if margin_list and view == margin_list and "product_id" in self._fields:
            arch.find(".//field[@name='cmc_cost_element_id']").addprevious(etree.Element("field", name="product_id"))
        return arch, view
