from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def action_cmc_cost_sheets(self):
        """The cost sheets of the product, the last period first."""
        action = self.env["ir.actions.act_window"]._for_xml_id("cmc_full_costing.action_cmc_costing_sheet")
        action["domain"] = [("product_id", "in", self.ids)]
        return action


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def action_cmc_cost_sheets(self):
        return self.with_context(active_test=False).product_variant_ids.action_cmc_cost_sheets()
