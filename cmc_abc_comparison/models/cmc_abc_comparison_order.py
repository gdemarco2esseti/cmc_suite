from odoo import api, fields, models


class CmcAbcComparisonOrder(models.Model):
    _name = "cmc.abc.comparison.order"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Quoted Order of a Cost Comparison"
    _cmc_run_field = "comparison_id"

    comparison_id = fields.Many2one("cmc.abc.comparison", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="comparison_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="comparison_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, ondelete="restrict")
    quantity = fields.Float(required=True, default=1.0, digits="Product Unit")
    cost_object_id = fields.Many2one(
        "cmc.cost.object", string="Order in ABC", domain="[('object_type', '=', 'order'), ('company_id', '=', company_id)]", ondelete="restrict",
        help="Empty: quantity x ABC unit cost of the product.",
    )
    markup_percent = fields.Float(string="Mark-up %", compute="_compute_markup_percent", store=True, readonly=False, precompute=True)
    price = fields.Monetary(string="Quoted Price", help="0 = traditional cost plus mark-up.")
    order_price = fields.Monetary(string="Order Price", compute="_compute_figures")
    traditional_cost = fields.Monetary(string="Traditional Cost", compute="_compute_figures")
    abc_cost = fields.Monetary(string="ABC Cost", compute="_compute_figures")
    traditional_result = fields.Monetary(string="Traditional Result", compute="_compute_figures")
    abc_result = fields.Monetary(string="ABC Result", compute="_compute_figures")
    abc_result_percent = fields.Float(string="ABC Result % of the Price", compute="_compute_figures", digits=(16, 2))
    cost_difference_percent = fields.Float(string="ABC against Traditional Cost %", compute="_compute_figures", digits=(16, 2))

    @api.depends("comparison_id")
    def _compute_markup_percent(self):
        for order in self:
            order.markup_percent = order.comparison_id.costing_run_id.markup_percent

    @api.depends("comparison_id.state", "product_id", "quantity", "cost_object_id", "markup_percent", "price")
    def _compute_figures(self):
        runs = self.comparison_id.abc_run_id
        object_costs = {
            (run.id, obj.id): amount
            for run, obj, amount in self.env["cmc.abc.result"]._read_group(
                [("run_id", "in", runs.ids), ("cost_object_id", "in", self.cost_object_id.ids)], ["run_id", "cost_object_id"], ["amount:sum"])
        }
        unit_costs = {(line.comparison_id.id, line.product_id.id): line for line in self.comparison_id.line_ids}
        for order in self:
            line = unit_costs.get((order.comparison_id.id, order.product_id.id))
            traditional = abc = price = 0.0
            if line:
                traditional = order.quantity * line.traditional_unit_cost
                abc = (object_costs.get((order.comparison_id.abc_run_id.id, order.cost_object_id.id), 0.0) if order.cost_object_id
                       else order.quantity * line.abc_unit_cost)
                price = order.price or traditional * (1 + order.markup_percent / 100)
            order.order_price = price
            order.traditional_cost = traditional
            order.abc_cost = abc
            order.traditional_result = price - traditional
            order.abc_result = price - abc
            order.abc_result_percent = (price - abc) / price * 100 if price else 0.0
            order.cost_difference_percent = (abc - traditional) / traditional * 100 if traditional else 0.0
