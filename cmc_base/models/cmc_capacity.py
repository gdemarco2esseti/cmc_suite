from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_round, formatLang

from .cmc_quality_check import month_label
from .cmc_utils import month_start


class CmcCapacityAnalysis(models.Model):
    _name = "cmc.capacity.analysis"
    _description = "Productive Capacity & Cost of Unused Capacity"
    _order = "date_to desc, center_id"
    _check_company_auto = True

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one(
        "account.analytic.account",
        string="Cost Center",
        required=True,
        index=True,
        check_company=True,
        domain="[('cmc_center_type', '!=', False)]",
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    driver_id = fields.Many2one(
        "cmc.cost.driver", string="Capacity Unit", check_company=True
    )

    # capacity inputs (in driver units, typically hours) — user-entered facts
    capacity_theoretical = fields.Float(digits="Product Unit")
    practical_method = fields.Selection(
        selection=[("percent", "Percent of theoretical"), ("peak", "Peak month"), ("manual", "Manual")], required=True, default="percent",
        help="How the practical capacity is proposed: a share of the theoretical one, the highest month of the last year, or typed.",
    )
    practical_percent = fields.Float(
        string="Practical %", compute="_compute_practical_percent", store=True, readonly=False,
        help="100 - downtime when the downtime is set, else the company percentage.",
    )
    capacity_practical = fields.Float(digits="Product Unit", compute="_compute_capacity_practical", store=True, readonly=False)
    practical_peak_month = fields.Date(compute="_compute_capacity_practical", store=True)
    practical_peak_warning = fields.Char(compute="_compute_practical_peak_warning")
    reference_level = fields.Selection(
        selection=[("practical", "Practical"), ("normal", "Normal"), ("budget", "Budget"), ("theoretical", "Theoretical")],
        required=True, default="practical", help="The capacity the coefficients downstream are divided by.",
    )
    capacity_actual = fields.Float(digits="Product Unit")
    capacity_normal = fields.Float(digits="Product Unit")
    capacity_budget = fields.Float(digits="Product Unit")
    is_over_practical = fields.Boolean(compute="_compute_is_over_practical", store=True, help="Actual capacity above the practical one (QC-11).")
    capacity_unused_practical = fields.Float(compute="_compute_is_over_practical", store=True, digits="Product Unit")
    capacity_warning = fields.Char(compute="_compute_capacity_warning")
    closing_run_id = fields.Many2one(
        "cmc.closing.run",
        string="Closing Run",
        check_company=True,
        help="Reallocation whose cost received by the center joins its fixed cost pool.",
    )
    fv_split_warning = fields.Char(
        compute="_compute_fv_split_warning", help="Set when the closing was computed before the fixed/variable split existed."
    )
    downtime_rate = fields.Float(string="Downtime %", help="Share of the theoretical capacity lost to breaks and downtime.")

    # derived figures — stored because the row IS period-scoped
    fixed_cost = fields.Monetary(compute="_compute_capacity", store=True)
    fixed_cost_coefficient = fields.Monetary(
        string="Fixed Cost per Practical Unit", compute="_compute_capacity", store=True
    )
    imputed_fixed_cost = fields.Monetary(compute="_compute_capacity", store=True)
    unused_capacity_cost = fields.Monetary(compute="_compute_capacity", store=True)
    unused_theoretical_cost = fields.Monetary(
        compute="_compute_capacity", store=True, help="Fixed cost of the theoretical capacity left idle by construction."
    )
    over_absorbed_cost = fields.Monetary(
        compute="_compute_capacity", store=True, help="Fixed cost absorbed above the fixed cost pool (actual above practical)."
    )
    utilization_rate = fields.Float(
        string="Utilization %", compute="_compute_capacity", store=True
    )

    total_cost = fields.Monetary(
        string="Total Cost", compute="_compute_levels", store=True, help="Fixed + variable cost of the period."
    )
    coefficient_theoretical = fields.Float(compute="_compute_levels", store=True)
    coefficient_practical = fields.Float(compute="_compute_levels", store=True)
    coefficient_normal = fields.Float(compute="_compute_levels", store=True)
    coefficient_budget = fields.Float(compute="_compute_levels", store=True)
    coefficient_actual = fields.Float(compute="_compute_levels", store=True)

    _center_period_uniq = models.Constraint(
        "UNIQUE(center_id, date_from, date_to, company_id)",
        "One capacity analysis per cost center and period.",
    )
    _levels_bounded = models.Constraint(
        "CHECK(capacity_normal >= 0 AND capacity_budget >= 0 AND downtime_rate BETWEEN 0 AND 100)",
        "Normal and budget capacity cannot be negative; downtime is 0-100%.",
    )
    _dates_ordered = models.Constraint(
        "CHECK(date_from <= date_to)",
        "The period end date cannot precede its start date.",
    )
    _capacity_non_negative = models.Constraint(
        "CHECK(capacity_theoretical >= 0 AND capacity_practical >= 0 "
        "AND capacity_actual >= 0)",
        "Capacity values cannot be negative.",
    )

    @api.depends("capacity_actual", "capacity_practical")
    def _compute_is_over_practical(self):
        for rec in self:
            rec.is_over_practical = rec.capacity_actual > rec.capacity_practical
            rec.capacity_unused_practical = max(rec.capacity_practical - rec.capacity_actual, 0.0)

    # why no company_id.* in depends: a Settings change must not rewrite closed analyses nor erase a typed percentage;
    # the company percentage is read when the analysis is created or its downtime is cleared
    @api.depends("downtime_rate")
    def _compute_practical_percent(self):
        for rec in self:
            rec.practical_percent = 100.0 - rec.downtime_rate if rec.downtime_rate else rec.company_id.cmc_practical_capacity_percent

    def _cmc_peaks(self):
        """{record id: (peak month, quantity)}: the highest monthly Actual of the driver in the centre over the months before
        `date_from`; one read for all the records."""
        peaks = {}
        todo = self.filtered(lambda rec: rec.driver_id and rec.center_id and rec.date_from)
        windows = {rec.id: (month_start(rec.date_from) - relativedelta(months=rec.company_id.cmc_peak_months), month_start(rec.date_from)) for rec in todo}
        if not windows:
            return peaks
        rows = self.env["cmc.measure.quantity"]._read_group(
            Domain("company_id", "in", todo.company_id.ids) & Domain("version_id", "=", False) & Domain("driver_id", "in", todo.driver_id.ids)
            & Domain("center_id", "in", todo.center_id.ids)
            & Domain("date", ">=", min(start for start, _end in windows.values())) & Domain("date", "<", max(end for _start, end in windows.values())),
            ["company_id", "driver_id", "center_id", "date:month"], ["quantity:sum"],
        )
        for rec in todo:
            start, end = windows[rec.id]
            months = [
                (quantity, fields.Date.to_date(month)) for company, driver, center, month, quantity in rows
                if (company, driver, center) == (rec.company_id, rec.driver_id, rec.center_id) and start <= fields.Date.to_date(month) < end
            ]
            if months:
                quantity, month = max(months)
                peaks[rec.id] = (month, quantity)
        return peaks

    @api.depends("practical_method", "practical_percent", "capacity_theoretical", "driver_id", "center_id", "date_from")
    def _compute_capacity_practical(self):
        peaks = self.filtered(lambda rec: rec.practical_method == "peak")._cmc_peaks()
        for rec in self:
            rec.practical_peak_month = False
            if rec.practical_method == "percent":
                rec.capacity_practical = rec.capacity_theoretical * rec.practical_percent / 100.0
            elif rec.practical_method == "peak":
                rec.practical_peak_month, rec.capacity_practical = peaks.get(rec.id, (False, 0.0))
            else:
                rec.capacity_practical = rec.capacity_practical

    @api.depends("practical_peak_month", "practical_method")
    def _compute_practical_peak_warning(self):
        for rec in self:
            rec.practical_peak_warning = bool(rec.practical_peak_month) and self.env._(
                "Peak month %(month)s: confirm it had no overtime nor abnormal delays.", month=month_label(self.env, rec.practical_peak_month),
            )

    @api.depends("is_over_practical", "capacity_actual", "capacity_practical", "center_id.name")
    def _compute_capacity_warning(self):
        for rec in self:
            rec.capacity_warning = rec.is_over_practical and self.env._(
                "%(center)s: the actual capacity (%(actual)s) exceeds the practical one (%(practical)s): review the practical capacity estimate.",
                center=rec.center_id.name, actual=formatLang(self.env, rec.capacity_actual, digits=0),
                practical=formatLang(self.env, rec.capacity_practical, digits=0),
            )

    @api.constrains("capacity_theoretical", "capacity_practical", "capacity_normal", "capacity_budget")
    def _check_levels_within_theoretical(self):
        for rec in self.filtered(lambda rec: rec.capacity_theoretical > 0):
            theoretical = formatLang(self.env, rec.capacity_theoretical, digits=0)
            if rec.capacity_practical > rec.capacity_theoretical:
                raise ValidationError(self.env._(
                    "The practical capacity (%(value)s) cannot exceed the theoretical one (%(theoretical)s).",
                    value=formatLang(self.env, rec.capacity_practical, digits=0), theoretical=theoretical,
                ))
            if rec.capacity_normal > rec.capacity_theoretical:
                raise ValidationError(self.env._(
                    "The normal capacity (%(value)s) cannot exceed the theoretical one (%(theoretical)s).",
                    value=formatLang(self.env, rec.capacity_normal, digits=0), theoretical=theoretical,
                ))
            if rec.capacity_budget > rec.capacity_theoretical:
                raise ValidationError(self.env._(
                    "The budget capacity (%(value)s) cannot exceed the theoretical one (%(theoretical)s).",
                    value=formatLang(self.env, rec.capacity_budget, digits=0), theoretical=theoretical,
                ))

    @api.depends("center_id", "date_from", "date_to")
    def _compute_name(self):
        for rec in self:
            rec.name = "%s — %s..%s" % (
                rec.center_id.display_name or "?",
                rec.date_from or "",
                rec.date_to or "",
            )

    def _cmc_pools(self):
        """{record_id: (CF, CV)} from the shared pool helper, one call per period and closing."""
        pools = {}
        groups = defaultdict(lambda: self.browse())
        for rec in self:
            groups[(rec.date_from, rec.date_to, rec.company_id, rec.closing_run_id)] |= rec
        for (date_from, date_to, company, closing), recs in groups.items():
            by_center = recs.center_id._cmc_fixed_variable_pools(date_from, date_to, company, closing_run=closing)
            # a new analysis on screen has no center yet
            pools.update({rec.id: by_center[rec.center_id.id] if rec.center_id else (0.0, 0.0) for rec in recs})
        return pools

    @api.constrains("closing_run_id", "company_id", "date_from", "date_to")
    def _check_closing_run(self):
        for rec in self.filtered("closing_run_id"):
            closing = rec.closing_run_id
            if closing.company_id != rec.company_id:
                raise UserError(self.env._("The closing run %(run)s belongs to another company.", run=closing.display_name))
            if closing.state != "done":
                raise UserError(self.env._("The closing run %(run)s is not computed.", run=closing.display_name))
            # why equal, not covering: the cost received of a longer closing in a shorter pool breaks conservation
            if closing.date_from != rec.date_from or closing.date_to != rec.date_to:
                raise UserError(
                    self.env._(
                        "The closing run %(run)s (%(closing_start)s - %(closing_end)s) has not the period %(start)s - %(end)s "
                        "of the capacity analysis of %(center)s.",
                        run=closing.display_name, closing_start=closing.date_from, closing_end=closing.date_to,
                        start=rec.date_from, end=rec.date_to, center=rec.center_id.display_name,
                    )
                )

    @api.model
    def _cmc_actual_quantities(self, vals_list):
        """[actual capacity or None] per vals: the measures of the driver and centre over the span, one read per company and span."""
        spans = defaultdict(list)
        for index, vals in enumerate(vals_list):
            if "capacity_actual" not in vals and vals.get("driver_id") and vals.get("center_id") and vals.get("date_from") and vals.get("date_to"):
                spans[(vals.get("company_id") or self.env.company.id, fields.Date.to_date(vals["date_from"]), fields.Date.to_date(vals["date_to"]))].append(index)
        actual = [None] * len(vals_list)
        for (company, date_from, date_to), indexes in spans.items():
            drivers = self.env["cmc.cost.driver"].browse(vals_list[index]["driver_id"] for index in indexes)
            quantities = self.env["cmc.measure.quantity"]._cmc_span_quantities(self.env["res.company"].browse(company), date_from, date_to, drivers)
            for index in indexes:
                actual[index] = quantities.get((vals_list[index]["driver_id"], vals_list[index]["center_id"]), 0.0)
        return actual

    @api.model_create_multi
    def create(self, vals_list):
        actual = self._cmc_actual_quantities(vals_list)
        vals_list = [{**vals, "capacity_actual": value} if value is not None else vals for vals, value in zip(vals_list, actual)]
        records = super().create(vals_list)
        # propose the closing only when the caller said nothing about it
        proposed = self.browse([rec.id for rec, vals in zip(records, vals_list) if "closing_run_id" not in vals])
        proposed._cmc_link_closing_runs()
        return records

    def _cmc_link_closing_runs(self):
        """Link each unlinked analysis to the single done closing run of its company with its same period.
        Returns (linked, ambiguous) counts."""
        todo = self.filtered(lambda rec: not rec.closing_run_id)
        closings = self.env["cmc.closing.run"].search(
            [("state", "=", "done"), ("version_id", "=", False), ("company_id", "in", todo.company_id.ids)]
        )
        linked = ambiguous = 0
        for rec in todo:
            found = closings.filtered(
                lambda run: run.company_id == rec.company_id
                and run.date_from == rec.date_from
                and run.date_to == rec.date_to
            )
            if len(found) == 1:
                rec.closing_run_id = found
                linked += 1
            elif found:
                ambiguous += 1
        return linked, ambiguous

    def _cmc_unlink_period_mismatch(self):
        """Migration: detach the analyses whose closing has another period. Never touches a closing. Returns their count."""
        mismatch = self.filtered(
            lambda rec: rec.closing_run_id and (rec.closing_run_id.date_from != rec.date_from or rec.closing_run_id.date_to != rec.date_to)
        )
        mismatch.write({"closing_run_id": False})
        return len(mismatch)

    @api.depends("closing_run_id.fv_split_computed")
    def _compute_fv_split_warning(self):
        for rec in self:
            closing = rec.closing_run_id
            rec.fv_split_warning = (
                self.env._(
                    "The closing %(run)s was computed before the fixed/variable split: its cost received reads as all fixed. "
                    "Unlink it, reset it and compute it again.",
                    run=closing.display_name,
                )
                if closing and not closing.fv_split_computed
                else False
            )

    @api.depends(
        "center_id",
        "date_from",
        "date_to",
        "closing_run_id.line_ids.center_id",
        "closing_run_id.line_ids.cost_received",
        "closing_run_id.line_ids.cost_received_variable",
        "closing_run_id.fv_split_computed",
        "capacity_theoretical",
        "capacity_practical",
        "capacity_actual",
    )
    def _compute_capacity(self):
        pools = self._cmc_pools()
        for rec in self:
            rounding = rec.company_id.currency_id.rounding
            fc = pools[rec.id][0]
            prac = rec.capacity_practical
            theo = rec.capacity_theoretical
            rec.fixed_cost = fc
            if prac > 0:
                coeff = fc / prac
                imputed = float_round(coeff * rec.capacity_actual, precision_rounding=rounding)
            else:
                coeff = 0.0
                imputed = 0.0
            rec.fixed_cost_coefficient = coeff
            rec.imputed_fixed_cost = imputed
            # above the practical capacity nothing is idle: the excess is an over-absorption (FS-0207 AC-11)
            rec.unused_capacity_cost = max(float_round(fc - imputed, precision_rounding=rounding), 0.0)
            rec.over_absorbed_cost = max(float_round(imputed - fc, precision_rounding=rounding), 0.0)
            rec.unused_theoretical_cost = (
                float_round(fc / theo * (theo - prac), precision_rounding=rounding) if theo > prac else 0.0
            )
            rec.utilization_rate = rec.capacity_actual / prac * 100 if prac else 0.0

    @api.depends(
        "center_id",
        "date_from",
        "date_to",
        "closing_run_id.line_ids.center_id",
        "closing_run_id.line_ids.cost_received",
        "closing_run_id.line_ids.cost_received_variable",
        "closing_run_id.fv_split_computed",
        "capacity_theoretical",
        "capacity_practical",
        "capacity_normal",
        "capacity_budget",
        "capacity_actual",
    )
    def _compute_levels(self):
        pools = self._cmc_pools()
        for rec in self:
            cf, cv = pools[rec.id]
            rec.total_cost = cf + cv
            # FS-0207 §11: the fixed pool divides by the level, the variable share always by the actual volume
            unit_variable = cv / rec.capacity_actual if rec.capacity_actual else 0.0
            for level in ("theoretical", "practical", "normal", "budget", "actual"):
                capacity = rec[f"capacity_{level}"]
                rec[f"coefficient_{level}"] = cf / capacity + unit_variable if capacity else 0.0

    def action_estimate_practical(self):
        for rec in self:
            rec.capacity_practical = rec.capacity_theoretical * (1 - rec.downtime_rate / 100)
        return True

    def action_cmc_collect_actual(self):
        """Read the actual capacity again from the measures of the driver and centre; says which analyses are over their practical one."""
        spans = defaultdict(lambda: self.browse())
        for rec in self.filtered("driver_id"):
            spans[(rec.company_id, rec.date_from, rec.date_to)] |= rec
        by_quantity = defaultdict(lambda: self.browse())
        for (company, date_from, date_to), recs in spans.items():
            quantities = self.env["cmc.measure.quantity"]._cmc_span_quantities(company, date_from, date_to, recs.driver_id)
            for rec in recs:
                by_quantity[quantities.get((rec.driver_id.id, rec.center_id.id), 0.0)] |= rec
        for quantity, recs in by_quantity.items():
            recs.capacity_actual = quantity
        warnings = [rec.capacity_warning for rec in self if rec.capacity_warning]
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {
                "message": "\n".join(warnings) or self.env._("The actual capacity was read from the measures."),
                "type": "warning" if warnings else "success", "sticky": bool(warnings),
            },
        }

    @api.onchange("capacity_actual", "capacity_practical")
    def _warn_overcapacity(self):
        if self.capacity_practical and self.capacity_actual > self.capacity_practical:
            return {
                "warning": {
                    "title": self.env._("Capacity exceeded"),
                    "message": self.env._(
                        "Actual capacity exceeds practical capacity for %(center)s. "
                        "Per the method, review the practical-capacity assumption.",
                        center=self.center_id.display_name,
                    ),
                }
            }

    def action_recompute(self):
        """Refresh derived figures from the underlying analytic lines."""
        self.invalidate_recordset(
            ["fixed_cost", "fixed_cost_coefficient", "imputed_fixed_cost",
             "unused_capacity_cost", "unused_theoretical_cost", "over_absorbed_cost",
             "utilization_rate", "total_cost",
             "coefficient_theoretical", "coefficient_practical", "coefficient_normal",
             "coefficient_budget", "coefficient_actual"]
        )
        self._compute_capacity()
        self._compute_levels()
        return True
