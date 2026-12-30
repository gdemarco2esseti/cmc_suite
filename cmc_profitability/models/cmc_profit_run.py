from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Command

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_abc_activity import PROFIT_LAYERS

OUTPUT_FIELDS = (
    "revenue_total", "gl_revenue", "variable_cost_total", "contribution_total", "product_sustaining_total",
    "cost_to_serve_total", "channel_cost_total", "business_sustaining_cost", "operating_profit", "capital_charge_total",
    "economic_profit", "ledger_cost", "assigned_cost", "unassigned_cost", "whale_total", "whale_peak", "whale_unrealized",
    "quadrant_margin_threshold", "quadrant_cost_threshold", "abc_coverage_pct",
    "distribution_cost_total", "service_cost_total", "supplier_activity_total", "reconciled_profit", "booked_variable_cost",
    "segment_cost_total", "unused_capacity_cost", "abc_traced_cost", "whale_peak_pct", "whale_peak_rank", "loss_count", "loss_amount",
    "unused_capacity_rate",
)
# texts of the header: cleared to False by Reset, not to 0.0
TEXT_OUTPUT_FIELDS = ("service_cost_source", "service_cost_method", "variable_cost_method", "compute_warning")
THRESHOLD_FIELDS = ("threshold_kind", "threshold_margin_pct", "threshold_cost_pct")
THRESHOLD_KINDS = [("average", "Weighted average"), ("median", "Median"), ("fixed", "Fixed values")]
SERVICE_SOURCES = [("abc", "ABC run"), ("drivers", "Simplified drivers"), ("none", "No service costs")]


class CmcProfitRun(models.Model):
    _name = "cmc.profit.run"
    _inherit = ["cmc.run.mixin", "cmc.reference.run.mixin"]
    _description = "Profitability Run"
    _order = "date_to desc, id desc"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    name = fields.Char(required=True, default=lambda self: self.env._("Profitability"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    abc_run_id = fields.Many2one("cmc.abc.run", string="ABC Run", check_company=True, domain="[('state', '=', 'done')]")
    cost_version_id = fields.Many2one(
        "cmc.plan.version", string="Unit Cost Version", check_company=True, domain="[('state', '=', 'done')]",
        help="Approved version whose unit costs price the products; empty = the most recent actual rates.",
    )
    unit_cost_driver_id = fields.Many2one("cmc.cost.driver", string="Unit Cost Driver", check_company=True)
    service_pool_ids = fields.One2many(
        "cmc.profit.service.pool", "run_id", string="Simplified Service Drivers", copy=True,
        help="Fallback when there is no ABC run: the cost of a few centers spread on the customers by a driver.",
    )
    without_service_costs = fields.Boolean(
        string="Without Service Costs", help="Compute product margins only, with no source of the service costs.",
    )
    capital_rate = fields.Float(string="Capital Rate %", help="Yearly cost of the capital tied up in receivables.")
    fin_analysis_id = fields.Many2one(
        "cmc.fin.analysis", string="Financial Analysis", check_company=True, domain="[('state', '=', 'done')]",
        help="Source of COIN and PFN of the SBU margin statement.",
    )
    sbu_line_ids = fields.One2many("cmc.profit.sbu.input", "run_id", string="SBU Capital", copy=True)
    whatif_surcharge = fields.Float(
        string="What-if Surcharge", help="Surcharge per small order added to the customer profit in the what-if column; never written to the results.",
    )
    whatif_min_order_amount = fields.Float(
        string="What-if Minimum Order", help="The surcharge applies to the orders whose untaxed amount is below it (0 = every order).",
    )

    statement_method = fields.Selection(
        [("layered", "Layered"), ("abc", "ABC")], string="Statement", required=True, compute="_compute_statement_method",
        store=True, readonly=False, precompute=True, help="A run of an ABC model version always uses the ABC statement.",
    )
    threshold_kind = fields.Selection(
        THRESHOLD_KINDS, string="Quadrant Thresholds", required=True, copy=False, compute="_compute_thresholds",
        store=True, readonly=False, precompute=True,
    )
    threshold_margin_pct = fields.Float(
        string="Margin Threshold %", digits=(16, 2), copy=False, compute="_compute_thresholds", store=True, readonly=False, precompute=True,
    )
    threshold_cost_pct = fields.Float(
        string="Cost-to-serve Threshold %", digits=(16, 2), copy=False, compute="_compute_thresholds",
        store=True, readonly=False, precompute=True,
    )
    full_service_cost = fields.Boolean(string="Full Service Cost View", help="A view for pricing: it moves no margin.")
    sga_rate = fields.Float(string="SG&A Rate %", help="Selling, general and administrative costs as a share of the ABC cost.")

    # ---- outputs
    segment_cost_total = fields.Monetary(readonly=True, copy=False, string="Segment Costs")
    unused_capacity_cost = fields.Monetary(readonly=True, copy=False, string="Unused Capacity")
    abc_traced_cost = fields.Monetary(readonly=True, copy=False, string="Traced Product Costs", help="Product costs traced by the ABC run.")
    whale_peak_pct = fields.Float(readonly=True, copy=False, digits=(16, 2), string="Peak %")
    whale_peak_rank = fields.Integer(readonly=True, copy=False, string="Customers at the Peak")
    loss_count = fields.Integer(readonly=True, copy=False, string="Customers with a Loss")
    loss_amount = fields.Monetary(readonly=True, copy=False, string="Total Losses")
    unused_capacity_rate = fields.Float(
        readonly=True, copy=False, digits=(16, 2), string="Unused Capacity Rate %", help="Unused capacity over the ABC cost, not over the spending.",
    )
    full_service_note = fields.Char(compute="_compute_full_service_note")
    revenue_total = fields.Monetary(readonly=True, copy=False)
    gl_revenue = fields.Monetary(readonly=True, copy=False, help="Revenue the general ledger had when the run was computed.")
    variable_cost_total = fields.Monetary(readonly=True, copy=False)
    contribution_total = fields.Monetary(readonly=True, copy=False)
    product_sustaining_total = fields.Monetary(readonly=True, copy=False)
    cost_to_serve_total = fields.Monetary(readonly=True, copy=False)
    channel_cost_total = fields.Monetary(readonly=True, copy=False)
    business_sustaining_cost = fields.Monetary(readonly=True, copy=False)
    operating_profit = fields.Monetary(readonly=True, copy=False)
    capital_charge_total = fields.Monetary(readonly=True, copy=False)
    economic_profit = fields.Monetary(readonly=True, copy=False)
    ledger_cost = fields.Monetary(readonly=True, copy=False, help="Analytic cost base of the span.")
    assigned_cost = fields.Monetary(readonly=True, copy=False)
    unassigned_cost = fields.Monetary(readonly=True, copy=False, help="Reported, never charged to a customer or a product.")
    whale_total = fields.Monetary(readonly=True, copy=False)
    whale_peak = fields.Monetary(readonly=True, copy=False)
    whale_unrealized = fields.Monetary(readonly=True, copy=False)
    quadrant_margin_threshold = fields.Float(readonly=True, copy=False, digits=(16, 2))
    quadrant_cost_threshold = fields.Float(readonly=True, copy=False, digits=(16, 2))
    abc_coverage_pct = fields.Float(
        string="ABC Coverage %", readonly=True, copy=False, digits=(16, 2),
        help="Months of the ABC run over the months of this run: below 100 the ABC costs cover part of the span only.",
    )
    distribution_cost_total = fields.Monetary(readonly=True, copy=False)
    service_cost_total = fields.Monetary(readonly=True, copy=False)
    supplier_activity_total = fields.Monetary(readonly=True, copy=False, help="ABC cost of the suppliers.")
    reconciled_profit = fields.Monetary(
        readonly=True, copy=False, help="Operating profit less the costs no layer takes: revenue kept less the cost base.",
    )
    booked_variable_cost = fields.Monetary(
        readonly=True, copy=False, help="Variable product cost of the cost base that the source of the service costs did not read.",
    )
    service_cost_source = fields.Selection(SERVICE_SOURCES, readonly=True, copy=False)
    service_cost_method = fields.Char(string="Service Cost Method", readonly=True, copy=False)
    variable_cost_method = fields.Char(string="Variable Cost Method", readonly=True, copy=False)
    compute_warning = fields.Text(readonly=True, copy=False)
    reconciliation_gl_revenue = fields.Monetary(compute="_compute_reconciliation", help="Revenue of the general ledger now.")
    reconciliation_difference = fields.Monetary(compute="_compute_reconciliation", help="General ledger revenue now less the revenue of this run.")
    missing_cost_product_ids = fields.Many2many(
        "product.product", "cmc_profit_run_missing_product_rel", "run_id", "product_id", readonly=True, copy=False,
        string="Products Without Unit Cost",
    )
    fact_ids = fields.One2many("cmc.profit.fact", "run_id")
    product_ids = fields.One2many("cmc.profit.product", "run_id")
    customer_ids = fields.One2many("cmc.profit.customer", "run_id")
    channel_ids = fields.One2many("cmc.profit.channel", "run_id")
    area_ids = fields.One2many("cmc.profit.area", "run_id")
    agent_ids = fields.One2many("cmc.profit.agent", "run_id")
    waterfall_ids = fields.One2many("cmc.profit.waterfall", "run_id")
    supplier_ids = fields.One2many("cmc.profit.supplier", "run_id")
    sbu_ids = fields.One2many("cmc.profit.sbu", "run_id")
    activity_line_ids = fields.One2many("cmc.profit.activity", "run_id")
    segment_ids = fields.One2many("cmc.profit.segment", "run_id")
    order_ids = fields.One2many("cmc.profit.order", "run_id")
    full_service_ids = fields.One2many("cmc.profit.full.service", "run_id")
    check_ids = fields.One2many("cmc.profit.check", "run_id", string="Checks")

    _cmc_input_fields = (
        "company_id", "date_from", "date_to", "abc_run_id", "cost_version_id", "unit_cost_driver_id", "capital_rate",
        "sbu_line_ids", "fin_analysis_id", "service_pool_ids", "without_service_costs", "statement_method", "full_service_cost",
        "sga_rate",
    )
    _cmc_editable_when_done = ("name", "whatif_surcharge", "whatif_min_order_amount", *THRESHOLD_FIELDS)
    _cmc_output_fields = (*OUTPUT_FIELDS, *TEXT_OUTPUT_FIELDS, "missing_cost_product_ids")
    _cmc_result_fields = (
        "fact_ids", "product_ids", "customer_ids", "channel_ids", "area_ids", "agent_ids", "waterfall_ids", "supplier_ids", "sbu_ids",
        "activity_line_ids", "segment_ids", "order_ids", "full_service_ids", "check_ids",
    )

    @api.model
    def _cmc_reference_domain(self):
        return [("revenue_total", "!=", 0)]

    @api.depends("abc_run_id")
    def _compute_statement_method(self):
        for run in self:
            run.statement_method = "abc" if run.abc_run_id.model_id else run.statement_method or "layered"

    @api.depends("company_id", "statement_method")
    def _compute_thresholds(self):
        for run in self:
            company = run.company_id
            run.threshold_kind = company.cmc_profit_threshold_kind or ("median" if run.statement_method == "abc" else "average")
            run.threshold_margin_pct = company.cmc_profit_threshold_margin
            run.threshold_cost_pct = company.cmc_profit_threshold_cost

    @api.depends("state", "full_service_cost")
    @api.depends_context("lang")
    def _compute_full_service_note(self):
        note = self.env._("Full service cost (includes unused capacity and SG&A at a rate): do not use it for elimination decisions")
        for run in self:
            run.full_service_note = note if run.full_service_cost and run.state == "done" else False

    @api.constrains("statement_method", "abc_run_id")
    def _check_statement_method(self):
        if any(run.abc_run_id.model_id and run.statement_method != "abc" for run in self):
            raise ValidationError(self.env._("A run on an ABC model version uses the ABC statement."))

    @api.constrains(*THRESHOLD_FIELDS)
    def _check_thresholds(self):
        if any(run.threshold_kind == "fixed" and not (run.threshold_margin_pct and run.threshold_cost_pct) for run in self):
            raise ValidationError(self.env._("Enter the value of the threshold."))

    def _cmc_check_threshold_writer(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager sets the thresholds of the quadrants."))

    @api.model_create_multi
    def create(self, vals_list):
        runs = super().create(vals_list)
        # why on the records: a default_ in the context fills a threshold only inside super().create()
        for run in runs:
            company = run.company_id
            proposed = (
                company.cmc_profit_threshold_kind or ("median" if run.statement_method == "abc" else "average"),
                company.cmc_profit_threshold_margin, company.cmc_profit_threshold_cost,
            )
            if tuple(run[name] for name in THRESHOLD_FIELDS) != proposed:
                runs._cmc_check_threshold_writer()
                break
        return runs

    def write(self, vals):
        thresholds = set(THRESHOLD_FIELDS) & vals.keys()
        if thresholds:
            self._cmc_check_threshold_writer()
        res = super().write(vals)
        if thresholds:
            self.filtered(lambda run: run.state == "done")._cmc_apply_thresholds()
        return res

    def _cmc_apply_thresholds(self):
        """The matrix of a computed run follows its thresholds: no figure moves."""
        # why sudo and sentinel: the quadrants are engine results, the right to set the thresholds is checked above
        for run in self.sudo().with_context(cmc_run_state=CMC_RUN_STATE):
            rows = run.customer_ids.filtered("partner_id")
            values = rows.read(["partner_id", "revenue", "product_margin", "cost_to_serve"], load=False)
            header = {}
            run._cmc_quadrants(values, header)
            by_quadrant = defaultdict(list)
            for row in values:
                by_quadrant[row["quadrant"]].append(row["id"])
            for quadrant, ids in by_quadrant.items():
                rows.browse(ids).write({"quadrant": quadrant})
            run.write(header)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(run.date_to < run.date_from for run in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))

    @api.depends("state", "company_id", "date_from", "date_to", "revenue_total")
    def _compute_reconciliation(self):
        for run in self:
            figures = run._cmc_reconciliation() if run.state == "done" else {}
            run.reconciliation_gl_revenue = figures.get("gl_revenue", 0.0)
            run.reconciliation_difference = figures.get("difference", 0.0)

    def _cmc_reset_values(self):
        return {
            **super()._cmc_reset_values(),
            **dict.fromkeys(OUTPUT_FIELDS, 0.0),
            "missing_cost_product_ids": [Command.clear()],
        }


class CmcProfitSbuInput(models.Model):
    _name = "cmc.profit.sbu.input"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Profitability Run SBU Capital"
    _order = "id"

    run_id = fields.Many2one("cmc.profit.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    sbu_value_id = fields.Many2one(
        "cmc.attribute.value", string="SBU", required=True, domain="[('attribute_id.code', '=', 'SBU')]",
    )
    coin_open = fields.Monetary(string="COIN opening")
    coin_close = fields.Monetary(string="COIN closing")
    pfn = fields.Monetary(string="PFN")
    capital_key = fields.Float(string="Capital Key %", help="Share of the financial analysis capital that the SBU holds.")


class CmcProfitServicePool(models.Model):
    _name = "cmc.profit.service.pool"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Profitability Run Service Cost Pool"
    _order = "id"
    _rec_name = "driver_id"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    run_id = fields.Many2one("cmc.profit.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    driver_id = fields.Many2one("cmc.cost.driver", string="Driver", required=True, check_company=True)
    layer = fields.Selection(PROFIT_LAYERS, required=True, default="service")
    center_ids = fields.Many2many(
        "account.analytic.account", "cmc_profit_service_pool_center_rel", "pool_id", "center_id", string="Cost Centers",
        required=True, check_company=True, domain="[('cmc_center_type', '!=', False)]",
    )
