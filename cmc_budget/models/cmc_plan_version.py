from collections import defaultdict
from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from odoo.addons.cmc_base.models import cmc_utils
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

BVA_AMOUNTS = ("actual_amount:sum", "prior_actual_amount:sum")


def _pct(variance, plan):
    return variance / abs(plan) * 100.0 if plan else 0.0


class CmcPlanVersion(models.Model):
    _inherit = "cmc.plan.version"
    # added to the union of _cmc_extended: the whole tuple is never redefined
    # why: the alert threshold only flags BvA rows, it changes no planned figure (CB-6)
    _cmc_editable_when_done = ("alert_threshold",)

    budget_line_ids = fields.One2many("cmc.budget.line", "version_id", copy=True)
    target_total_cost = fields.Monetary(help="Company total of the cost budget. 0 = no check on approval.")
    target_profit = fields.Monetary()
    alert_threshold = fields.Float(default=10.0, help="Variance percent beyond which a budget vs actual figure is flagged.")
    seasonality_id = fields.Many2one("cmc.budget.seasonality", string="Default Seasonality", check_company=True)
    planned_profit = fields.Monetary(compute="_compute_profit_gap", help="Planned revenue minus planned cost, in the version currency.")
    profit_gap = fields.Monetary(compute="_compute_profit_gap", help="Target profit minus planned profit: positive = the plan falls short.")

    @api.depends("budget_line_ids.amount", "target_profit", "currency_rate")
    def _compute_profit_gap(self):
        for version in self:
            if not version.id or version.version_type not in ("budget", "forecast"):
                version.planned_profit = version.profit_gap = 0.0
                continue
            gap = version._cmc_profit_gap()
            # why: _cmc_profit_gap is in company currency, the fields display in the version currency
            version.planned_profit = version.currency_id.round(gap["profit"] / version.currency_rate)
            version.profit_gap = version.currency_id.round(gap["gap"] / version.currency_rate)

    # ---- engine ---------------------------------------------------------

    def _cmc_compute(self):
        super()._cmc_compute()
        for version in self.filtered("target_total_cost"):
            ((cost,),) = self.env["cmc.budget.line"]._read_group(
                Domain("version_id", "=", version.id) & Domain("kind", "=", "cost"), [], ["amount:sum"]
            )
            if version.currency_id.compare_amounts(-(cost or 0.0), version.target_total_cost):
                raise UserError(
                    self.env._(
                        "The cost lines of %(version)s total %(total)s, not the company total %(target)s.",
                        version=version.display_name, total=-(cost or 0.0), target=version.target_total_cost,
                    )
                )

    # ---- budget building ------------------------------------------------

    def _cmc_budget_add(self, vals, total, seasonality=None, weights=None):
        """One line per month of the span; the phased figures re-sum to `total`.
        `weights` = {month: weight} shapes variable cost and revenue when no seasonality is given (e.g. source volumes)."""
        self.ensure_one()
        months = self._cmc_months()
        parts = cmc_utils.spread(total, self._cmc_phasing_weights(vals, months, seasonality, weights), self.currency_id.rounding)
        return self.env["cmc.budget.line"].create([{**vals, "version_id": self.id, "date": month, "figure": parts[month]} for month in months])

    def _cmc_phasing_weights(self, vals, months, seasonality, volumes=None):
        # why: a fixed cost is annual / 12 (BUD-02); seasonality or planned volume shape variable cost and revenue only
        if vals.get("kind", "cost") == "cost" and vals.get("behavior", "fixed") == "fixed":
            return dict.fromkeys(months, 1.0)
        weights = {}
        if seasonality:
            profile = seasonality._cmc_weights()
            weights = {month: profile.get(month.month, 0.0) for month in months}
        elif volumes:
            weights = {month: volumes.get(month, 0.0) for month in months}
        elif vals.get("driver_id"):
            domain = Domain("version_id", "=", self.id) & Domain("driver_id", "=", vals["driver_id"])
            if vals.get("center_id"):
                domain &= Domain("center_id", "=", vals["center_id"])
            planned = dict(self.env["cmc.measure.quantity"]._read_group(domain, ["date:month"], ["quantity:sum"]))
            weights = {month: planned.get(month, 0.0) for month in months}
        if seasonality and not any(weights.values()):
            raise UserError(self.env._("The seasonality profile has no weight in the months of %s.", self.display_name))
        return weights if any(weights.values()) else dict.fromkeys(months, 1.0)

    def _cmc_line_domain(self, date_from=None, date_to=None):
        domain = Domain("version_id", "=", self.id) & Domain("kind", "=", "cost")
        if date_from:
            domain &= Domain("date", ">=", date_from)
        if date_to:
            domain &= Domain("date", "<=", date_to)
        return domain

    def _cmc_center_budget(self, date_from=None, date_to=None):
        self.ensure_one()
        budget = defaultdict(lambda: {"fixed": 0.0, "variable": 0.0, "total": 0.0})
        for center, behavior, amount in self.env["cmc.budget.line"]._read_group(
            self._cmc_line_domain(date_from, date_to), ["center_id", "behavior"], ["amount_company:sum"]
        ):
            budget[center.id][behavior] += -amount
            budget[center.id]["total"] += -amount
        return dict(budget)

    def _cmc_variable_rate(self, center, driver, date_from=None, date_to=None):
        self.ensure_one()
        domain = self._cmc_line_domain(date_from, date_to) & Domain([
            ("center_id", "=", center.id), ("driver_id", "=", driver.id), ("behavior", "=", "variable"),
        ])
        ((cost,),) = self.env["cmc.budget.line"]._read_group(domain, [], ["amount_company:sum"])
        planned = Domain("version_id", "=", self.id) & Domain([("center_id", "=", center.id), ("driver_id", "=", driver.id)])
        if date_from:
            planned &= Domain("date", ">=", date_from)
        if date_to:
            planned &= Domain("date", "<=", date_to)
        ((quantity,),) = self.env["cmc.measure.quantity"]._read_group(planned, [], ["quantity:sum"])
        return -(cost or 0.0) / quantity if quantity else 0.0

    def _cmc_profit_gap(self):
        self.ensure_one()
        totals = dict(self.env["cmc.budget.line"]._read_group(Domain("version_id", "=", self.id), ["kind"], ["amount_company:sum"]))
        revenue, cost = totals.get("revenue", 0.0), -totals.get("cost", 0.0)
        target = self._cmc_to_company_currency(self.target_profit)
        return {"revenue": revenue, "cost": cost, "profit": revenue - cost, "target": target, "gap": target - (revenue - cost)}

    def action_cmc_center_budget(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Center Budget: %s", self.display_name), "res_model": "cmc.budget.line",
            "view_mode": "pivot,list", "views": [(self.env.ref("cmc_budget.view_cmc_budget_line_pivot_center").id, "pivot"), (False, "list")],
            "domain": [("version_id", "=", self.id), ("kind", "=", "cost")],
        }

    def action_cmc_rolling_forecast(self):
        self.ensure_one()
        if self.state != "done" or self.version_type != "budget":
            raise UserError(self.env._("A rolling forecast starts from an approved budget version."))
        return {
            "type": "ir.actions.act_window", "name": self.env._("Rolling Forecast"), "res_model": "cmc.rolling.forecast.wizard",
            "view_mode": "form", "target": "new", "context": {"default_version_id": self.id},
        }

    def action_split_annual(self):
        self.ensure_one()
        if self.version_type not in ("budget", "forecast"):
            raise UserError(self.env._("Only a budget or forecast version can be split into annual versions."))
        years = range(self.date_from.year, self.date_to.year + 1)
        if len(years) < 2:
            raise UserError(self.env._("%s spans one year only: there is nothing to split.", self.display_name))
        # a rolling forecast is a copy of the whole span (also child of this version): only a one-year child is a split
        if any(child.date_from.year == child.date_to.year for child in self.search_fetch([("parent_id", "=", self.id)], ["date_from", "date_to"])):
            raise UserError(self.env._("%s is already split into annual versions.", self.display_name))
        lines = self.budget_line_ids
        cost = defaultdict(float)
        for line in lines.filtered(lambda line: line.kind == "cost"):
            cost[line.date.year] += line.amount
        total = sum(cost.values())
        versions = self.create([
            {
                "name": self.env._("%(name)s %(year)s", name=self.name, year=year), "version_type": self.version_type, "parent_id": self.id,
                "company_id": self.company_id.id, "currency_id": self.currency_id.id, "currency_rate": self.currency_rate,
                "date_from": max(self.date_from, date(year, 1, 1)), "date_to": min(self.date_to, date(year, 12, 31)),
                "alert_threshold": self.alert_threshold, "seasonality_id": self.seasonality_id.id,
                # the cost objective follows the share of the year, so the approval of each child keeps its check
                "target_total_cost": self.currency_id.round(self.target_total_cost * cost[year] / total) if self.target_total_cost and total else 0.0,
            }
            for year in years
        ])
        by_year = dict(zip(years, versions))
        self.env["cmc.budget.line"].create([
            {**vals, "version_id": by_year[line.date.year].id} for line, vals in zip(lines, lines.copy_data())
        ])
        facts = self.env["cmc.measure.quantity"].search([("version_id", "=", self.id)])
        self.env["cmc.measure.quantity"].create([
            {**vals, "version_id": by_year[fact.date.year].id} for fact, vals in zip(facts, facts.copy_data()) if fact.date.year in by_year
        ])
        return versions

    # ---- forecast -------------------------------------------------------

    def _cmc_rolling_forecast(self, cutoff):
        """Draft forecast = actuals up to the month of `cutoff` + the budget lines of the later months."""
        self.ensure_one()
        cut = month_start(cutoff)
        forecast = self.copy({
            "version_type": "forecast", "budget_line_ids": [],
            "name": self.env._("%(name)s - forecast %(date)s", name=self.name, date=cutoff),
        })
        remainder = self.budget_line_ids.filtered(lambda line: line.date > cut)
        assumptions = []
        actual_vals = self._cmc_actual_line_vals(month_start(self.date_from), min(month_end(cutoff), self.date_to), assumptions)
        # why: actuals are company currency, the lines are typed in the version currency (amount_company = actual)
        for vals in actual_vals:
            vals["figure"] = self.currency_id.round(vals["figure"] / self.currency_rate)
        self.env["cmc.budget.line"].create([
            {**vals, "version_id": forecast.id} for vals in actual_vals + remainder.copy_data()
        ])
        declared = set(forecast.assumption_ids.mapped("name"))  # copied from a forecast that already declared them
        self.env["cmc.plan.version.assumption"].create([{"version_id": forecast.id, "name": text} for text in assumptions if text not in declared])
        return forecast

    def _cmc_actual_line_vals(self, date_from, date_to, assumptions=None):
        if date_to < date_from:
            return []
        company = self.company_id
        # why sudo: a certified actual must not depend on the analytic line rules of the caller; scope = the company domain
        Line = self.env["account.analytic.line"].sudo()
        base = Domain(Line._cmc_cost_base_domain()) & Domain([("company_id", "=", company.id), ("date", ">=", date_from), ("date", "<=", date_to)])
        costs = []
        for column in Line._get_plan_fnames():
            costs += Line._cmc_cost_read_group(
                base & Domain(f"{column}.cmc_center_type", "!=", False) & Line._cmc_first_center_domain(column), [column, "cmc_cost_element_id", "cmc_behavior", "date:month"]
            )
        result = self.env["cmc.cost.function"]._cmc_split_semi_variable(
            [(center, element, month, cost) for center, element, behavior, month, cost in costs if behavior == "semi_variable"], company
        )
        split = result["split"]
        if assumptions is not None:
            assumptions += result["assumptions"]
        vals = []
        for center, element, behavior, month, cost in costs:
            if behavior == "semi_variable":
                parts = split[(center.id, element.id, month)]
                lines = ((parts["fixed"], "fixed"), (parts["variable"], "variable"))
            else:
                parts = {"driver_id": False}
                lines = ((cost, "variable" if behavior == "variable" else "fixed"),)
            for part, part_behavior in lines:
                if part:
                    vals.append({
                        "kind": "cost", "center_id": center.id, "element_id": element.id, "behavior": part_behavior,
                        "driver_id": parts["driver_id"], "date": month, "figure": part,
                    })
        revenue = self.env["account.move.line"]._cmc_revenue_read_group(company, date_from, date_to, groupby=("date:month",))
        vals += [{"kind": "revenue", "behavior": "variable", "date": month, "figure": amount} for month, amount in revenue if amount]
        return vals

    # ---- budget vs actual -----------------------------------------------

    def _cmc_bva_summary(self, date_to, groupby=("center_id",)):
        """Month and YTD plan / actual / variance per group (natural sign) of an approved version: two grouped reads."""
        self.ensure_one()
        if self.state != "done" or self.version_type not in ("budget", "forecast"):
            return []
        month = month_start(date_to)
        ytd_from = max(date(date_to.year, 1, 1), month_start(self.date_from))
        period = Domain("date", ">=", ytd_from) & Domain("date", "<=", month)
        groups = defaultdict(lambda: dict.fromkeys(("plan_month", "actual_month", "plan_ytd", "actual_ytd", "prior_ytd"), 0.0))
        for *key, row_month, plan in self.env["cmc.budget.line"]._read_group(
            Domain("version_id", "=", self.id) & period, [*groupby, "date:month"], ["amount_company:sum"]
        ):
            totals = groups[tuple(value or False for value in key)]
            totals["plan_ytd"] += plan
            totals["plan_month"] += plan if row_month == month else 0.0
        # why: actuals carry no business line, so they are read without it and land in the False group of that axis
        actual_by = list(dict.fromkeys([*(name for name in groupby if name != "business_line_id"), "kind"]))
        for *key, row_month, actual, prior in self.env["cmc.budget.bva"]._read_group(
            Domain("version_id", "=", self.id) & period, [*actual_by, "date:month"], BVA_AMOUNTS
        ):
            values = dict(zip(actual_by, key))
            sign = -1.0 if values["kind"] == "cost" else 1.0
            totals = groups[tuple(values.get(name) or False for name in groupby)]
            totals["actual_ytd"] += sign * actual
            totals["prior_ytd"] += sign * prior
            totals["actual_month"] += sign * actual if row_month == month else 0.0
        rows = []
        for key, totals in groups.items():
            row = {name: value or False for name, value in zip(groupby, key)}
            for period_name in ("month", "ytd"):
                variance = totals[f"actual_{period_name}"] - totals[f"plan_{period_name}"]
                row |= {
                    f"plan_{period_name}": totals[f"plan_{period_name}"], f"actual_{period_name}": totals[f"actual_{period_name}"],
                    f"variance_{period_name}": variance, f"variance_{period_name}_pct": _pct(variance, totals[f"plan_{period_name}"]),
                    f"alert_{period_name}": abs(_pct(variance, totals[f"plan_{period_name}"])) > self.alert_threshold,
                }
            rows.append(row | {"prior_ytd": totals["prior_ytd"]})
        return rows
