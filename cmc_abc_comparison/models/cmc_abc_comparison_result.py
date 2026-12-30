from odoo import fields, models


class CmcAbcComparisonLine(models.Model):
    _name = "cmc.abc.comparison.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Traditional and ABC Cost of a Product"
    _order = "comparison_id, product_id"
    _rec_name = "product_id"

    comparison_id = fields.Many2one("cmc.abc.comparison", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="comparison_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="comparison_id.currency_id")
    # why stored on the line: a Responsible reads the lines and not the header, and groups them by comparison
    comparison_name = fields.Char(string="Comparison Name", related="comparison_id.name", store=True)
    date_from = fields.Date(related="comparison_id.date_from", store=True)
    date_to = fields.Date(related="comparison_id.date_to", store=True)
    product_id = fields.Many2one("product.product", required=True, index=True, ondelete="restrict")
    volume = fields.Float(digits="Product Unit")
    traditional_unit_cost = fields.Float(string="Traditional Unit Cost", digits="Product Price", aggregator=None)
    traditional_cost = fields.Monetary(string="Traditional Cost")
    abc_unit_cost = fields.Float(string="ABC Unit Cost", digits="Product Price", aggregator=None)
    abc_cost = fields.Monetary(string="ABC Cost")
    difference_amount = fields.Monetary(string="Difference", help="ABC cost - traditional cost.")
    difference_percent = fields.Float(string="Difference %", digits=(16, 2), aggregator=None)
    is_highlighted = fields.Boolean(string="Above the Signal")
    costing_flag = fields.Selection(
        selection=lambda self: self.env["cmc.abc.result"]._fields["costing_flag"]._description_selection(self.env), string="Traditional Costing")
    # why: the activity with the largest difference may belong to a center the Responsible does not answer for
    main_activity_id = fields.Many2one("cmc.abc.activity", string="Activity with the Largest Difference", groups="cmc_base.group_cmc_direction")
    main_activity_amount = fields.Monetary(string="ABC Cost of that Activity", groups="cmc_base.group_cmc_direction")
    complexity_index = fields.Float(digits="Product Price", aggregator=None, help="Batch and product level activity cost per unit.")
    quadrant = fields.Selection(
        [
            ("high_volume_low_complexity", "High volume, low complexity: over-costed by the traditional method"),
            ("low_volume_high_complexity", "Low volume, high complexity: under-costed"),
            ("high_volume_high_complexity", "High volume, high complexity"),
            ("low_volume_low_complexity", "Low volume, low complexity"),
        ],
        group_expand=True,
    )
    note = fields.Char()
    only_method = fields.Selection(
        [("traditional", "Traditional only"), ("abc", "ABC only")], help="The method that alone holds the product; empty when both do.")
    revenue = fields.Monetary(help="Revenue frozen on the full costing run.")
    traditional_margin = fields.Monetary(string="Traditional Margin")
    abc_margin = fields.Monetary(string="ABC Margin")
    center_ids = fields.Many2many("account.analytic.account", string="Centers", help="Centers that charge the product in full costing.")
    detail_ids = fields.One2many("cmc.abc.comparison.detail", "line_id", string="Detail")

    def _cmc_open_result(self, model, run):
        return {
            "type": "ir.actions.act_window", "name": self.product_id.display_name, "res_model": model, "view_mode": "list,form",
            "domain": [("run_id", "=", run.id), ("product_id", "=", self.product_id.id)],
        }

    def action_open_traditional(self):
        self.ensure_one()
        return self._cmc_open_result("cmc.costing.result", self.comparison_id.sudo().costing_run_id)  # why sudo: the Responsible has no header

    def action_open_abc(self):
        self.ensure_one()
        return self._cmc_open_result("cmc.abc.result", self.comparison_id.sudo().abc_run_id)  # why sudo: see above


class CmcAbcComparisonDetail(models.Model):
    _name = "cmc.abc.comparison.detail"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Cause of the Difference of a Product"
    _order = "line_id, is_main_cause desc, kind, id"

    line_id = fields.Many2one("cmc.abc.comparison.line", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="line_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="line_id.currency_id")
    kind = fields.Selection([("direct", "Direct cost"), ("activity", "Activity"), ("center", "Center"), ("object", "Other cost objects")], required=True)
    activity_id = fields.Many2one("cmc.abc.activity")
    is_main_cause = fields.Boolean(string="Main Cause")
    center_id = fields.Many2one("account.analytic.account", string="Center")
    driver_id = fields.Many2one("cmc.cost.driver", string="Driver")
    driver_qty = fields.Float(string="Driver Quantity")
    rate = fields.Float(digits=(16, 6), aggregator=None)
    traditional_amount = fields.Monetary(string="Traditional Cost")
    abc_amount = fields.Monetary(string="ABC Cost")
    difference = fields.Monetary()


class CmcAbcComparisonItem(models.Model):
    _name = "cmc.abc.comparison.item"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Perimeter Reconciliation Row"
    _order = "comparison_id, id"

    comparison_id = fields.Many2one("cmc.abc.comparison", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="comparison_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="comparison_id.currency_id")
    code = fields.Char(required=True)
    label = fields.Char(required=True)
    product_id = fields.Many2one("product.product", ondelete="restrict")
    traditional_amount = fields.Monetary(string="Traditional")
    abc_amount = fields.Monetary(string="ABC")
