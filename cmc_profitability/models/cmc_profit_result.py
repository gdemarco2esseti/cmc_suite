from odoo import api, fields, models

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .res_partner import CAUTION_LABELS

FLOOR_STATUS = [("ok", "OK"), ("below_full", "Below full cost"), ("below_variable", "Below variable cost")]


class CmcProfitResult(models.AbstractModel):
    _name = "cmc.profit.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Profitability result row"

    run_id = fields.Many2one("cmc.profit.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")

    def _cmc_open_bill(self, objects):
        """The flows of the ABC run that reach ``objects``: their bill of activities."""
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Bill of activities"),
            "res_model": "cmc.abc.flow",
            "view_mode": "list,form",
            "domain": [
                ("run_id", "=", self.run_id.abc_run_id.id), ("target_object_id", "in", objects.ids),
                ("stage", "in", ("trace", "object")),
            ],
        }

    def _cmc_value_objects(self, value):
        return self.env["cmc.cost.object"].search(
            [("res_model", "=", "cmc.attribute.value"), ("res_id", "=", value.id), ("company_id", "=", self.company_id.id)])


class CmcProfitFact(models.Model):
    _name = "cmc.profit.fact"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Profit Fact (product x customer x salesperson x month)"
    _order = "date, id"

    date = fields.Date(index=True, help="First day of the month.")
    product_id = fields.Many2one("product.product", index=True)
    partner_id = fields.Many2one("res.partner", string="Customer", index=True)
    salesperson_id = fields.Many2one("res.users", index=True)
    segment_value_id = fields.Many2one("cmc.attribute.value", string="Segment")
    channel_value_id = fields.Many2one("cmc.attribute.value", string="Channel")
    sbu_value_id = fields.Many2one("cmc.attribute.value", string="SBU")
    product_object_id = fields.Many2one("cmc.cost.object")
    customer_object_id = fields.Many2one("cmc.cost.object")
    quantity = fields.Float()
    revenue = fields.Monetary()
    list_amount = fields.Monetary()
    discount_amount = fields.Monetary()
    unit_price = fields.Float(digits=(16, 4), aggregator=None)
    variable_unit_cost = fields.Float(digits=(16, 4), aggregator=None)
    full_unit_cost = fields.Float(digits=(16, 4), aggregator=None)
    variable_cost = fields.Monetary()
    contribution_margin = fields.Monetary()
    product_sustaining_cost = fields.Monetary()
    floor_status = fields.Selection(FLOOR_STATUS)
    can_open = fields.Boolean(string="Can Open Journal Items", compute="_compute_can_open")

    @api.depends_context("uid")
    def _compute_can_open(self):
        self.can_open = self.env["account.move.line"].has_access("read")

    def action_cmc_open_journal_items(self):
        """Drill-down by domain on the posted income items of the fact; the action runs as the user."""
        self.ensure_one()
        run = self.run_id
        start = max(self.date, run.date_from)
        end = min(month_end(self.date), run.date_to)
        domain = [
            ("parent_state", "=", "posted"),
            ("company_id", "=", run.company_id.id),
            ("date", ">=", start),
            ("date", "<=", end),
            ("account_id.account_type", "in", ("income", "income_other")),
            ("product_id", "=", self.product_id.id or False),
            ("move_id.invoice_user_id", "=", self.salesperson_id.id or False),
        ]
        domain.append(("partner_id.commercial_partner_id", "=", self.partner_id.id) if self.partner_id else ("partner_id", "=", False))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Journal items"),
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "domain": domain,
        }


class CmcProfitProduct(models.Model):
    _name = "cmc.profit.product"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Product Profitability"
    _order = "rank, id"
    _rec_name = "product_id"

    product_id = fields.Many2one("product.product", index=True)
    cost_object_id = fields.Many2one("cmc.cost.object")
    sbu_value_id = fields.Many2one("cmc.attribute.value", string="SBU")
    quantity = fields.Float()
    revenue = fields.Monetary()
    variable_cost = fields.Monetary()
    contribution_margin = fields.Monetary()
    product_sustaining_cost = fields.Monetary()
    product_margin = fields.Monetary()
    avg_price = fields.Float(digits=(16, 4), aggregator=None)
    variable_unit_cost = fields.Float(digits=(16, 4), aggregator=None)
    full_unit_cost = fields.Float(digits=(16, 4), aggregator=None)
    floor_status = fields.Selection(FLOOR_STATUS)
    rank = fields.Integer(aggregator=False)
    cumulative_profit = fields.Monetary(aggregator="max")
    cumulative_profit_pct = fields.Float(digits=(16, 2), aggregator="max")
    categ_id = fields.Many2one("product.category", string="Product Family", index=True)
    abc_cost = fields.Monetary(string="ABC Cost")
    abc_unit_cost = fields.Float(string="ABC Unit Cost", digits=(16, 4), aggregator=None)
    unit_margin = fields.Float(digits=(16, 4), aggregator=None)

    def action_cmc_open_bill(self):
        """The bill of activities of the product in the ABC run."""
        self.ensure_one()
        return self._cmc_open_bill(self.cost_object_id)


class CmcProfitCustomer(models.Model):
    _name = "cmc.profit.customer"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Customer Profitability"
    _order = "rank, id"
    _rec_name = "partner_id"

    partner_id = fields.Many2one("res.partner", string="Customer", index=True)
    cost_object_id = fields.Many2one("cmc.cost.object")
    segment_value_id = fields.Many2one("cmc.attribute.value", string="Segment")
    channel_value_id = fields.Many2one("cmc.attribute.value", string="Channel")
    revenue = fields.Monetary()
    variable_cost = fields.Monetary()
    contribution_margin = fields.Monetary(string="M1 Contribution")
    product_sustaining_cost = fields.Monetary()
    product_margin = fields.Monetary(string="M2 Product Margin")
    distribution_cost = fields.Monetary()
    distribution_margin = fields.Monetary()
    service_cost = fields.Monetary()
    cost_to_serve = fields.Monetary()
    served_margin = fields.Monetary(string="M3 Served Margin")
    # why kept: the runs computed before the layered statement spread the channel cost on their customers
    channel_cost = fields.Monetary()
    customer_profit = fields.Monetary(string="M4 Customer Profit")
    # why no aggregator: the mean of percentages is not the percentage of the group
    customer_margin_pct = fields.Float(string="Customer Margin %", digits=(16, 2), aggregator=False)
    country_id = fields.Many2one("res.country", index=True)
    country_state_id = fields.Many2one("res.country.state", string="State", index=True)
    salesperson_ids = fields.Many2many(
        "res.users", "cmc_profit_customer_agent_rel", "row_id", "user_id", string="Agents",
    )
    caution_label = fields.Selection(CAUTION_LABELS, default="none")
    caution_hint = fields.Char(compute="_compute_caution_hint")
    receivable_balance = fields.Monetary()
    capital_charge = fields.Monetary()
    economic_profit = fields.Monetary()
    order_count = fields.Integer()
    list_amount = fields.Monetary()
    discount_amount = fields.Monetary()
    off_invoice_amount = fields.Monetary()
    pocket_amount = fields.Monetary()
    # why compute_sudo: the Responsible reads his rows, not the run nor the orders the surcharge is counted on
    whatif_profit = fields.Monetary(compute="_compute_whatif_profit", compute_sudo=True, help="Customer profit plus the surcharge of the run on its small orders.")
    rank = fields.Integer(aggregator=False)
    # why groups: one divided by the other is the operating profit of the company, which the Responsible does not see
    cumulative_profit = fields.Monetary(aggregator="max", groups="cmc_base.group_cmc_direction")
    cumulative_profit_pct = fields.Float(digits=(16, 2), aggregator="max", groups="cmc_base.group_cmc_direction")
    net_margin_pct = fields.Float(string="Net Margin %", digits=(16, 2), aggregator=False)
    cost_to_serve_pct = fields.Float(string="Cost to Serve %", digits=(16, 2), aggregator=False)
    quadrant = fields.Selection([
        ("passive", "Passive (high margin, low cost-to-serve)"),
        ("carriage", "Savvy (high margin, high cost-to-serve)"),
        ("bargain", "Cheap (low margin, low cost-to-serve)"),
        ("aggressive", "Aggressive (low margin, high cost-to-serve)"),
        ("no_revenue", "Without revenue"),
    ])
    # why groups: as the cumulative profit, a revenue over its share is the revenue of the company
    cumulative_revenue_pct = fields.Float(
        string="Cumulative Revenue %", digits=(16, 2), aggregator="max", groups="cmc_base.group_cmc_direction",
    )
    cumulative_count_pct = fields.Float(
        string="Cumulative Customers %", digits=(16, 2), aggregator="max", groups="cmc_base.group_cmc_direction",
    )
    suggested_actions = fields.Text(compute="_compute_suggested_actions")
    activity_line_ids = fields.One2many("cmc.profit.activity", "customer_row_id", string="Activities")
    has_process_cost = fields.Boolean(compute="_compute_has_process_cost")
    surcharge_over_list = fields.Monetary(string="Surcharge over the List", compute="_compute_surcharge_over_list")

    @api.depends("activity_line_ids.process_unit_cost", "activity_line_ids.process_unit_cost_company")
    def _compute_has_process_cost(self):
        for row in self:
            row.has_process_cost = any(line.process_unit_cost or line.process_unit_cost_company for line in row.activity_line_ids)

    @api.depends("discount_amount")
    def _compute_surcharge_over_list(self):
        # discount = invoice - list: positive when the price is above the list, which is a surcharge
        for row in self:
            row.surcharge_over_list = max(row.discount_amount, 0.0)

    @api.depends("quadrant")
    @api.depends_context("lang")
    def _compute_suggested_actions(self):
        actions = {
            "passive": self.env._("Protect and retain the customer: it earns well and is cheap to serve."),
            "carriage": self.env._("Reduce the cost to serve: surcharges or an a la carte price list on the expensive services."),
            "bargain": self.env._("Give volume discounts only to customers that are cheap to serve, and move the mix to richer products."),
            "aggressive": self.env._(
                "Improve the internal processes, share the bill of activities with the customer, use menu-based pricing, "
                "reduce the discount; give the customer up only as the last step."),
        }
        for row in self:
            row.suggested_actions = actions.get(row.quadrant, False)

    @api.depends("caution_label")
    @api.depends_context("lang")
    def _compute_caution_hint(self):
        hint = self.env._("New customer: judge it over its whole life cycle, not on one period.")
        for row in self:
            row.caution_hint = hint if row.caution_label == "new" else False

    @api.depends("customer_profit", "partner_id", "run_id.whatif_surcharge", "run_id.whatif_min_order_amount")
    def _compute_whatif_profit(self):
        # one grouped read per run, however many rows the list shows
        for run, rows in self.grouped("run_id").items():
            profit = run._cmc_whatif_surcharge(run.whatif_surcharge, run.whatif_min_order_amount)
            for row in rows:
                row.whatif_profit = profit.get(row.partner_id.id, row.customer_profit)


class CmcProfitChannel(models.Model):
    _name = "cmc.profit.channel"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Channel Profitability"
    _order = "id"
    _rec_name = "channel_value_id"

    channel_value_id = fields.Many2one("cmc.attribute.value", string="Channel")
    revenue = fields.Monetary()
    served_margin = fields.Monetary()
    channel_cost = fields.Monetary()
    channel_margin = fields.Monetary()
    channel_label = fields.Char(string="Channel Name", compute="_compute_channel_label")

    @api.depends("channel_value_id")
    @api.depends_context("lang")
    def _compute_channel_label(self):
        for row in self:
            row.channel_label = row.channel_value_id.display_name or self.env._("Not assigned")

    def action_cmc_open_bill(self):
        """The activities that stay on the channel."""
        self.ensure_one()
        return self._cmc_open_bill(self._cmc_value_objects(self.channel_value_id))


class CmcProfitLayerRow(models.AbstractModel):
    _name = "cmc.profit.layer.row"
    _inherit = ["cmc.profit.result"]
    _description = "Layered profitability row"
    _order = "id"

    revenue = fields.Monetary()
    variable_cost = fields.Monetary()
    product_sustaining_cost = fields.Monetary()
    product_margin = fields.Monetary()
    distribution_cost = fields.Monetary()
    distribution_margin = fields.Monetary()
    service_cost = fields.Monetary()
    cost_to_serve = fields.Monetary()
    served_margin = fields.Monetary(string="Customer Margin")
    capital_charge = fields.Monetary()
    economic_profit = fields.Monetary()


class CmcProfitArea(models.Model):
    _name = "cmc.profit.area"
    _inherit = ["cmc.profit.layer.row"]
    _description = "Area Profitability"
    _rec_name = "country_id"

    country_id = fields.Many2one("res.country", index=True)
    country_state_id = fields.Many2one("res.country.state", string="State", index=True)


class CmcProfitAgent(models.Model):
    _name = "cmc.profit.agent"
    _inherit = ["cmc.profit.layer.row"]
    _description = "Agent Profitability"
    _rec_name = "salesperson_id"

    salesperson_id = fields.Many2one("res.users", string="Agent", index=True)
    agent_label = fields.Char(string="Agent Name", compute="_compute_agent_label")

    @api.depends("salesperson_id")
    @api.depends_context("lang")
    def _compute_agent_label(self):
        for row in self:
            row.agent_label = row.salesperson_id.display_name or self.env._("Not assigned")


class CmcProfitWaterfall(models.Model):
    _name = "cmc.profit.waterfall"
    _inherit = ["cmc.profit.result"]
    _description = "Price Waterfall Element Amount"
    _order = "partner_id, element_id"
    _rec_name = "element_id"

    partner_id = fields.Many2one("res.partner", string="Customer", index=True)
    element_id = fields.Many2one("cmc.profit.price.element", ondelete="cascade")
    amount = fields.Monetary()


class CmcProfitSupplier(models.Model):
    _name = "cmc.profit.supplier"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Supplier Total Cost of Ownership"
    _order = "rank, id"
    _rec_name = "partner_id"

    partner_id = fields.Many2one("res.partner", string="Supplier", index=True)
    cost_object_id = fields.Many2one("cmc.cost.object")
    purchase_amount = fields.Monetary()
    activity_cost = fields.Monetary()
    tco = fields.Monetary(string="Total Cost of Ownership")
    tco_index = fields.Float(digits=(16, 4), aggregator=None)
    rank = fields.Integer(aggregator=False)


class CmcProfitSbu(models.Model):
    _name = "cmc.profit.sbu"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "SBU Margin and Cash Flow"
    _order = "id"
    _rec_name = "sbu_value_id"

    sbu_value_id = fields.Many2one("cmc.attribute.value", string="SBU")
    revenue = fields.Monetary()
    variable_cost = fields.Monetary()
    product_sustaining_cost = fields.Monetary()
    mslc = fields.Monetary(string="MSLC", help="Semi-gross contribution margin: revenue + variable + product-sustaining cost.")
    coin_open = fields.Monetary(string="COIN opening")
    coin_close = fields.Monetary(string="COIN closing")
    pfn = fields.Monetary(string="PFN")
    equity = fields.Monetary(string="Notional equity", help="Closing COIN less net financial position.")
    roce = fields.Float(digits=(16, 2), string="ROCE %", aggregator=None)
    growth = fields.Float(digits=(16, 2), string="g %", aggregator=None)
    cash_flow = fields.Monetary(string="FCN", help="Net cash flow: MSLC less the COIN growth.")
    sustainable = fields.Boolean()
    capital_charge = fields.Monetary()
    economic_profit = fields.Monetary()
    sbu_label = fields.Char(string="SBU Name", compute="_compute_sbu_label")

    @api.depends("sbu_value_id")
    @api.depends_context("lang")
    def _compute_sbu_label(self):
        for row in self:
            row.sbu_label = row.sbu_value_id.display_name or self.env._("Not assigned")
