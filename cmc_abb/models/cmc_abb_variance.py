from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_range, month_start

from .cmc_abb_run import QTY
from .cmc_abc_resource import SPENDING_PROFILES

TOTAL_FIELDS = {
    "total_budget_cost": "budget_cost", "total_actual_cost": "actual_cost", "total_assigned_cost": "assigned_cost",
    "total_budgeted_unused_cost": "budgeted_unused_cost", "total_utilisation_variance": "utilisation_variance",
    "total_spending_variance": "spending_variance",
}


class CmcAbbVarianceRun(models.Model):
    _name = "cmc.abb.variance.run"
    _inherit = ["cmc.run.mixin"]
    _description = "ABC Variance Run"
    _order = "date_to desc, id desc"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    _cmc_input_fields = ("company_id", "abb_run_id", "date_from", "date_to")
    _cmc_result_fields = ("line_ids",)
    _cmc_output_fields = tuple(TOTAL_FIELDS)

    name = fields.Char(required=True, default=lambda self: self.env._("ABC variances"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    abb_run_id = fields.Many2one(
        "cmc.abb.run", string="ABB Run", required=True, check_company=True, domain="[('state', '=', 'done'), ('baseline_run_id', '=', False)]",
        help="Computed official activity-based budget the period is measured against (never a what-if scenario).",
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    total_budget_cost = fields.Monetary(readonly=True, copy=False)
    total_actual_cost = fields.Monetary(readonly=True, copy=False)
    total_assigned_cost = fields.Monetary(readonly=True, copy=False)
    total_budgeted_unused_cost = fields.Monetary(readonly=True, copy=False)
    total_utilisation_variance = fields.Monetary(readonly=True, copy=False, help="Negative: capacity planned for use left idle.")
    total_spending_variance = fields.Monetary(readonly=True, copy=False, help="Budget minus actual: positive is favourable.")
    line_ids = fields.One2many("cmc.abb.variance.line", "run_id")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(run.date_to < run.date_from for run in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))
        if any(run.date_from != month_start(run.date_from) or run.date_to != month_end(run.date_to) for run in self):
            raise ValidationError(self.env._("The period must run from the first to the last day of a month."))

    @api.constrains("abb_run_id")
    def _check_abb_run_official(self):
        if self.abb_run_id.filtered("baseline_run_id"):
            raise ValidationError(self.env._("Actuals are measured against the official budget, not against a what-if scenario."))

    # ---- engine ---------------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        abb = self.abb_run_id
        # raises unless the budget is computed; locks it against a reset while this run is computed
        self._cmc_record_usage(abb)
        source = abb.source_version_id
        if not source.date_from <= self.date_from <= self.date_to <= source.date_to:
            raise UserError(self.env._("The period must lie inside the span of %s.", abb.display_name))
        share = len(month_range(self.date_from, self.date_to)) / len(source._cmc_months())
        results = abb.sudo().resource_result_ids
        actual_demand = self._cmc_actual_demand(abb)
        actual_cost = self._cmc_actual_cost(results.resource_id)
        vals_list = [
            self._cmc_line_vals(row, share, actual_demand.get(row["resource_id"], 0.0), actual_cost.get(row["resource_id"], 0.0))
            for row in results.read([
                "resource_id", "center_id", "element_id", "spending_profile", "demand_qty", "supply_qty", "budgeted_cost", "rate",
            ], load=False)
        ]
        self.env["cmc.abb.variance.line"].sudo().create(vals_list)  # why sudo: results are read-only for users
        self.write({total: sum(vals[name] for vals in vals_list) for total, name in TOTAL_FIELDS.items()})

    def _cmc_actual_demand(self, abb):
        """{resource id: Σ actual facts of the activity driver x usage_per_unit} in the period.

        The facts of a driver shared by several activities are split among them by budget demand, never counted per activity."""
        sudo = abb.sudo()
        activities = {a["activity_id"]: a for a in sudo.activity_result_ids.read(["activity_id", "driver_id", "demand_qty"], load=False)}
        # why sudo: actual facts of the run company are engine input, whoever presses Compute
        facts = {
            driver.id: qty for driver, qty in self.env["cmc.measure.quantity"].sudo()._read_group(
                Domain([
                    ("version_id", "=", False), ("company_id", "child_of", self.company_id.id),
                    ("driver_id", "in", list({a["driver_id"] for a in activities.values()})),
                    ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to),
                ]),
                ["driver_id"], ["quantity:sum"],
            )
        }
        total, count = defaultdict(float), defaultdict(int)
        for act in activities.values():
            total[act["driver_id"]] += act["demand_qty"]
            count[act["driver_id"]] += 1
        demand = defaultdict(float)
        for line in sudo.usage_line_ids.read(["activity_id", "resource_id", "usage_per_unit"], load=False):
            act = activities[line["activity_id"]]
            driver = act["driver_id"]
            # no budget demand on the driver at all: equal shares
            share = act["demand_qty"] / total[driver] if total[driver] else 1.0 / count[driver]
            demand[line["resource_id"]] += facts.get(driver, 0.0) * share * line["usage_per_unit"]
        return demand

    def _cmc_actual_cost(self, resources):
        """{resource id: cost booked on its center x elements in the period}, activity-tagged lines included.

        Unlike the ABC pools, a tagged line is cost the resource actually incurred: the variance compares it to the budget."""
        window = self.env["cmc.abc.run"].new({"company_id": self.company_id.id, "date_from": self.date_from, "date_to": self.date_to})
        base, stamped = window._cmc_ledger_domains()
        # why sudo: a certified actual must not depend on who presses Compute; the company domain is the scope
        Line = self.env["account.analytic.line"].sudo()
        by_center = defaultdict(list)
        for res in resources.read(["center_id", "cost_element_ids"], load=False):
            by_center[res["center_id"]].append(res)
        cost = defaultdict(float)
        for plan, centers in resources.center_id.sudo().grouped("plan_id").items():
            col = plan._column_name()
            for center, element, amount in Line._cmc_cost_read_group(
                base & ~stamped & Domain(col, "in", centers.ids) & Line._cmc_first_center_domain(col), [col, "cmc_cost_element_id"]
            ):
                covering = [r for r in by_center[center.id] if not r["cost_element_ids"] or element.id in r["cost_element_ids"]]
                if len(covering) > 1:
                    raise UserError(
                        self.env._(
                            "Several resources of %(center)s cover the same cost: it would be counted twice.",
                            center=center.display_name,
                        )
                    )
                if covering:
                    cost[covering[0]["id"]] += amount
        return cost

    def _cmc_line_vals(self, row, share, actual_demand, actual_cost):
        rate, budgeted = row["rate"], row["budgeted_cost"]
        static = budgeted * share
        if row["spending_profile"] == "flexible":
            # two-tier (Kaplan Ch.14): a flexible resource is budgeted at the activity actually performed
            budget_demand, supply, budget = actual_demand, actual_demand, rate * actual_demand
        else:
            budget_demand, supply, budget = row["demand_qty"] * share, row["supply_qty"] * share, static
        assigned = actual_demand * rate
        vals = {
            "run_id": self.id, "resource_id": row["resource_id"], "center_id": row["center_id"], "element_id": row["element_id"],
            "spending_profile": row["spending_profile"], "static_budget_cost": static, "budget_cost": budget,
            "actual_cost": actual_cost, "budget_demand_qty": budget_demand, "actual_demand_qty": actual_demand, "supply_qty": supply,
            "rate": rate, "assigned_cost": assigned, "budgeted_unused_cost": budget - budget_demand * rate,
            "utilisation_variance": (actual_demand - budget_demand) * rate, "spending_variance": budget - actual_cost,
            "abc_variance": assigned - actual_cost,
        }
        # fails loud: assigned + budgeted unused - unexpected utilisation = budget
        gap = vals["assigned_cost"] + vals["budgeted_unused_cost"] - vals["utilisation_variance"] - budget
        if float_compare(gap, 0.0, precision_rounding=self.currency_id.rounding):
            raise UserError(self.env._("The variances of resource %s do not reconcile to its budget.", self.env["cmc.abc.resource"].browse(row["resource_id"]).display_name))
        return vals

    # ---- reports ----------------------------------------------------------------

    def _cmc_three_way(self, groupby=("center_id",)):
        """Actual / ABC (assigned) / ABB (static budget) per group, with the ABC variance."""
        self.ensure_one()
        groups = self.env["cmc.abb.variance.line"]._read_group(
            [("run_id", "=", self.id)], list(groupby), ["actual_cost:sum", "assigned_cost:sum", "static_budget_cost:sum"]
        )
        return [
            {**dict(zip(groupby, key, strict=True)), "actual_cost": actual, "abc_cost": abc, "abb_cost": abb, "abc_variance": abc - actual}
            for *key, actual, abc, abb in groups
        ]

    @api.model
    def _cmc_idle_trend(self, resources, date_from, date_to):
        """[{month, resource, unused_cost, unused_percent}] over the computed variance runs, by month."""
        groups = self.env["cmc.abb.variance.line"]._read_group(
            Domain([("resource_id", "in", resources.ids), ("run_id.state", "=", "done"), ("date_from", ">=", date_from), ("date_from", "<=", date_to)]),
            ["date_from:month", "resource_id"], ["budget_cost:sum", "budgeted_unused_cost:sum"],
        )
        return [
            {
                "month": month, "resource": resource, "unused_cost": unused,
                "unused_percent": unused / budget * 100.0 if budget else 0.0,
            }
            for month, resource, budget, unused in sorted(groups, key=lambda g: (g[0], g[1].id))
        ]


class CmcAbbVarianceLine(models.Model):
    _name = "cmc.abb.variance.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Variance by Resource"
    _order = "run_id, center_id, resource_id"

    run_id = fields.Many2one("cmc.abb.variance.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    date_from = fields.Date(related="run_id.date_from", store=True, index=True)
    resource_id = fields.Many2one("cmc.abc.resource", required=True, index=True)
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", index=True)
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element")
    spending_profile = fields.Selection(SPENDING_PROFILES)
    static_budget_cost = fields.Monetary(help="The ABB cost of the resource, pro-rated to the period.")
    budget_cost = fields.Monetary(help="Static budget; a flexible resource is budgeted at the actual activity.")
    actual_cost = fields.Monetary()
    budget_demand_qty = fields.Float(digits=QTY)
    actual_demand_qty = fields.Float(digits=QTY)
    supply_qty = fields.Float(digits=QTY)
    rate = fields.Float(digits=QTY)
    assigned_cost = fields.Monetary(help="Actual activity x standard rate.")
    budgeted_unused_cost = fields.Monetary()
    utilisation_variance = fields.Monetary(help="Negative: capacity planned for use left idle.")
    spending_variance = fields.Monetary(help="Budget minus actual: positive is favourable.")
    abc_variance = fields.Monetary(help="Assigned minus actual.")
