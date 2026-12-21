from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round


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
    capacity_practical = fields.Float(digits="Product Unit")
    capacity_actual = fields.Float(digits="Product Unit")
    capacity_normal = fields.Float(digits="Product Unit")
    capacity_budget = fields.Float(digits="Product Unit")
    is_over_practical = fields.Boolean(compute="_compute_is_over_practical", store=True, help="Actual capacity above the practical one (QC-11).")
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
    _practical_le_theoretical = models.Constraint(
        "CHECK(capacity_theoretical = 0 OR capacity_practical <= capacity_theoretical)",
        "Practical capacity cannot exceed theoretical capacity.",
    )
    _levels_bounded = models.Constraint(
        "CHECK(capacity_normal >= 0 AND capacity_budget >= 0 AND downtime_rate BETWEEN 0 AND 100 "
        "AND (capacity_theoretical = 0 OR (capacity_normal <= capacity_theoretical "
        "AND capacity_budget <= capacity_theoretical)))",
        "Normal and budget capacity must be between zero and the theoretical capacity; downtime is 0-100%.",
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
            pools.update({rec.id: by_center[rec.center_id.id] for rec in recs})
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

    @api.model_create_multi
    def create(self, vals_list):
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
            [("state", "=", "done"), ("company_id", "in", todo.company_id.ids)]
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
