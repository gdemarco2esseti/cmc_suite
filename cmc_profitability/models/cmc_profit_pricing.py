"""Pricing support (FS-0410 US-05): break-even order and surcharge per type of order. It computes: no price is ever written."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CmcProfitPricing(models.Model):
    _name = "cmc.profit.pricing"
    _description = "Pricing Simulation"
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    profit_run_id = fields.Many2one(
        "cmc.profit.run", string="Profitability Run", required=True, check_company=True, ondelete="restrict", index=True,
        domain="[('state', '=', 'done'), ('statement_method', '=', 'abc')]",
    )
    proportional_pct = fields.Float(
        string="Proportional Cost %", digits=(16, 2), compute="_compute_proportional_pct", store=True, readonly=False, precompute=True,
        help="Cost of the products in % of the revenue of the run.",
    )
    margin_pct = fields.Float(string="Margin %", digits=(16, 2), compute="_compute_margin_pct")
    order_amount = fields.Monetary(string="Order Amount")
    available_activity_ids = fields.Many2many("cmc.abc.activity", compute="_compute_available_activity_ids")
    line_ids = fields.One2many("cmc.profit.pricing.line", "pricing_id", string="Order Types", copy=True)

    @api.depends("profit_run_id")
    def _compute_available_activity_ids(self):
        # why: the activities of another model version carry the same names and have no rate in this run
        for pricing in self:
            pricing.available_activity_ids = pricing.profit_run_id.abc_run_id.activity_cost_ids.activity_id

    @api.depends("profit_run_id")
    def _compute_proportional_pct(self):
        for pricing in self:
            run = pricing.profit_run_id
            cost = run.variable_cost_total + run.product_sustaining_total
            pricing.proportional_pct = -cost / run.revenue_total * 100 if run.revenue_total else 0.0

    @api.depends("proportional_pct")
    def _compute_margin_pct(self):
        for pricing in self:
            pricing.margin_pct = 100.0 - pricing.proportional_pct

    @api.constrains("proportional_pct")
    def _check_margin(self):
        if any(pricing.proportional_pct >= 100 for pricing in self):
            raise ValidationError(self.env._("Without a margin no order breaks even: the proportional cost must be below 100%."))

    @api.constrains("order_amount")
    def _check_order_amount(self):
        if any(pricing.order_amount < 0 for pricing in self):
            raise ValidationError(self.env._("The amount of an order cannot be negative."))

    @api.constrains("profit_run_id")
    def _check_profit_run(self):
        if any(run.state != "done" or run.statement_method != "abc" for run in self.profit_run_id):
            raise ValidationError(self.env._("Use a computed profitability run with the ABC statement."))


class CmcProfitPricingLine(models.Model):
    _name = "cmc.profit.pricing.line"
    _description = "Pricing Simulation Order Type"
    _order = "id"

    pricing_id = fields.Many2one("cmc.profit.pricing", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="pricing_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="pricing_id.currency_id")
    name = fields.Char(string="Order Type", required=True)
    activity_ids = fields.Many2many(
        "cmc.abc.activity", "cmc_profit_pricing_line_activity_rel", "line_id", "activity_id", string="Activities per Order",
    )
    order_cost = fields.Monetary(compute="_compute_amounts")
    break_even_amount = fields.Monetary(compute="_compute_amounts")
    surcharge_amount = fields.Monetary(compute="_compute_amounts")

    @api.depends("activity_ids", "pricing_id.profit_run_id", "pricing_id.proportional_pct", "pricing_id.order_amount")
    def _compute_amounts(self):
        # one read of the rates for every simulation of the list
        runs = self.pricing_id.profit_run_id.abc_run_id
        costs = {}  # (run, activity) -> cost of one execution: the rate of a timed activity is per minute
        for row in self.env["cmc.abc.activity.cost"].search([("run_id", "in", runs.ids), ("activity_id", "in", self.activity_ids.ids)]):
            costs[row.run_id.id, row.activity_id.id] = row.run_id._cmc_executions_qty(row, 1) * row.rate
        for line in self:
            pricing = line.pricing_id
            abc = pricing.profit_run_id.abc_run_id
            cost = sum(costs.get((abc.id, activity.id), 0.0) for activity in line.activity_ids)
            margin = pricing.margin_pct / 100
            line.order_cost = cost
            line.break_even_amount = cost / margin if margin > 0 else 0.0
            line.surcharge_amount = max(cost - pricing.order_amount * margin, 0.0)
