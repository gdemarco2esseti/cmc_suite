from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_amount, format_date

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_CONFIRM_FIELDS
from odoo.addons.cmc_base.models.cmc_utils import month_range

RESULTS = ("direct_result", "full_result", "suspended_fixed", "released_fixed", "unused_capacity", "internal_margin", "unexplained_difference")
# what a line takes from the valuation as it is
COPIED = ("opening_quantity", "produced_quantity", "sold_quantity", "closing_quantity", "opening_variable", "opening_industrial", "closing_variable", "closing_industrial")
# the variable costs of direct costing that full costing puts into the inventories
INVENTORIABLE = ("variable_industrial", "variable_indirect")


class CmcCostingReconciliation(models.Model):
    """FS-0302: why the direct and the full costing results of a period differ."""

    _name = "cmc.costing.reconciliation"
    _inherit = ["cmc.run.mixin"]
    _description = "Direct/Full Costing Reconciliation"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    _cmc_input_fields = ("company_id", "date_from", "date_to", "version_id", "margin_run_id", "valuation_id")
    _cmc_result_fields = ("line_ids",)
    _cmc_output_fields = (*CMC_CONFIRM_FIELDS, *RESULTS)

    name = fields.Char(required=True, compute="_compute_name", store=True, readonly=False, precompute=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    version_id = fields.Many2one(
        "cmc.plan.version", string="Version", check_company=True, domain="[('version_type', 'in', ('budget', 'forecast')), ('company_id', '=', company_id)]",
        help="Empty = actual.",
    )
    margin_run_id = fields.Many2one(
        "cmc.margin.run", string="Direct Costing Run", check_company=True, ondelete="restrict", index="btree_not_null",
        compute="_compute_sources", store=True, readonly=False, copy=False, domain="[('state', '=', 'done'), ('company_id', '=', company_id)]",
    )
    valuation_id = fields.Many2one(
        "cmc.inventory.valuation", string="Full Costing Inventories", check_company=True, ondelete="restrict", index="btree_not_null",
        compute="_compute_sources", store=True, readonly=False, copy=False,
        domain="[('state', '=', 'done'), ('valuation_level', '=', 'industrial'), ('company_id', '=', company_id)]",
        help="The valuation at industrial cost of the full costing run of the period.",
    )
    costing_run_id = fields.Many2one(related="valuation_id.costing_run_id", string="Full Costing Run")
    flow_criterion = fields.Selection(related="valuation_id.flow_criterion")
    header_text = fields.Char(string="Criteria", compute="_compute_header_text")
    line_ids = fields.One2many("cmc.costing.reconciliation.line", "reconciliation_id", string="Products", readonly=True, copy=False)

    direct_result = fields.Monetary(string="Direct Costing Result", readonly=True, copy=False)
    full_result = fields.Monetary(string="Full Costing Result", readonly=True, copy=False)
    suspended_fixed = fields.Monetary(string="Fixed Costs Suspended", readonly=True, copy=False)
    released_fixed = fields.Monetary(string="Fixed Costs Released", readonly=True, copy=False)
    unused_capacity = fields.Monetary(readonly=True, copy=False, help="Already a cost of the period in both results.")
    internal_margin = fields.Monetary(
        string="Change of Internal Margin", readonly=True, copy=False, help="Internal services charged above their cost and still in stock.")
    unexplained_difference = fields.Monetary(readonly=True, copy=False)

    reconciliation_json = fields.Json(compute="_compute_statement_json")
    contribution_json = fields.Json(compute="_compute_statement_json")

    @api.depends("date_from", "date_to")
    def _compute_name(self):
        for run in self:
            run.name = self.env._("Reconciliation %s", run._cmc_period_label()) if run.date_from and run.date_to else self.env._("Reconciliation")

    @api.depends("company_id", "date_from", "date_to", "version_id")
    def _compute_sources(self):
        for run in self:
            run.margin_run_id = run._cmc_proposed_margin_run()
            run.valuation_id = run._cmc_proposed_valuation()

    @api.depends("valuation_id.flow_criterion", "valuation_id.costing_run_id.capacity_ids.reference_level")
    @api.depends_context("lang")
    def _compute_header_text(self):
        for run in self:
            valuation = run.valuation_id
            if not valuation:
                run.header_text = False
                continue
            flow = dict(valuation._fields["flow_criterion"]._description_selection(self.env))[valuation.flow_criterion]
            costing = valuation.costing_run_id
            labels = dict(costing._fields["capacity_reference"]._description_selection(self.env))
            # why sudo: the words only, for who reads the reconciliation
            levels = [level for level in dict.fromkeys(costing.sudo().capacity_ids.mapped("reference_level")) if level and level != "actual"]
            basis = self.env._("%s capacity", " / ".join(labels[level].lower() for level in levels)) if levels else self.env._("actual production")
            run.header_text = self.env._("%(flow)s · coefficient on %(basis)s", flow=flow, basis=basis)

    @api.depends("state", "line_ids")
    @api.depends_context("lang")
    def _compute_statement_json(self):
        for run in self:
            done = run.state == "done"
            run.reconciliation_json = run._cmc_payload("reconciliation") if done else False
            run.contribution_json = run._cmc_payload("contribution") if done else False

    def action_open_statement(self):
        statement = self.env["cmc.costing.reconciliation.statement"].create({"reconciliation_ids": [(6, 0, self.ids)]})
        return {
            "type": "ir.actions.act_window", "name": self.env._("Cumulated View"), "res_model": statement._name, "res_id": statement.id, "view_mode": "form",
        }

    # ---- sources --------------------------------------------------------------

    def _cmc_period_label(self):
        self.ensure_one()
        if len(month_range(self.date_from, self.date_to)) == 1:
            return format_date(self.env, self.date_from, date_format="MMMM yyyy")
        return "%s - %s" % (format_date(self.env, self.date_from), format_date(self.env, self.date_to))

    def _cmc_perimeter_domain(self):
        return [("state", "=", "done"), ("company_id", "=", self.company_id.id), ("date_from", "=", self.date_from), ("date_to", "=", self.date_to)]

    def _cmc_proposed_margin_run(self):
        if not (self.date_from and self.date_to):
            return False
        return self.env["cmc.margin.run"].search([*self._cmc_perimeter_domain(), ("version_id", "=", self.version_id.id)], order="id desc", limit=1)

    def _cmc_proposed_valuation(self):
        # a costing run reads actual costs only: no valuation belongs to a budget
        if not (self.date_from and self.date_to) or self.version_id:
            return False
        return self.env["cmc.inventory.valuation"].search([*self._cmc_perimeter_domain(), ("valuation_level", "=", "industrial")], order="id desc", limit=1)

    def _cmc_check_sources(self):
        margin, valuation = self.margin_run_id, self.valuation_id
        perimeter = (self.company_id, self.date_from, self.date_to, self._cmc_run_version().id)
        for source in (margin, valuation):
            if source and (source.company_id, source.date_from, source.date_to, source._cmc_run_version().id) != perimeter:
                raise UserError(self.env._("The runs must refer to the same period and the same version"))
        values = {"period": self._cmc_period_label(), "version": self.version_id.display_name or self.env._("Actual")}
        if margin.state != "done":
            raise UserError(self.env._("The computed direct costing run of %(period)s (%(version)s) is missing", **values))
        if valuation.state != "done" or valuation.valuation_level != "industrial":
            raise UserError(self.env._("The computed full costing run of %(period)s (%(version)s) is missing", **values))

    # ---- engine ---------------------------------------------------------------

    def _cmc_snapshot_inputs(self):
        # it reads two certified runs, never the cost lines: their own changes mark this one
        return []

    def _cmc_compute(self):
        self.ensure_one()
        if not self.margin_run_id:
            self.margin_run_id = self._cmc_proposed_margin_run()
        if not self.valuation_id:
            self.valuation_id = self._cmc_proposed_valuation()
        self._cmc_check_sources()
        margin, valuation, currency = self.margin_run_id, self.valuation_id, self.currency_id
        # why sudo (both sources): a certified figure must not depend on who presses Compute; company checked above
        inventories = valuation.sudo().line_ids
        # the two results come from two engines: the income statement of full costing, the margin run plus the change of its inventories
        full = next(row["total"] for row in self.env["cmc.income.statement"]._cmc_statement(valuation, "full") if row["key"] == "result")
        direct = currency.round(margin.sudo().result + sum(line.closing_variable - line.opening_variable for line in inventories))
        suspended = currency.round(sum(line.closing_industrial - line.closing_variable for line in inventories))
        released = currency.round(sum(line.opening_industrial - line.opening_variable for line in inventories))
        internal_margin = currency.round(valuation.internal_margin - valuation.previous_id.internal_margin)
        unexplained = currency.round(full - (direct + suspended - released - internal_margin))
        differences = self._cmc_product_differences(inventories)
        if currency.compare_amounts(abs(unexplained), self.company_id.cmc_margin_tolerance) > 0:
            self._cmc_refuse_difference(unexplained, differences)
        # why sudo: the lines are engine output, the user only reads them
        self.env["cmc.costing.reconciliation.line"].sudo().create([{
            "reconciliation_id": self.id, "company_id": self.company_id.id, "product_id": line.product_id.id,
            **{name: line[name] for name in COPIED},
            "released_fixed": currency.round(line.opening_industrial - line.opening_variable),
            "suspended_fixed": currency.round(line.closing_industrial - line.closing_variable),
            "difference": differences.get(line.product_id.id, 0.0),
        } for line in inventories])
        self.write({
            "direct_result": direct, "full_result": full, "suspended_fixed": suspended, "released_fixed": released,
            "unused_capacity": valuation.costing_run_id.sudo().unabsorbed_cost, "internal_margin": internal_margin, "unexplained_difference": unexplained,
        })
        self._cmc_record_usage(margin)
        self._cmc_record_usage(valuation)

    def _cmc_product_differences(self, inventories):
        """{product id: difference}: revenue and variable industrial cost of each product in full costing against direct costing."""
        # why sudo: see _cmc_compute
        groups = self.env["cmc.margin.fact"].sudo()._read_group(
            [("run_id", "=", self.margin_run_id.id), ("bucket", "in", ("revenue", *INVENTORIABLE))], ["bucket", "product_id"], ["amount:sum"])
        revenue, cost = defaultdict(float), defaultdict(float)
        for bucket, product, amount in groups:
            (revenue if bucket == "revenue" else cost)[product.id] += amount
        # variable costs booked on a center carry no product in direct costing, the pools of full costing give them one:
        # they explain the gap of those products, in proportion, before anything is called a difference
        gaps = {line.product_id.id: line.production_variable - cost[line.product_id.id] for line in inventories}
        positive = sum(gap for gap in gaps.values() if gap > 0)
        covered = max(min(cost[False] / positive, 1.0), 0.0) if positive else 0.0
        return {
            line.product_id.id: self.currency_id.round(
                line.result_id.revenue - revenue[line.product_id.id] - gaps[line.product_id.id] + covered * max(gaps[line.product_id.id], 0.0))
            for line in inventories
        }

    def _cmc_refuse_difference(self, unexplained, differences):
        currency = self.currency_id
        products = self.env["product.product"].sudo().browse(differences)  # why sudo: the names in a message
        rows = [(product.display_name, differences[product.id]) for product in products]
        rows.append((self.env._("Not on a product"), unexplained - sum(differences.values())))
        raise UserError("\n".join([
            self.env._("Unexplained difference of %s: check the products listed.", format_amount(self.env, unexplained, currency)),
            *("%s: %s" % (label, format_amount(self.env, amount, currency)) for label, amount in rows if not currency.is_zero(amount)),
        ]))


class CmcCostingReconciliationLine(models.Model):
    _name = "cmc.costing.reconciliation.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Reconciliation Line"
    _rec_name = "product_id"
    _order = "reconciliation_id desc, product_id"

    reconciliation_id = fields.Many2one("cmc.costing.reconciliation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, index=True, ondelete="restrict")
    opening_quantity = fields.Float(string="Opening Qty", digits="Product Unit")
    produced_quantity = fields.Float(string="Produced", digits="Product Unit")
    sold_quantity = fields.Float(string="Sold", digits="Product Unit")
    closing_quantity = fields.Float(string="Closing Qty", digits="Product Unit")
    opening_variable = fields.Monetary(string="Opening at Variable Cost")
    opening_industrial = fields.Monetary(string="Opening at Industrial Cost")
    closing_variable = fields.Monetary(string="Closing at Variable Cost")
    closing_industrial = fields.Monetary(string="Closing at Industrial Cost")
    released_fixed = fields.Monetary(string="Fixed Costs Released")
    suspended_fixed = fields.Monetary(string="Fixed Costs Suspended")
    difference = fields.Monetary(string="Unexplained Difference")
