from bisect import bisect_right
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.cmc_base.models import cmc_utils
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

# locked once approved; kept apart from _cmc_input_fields, which other modules redefine whole
EVM_INPUTS = ("project_id", "cmc_rate_driver_id", "management_reserve_percent", "evm_cost_basis")


class CmcPlanVersion(models.Model):
    _inherit = "cmc.plan.version"

    _cmc_output_fields = ("cmc_superseded",)

    version_type = fields.Selection(selection_add=[("baseline", "Baseline")], ondelete={"baseline": "set default"})
    project_id = fields.Many2one("project.project", string="Job", check_company=True, index=True)
    cmc_rate_driver_id = fields.Many2one("cmc.cost.driver", string="Rate Card Unit", help="The unit of the hourly rates of the rate card.")
    management_reserve_percent = fields.Float(help="Percent of the cost baseline, kept outside it (PCM).")
    evm_cost_basis = fields.Selection(
        [("full", "Full cost"), ("direct", "Prime cost")], default="full", required=True,
        help="The actual cost of the status reports: the full job cost (with overhead) or the prime cost, as the estimate was priced.",
    )
    cmc_superseded = fields.Boolean(
        string="Superseded", copy=False, readonly=True, help="A newer approved re-baseline replaced it: status reports no longer offer it.",
    )
    estimate_line_ids = fields.One2many("cmc.evm.estimate.line", "version_id", copy=True)
    baseline_line_ids = fields.One2many("cmc.evm.baseline.line", "version_id")
    risk_ids = fields.One2many("cmc.evm.risk", "version_id", copy=True)
    change_request_ids = fields.One2many("cmc.evm.change.request", "baseline_id")
    estimate_expected = fields.Monetary(compute="_compute_estimate_totals", store=True)
    estimate_sigma = fields.Monetary(compute="_compute_estimate_totals", store=True)
    estimate_low = fields.Monetary(compute="_compute_estimate_totals", store=True)
    estimate_high = fields.Monetary(compute="_compute_estimate_totals", store=True)
    bac = fields.Monetary(string="BAC", compute="_compute_bac", store=True, help="Budget at completion of the work packages.")
    contingency_reserve = fields.Monetary(compute="_compute_contingency_reserve", store=True)
    cost_baseline = fields.Monetary(compute="_compute_reserves", store=True)
    management_reserve = fields.Monetary(compute="_compute_reserves", store=True)
    project_budget = fields.Monetary(compute="_compute_reserves", store=True)

    @api.depends(
        "estimate_line_ids.cost_optimistic", "estimate_line_ids.cost_most_likely", "estimate_line_ids.cost_pessimistic",
    )
    def _compute_estimate_totals(self):
        for version in self:
            lines = version.estimate_line_ids
            triples = zip(lines.mapped("cost_optimistic"), lines.mapped("cost_most_likely"), lines.mapped("cost_pessimistic"), strict=True)
            version.estimate_expected, version.estimate_sigma, version.estimate_low, version.estimate_high = cmc_utils.pert_total(triples)

    @api.depends("baseline_line_ids.planned_value")
    def _compute_bac(self):
        for version in self:
            version.bac = sum(version.baseline_line_ids.mapped("planned_value"))

    @api.depends("risk_ids.emv")
    def _compute_contingency_reserve(self):
        for version in self:
            version.contingency_reserve = sum(version.risk_ids.mapped("emv"))

    @api.depends("bac", "management_reserve_percent")
    def _compute_reserves(self):
        for version in self:
            # why: the contingency is planned into the baseline lines, so the cost baseline is the BAC
            version.cost_baseline = version.bac
            version.management_reserve = version.currency_id.round(version.cost_baseline * version.management_reserve_percent / 100.0)
            version.project_budget = version.cost_baseline + version.management_reserve

    @api.constrains("version_type", "project_id")
    def _check_cmc_project(self):
        if any(v.version_type == "baseline" and not v.project_id for v in self):
            raise ValidationError(self.env._("A baseline is the plan of one job."))

    @api.constrains("management_reserve_percent")
    def _check_management_reserve_percent(self):
        if any(v.management_reserve_percent < 0 for v in self):
            raise ValidationError(self.env._("The management reserve cannot be negative."))

    def write(self, vals):
        if not set(EVM_INPUTS).isdisjoint(vals):
            self._cmc_check_editable()
        return super().write(vals)

    def action_approve(self):
        self._cmc_check_manager()
        for baseline in self.filtered(lambda v: v.version_type == "baseline" and v.state == "draft"):
            if self.search_count([("parent_id", "=", baseline.id), ("version_type", "=", "baseline")]):
                raise UserError(self.env._("%s has a newer re-baseline: approve that one.", baseline.display_name))
            if not baseline.estimate_line_ids:
                raise UserError(self.env._("%s has no estimate line: nothing to baseline.", baseline.display_name))
            baseline._cmc_evm_plan()
        baselines = self.filtered(lambda v: v.version_type == "baseline" and v.state == "draft")
        res = super().action_approve()
        for baseline in baselines.filtered("parent_id"):
            old = baseline._cmc_lineage() - baseline
            # why the sentinel: an approved version accepts no write, the flag is the engine's
            old.filtered(lambda v: v.version_type == "baseline" and v.state == "done").with_context(cmc_run_state=CMC_RUN_STATE).write(
                {"cmc_superseded": True}
            )
        return res

    def _cmc_lineage(self):
        """This version and its ancestors, newest first."""
        self.ensure_one()
        chain, version = self.browse(), self
        while version:
            chain |= version
            version = version.parent_id
        return chain

    def action_cmc_evm_plan(self):
        self._cmc_check_editable()
        for baseline in self:
            baseline._cmc_evm_plan()
        return True

    def _cmc_evm_plan(self):
        """Rate the hours from the rate card, then replace the time-phased baseline (PV per task and month)."""
        self.ensure_one()
        lines = self.estimate_line_ids
        month_rates = self._cmc_evm_month_rates(lines.filtered("hours_pessimistic"))
        for rate, group in lines.filtered(lambda line: line in month_rates).grouped(
            lambda line: round(sum(share * month_rates[line][month] for month, share in line._phase_shares().items()), 4)
        ).items():
            group.hourly_rate = rate
        currency = self.currency_id
        phased = defaultdict(float)
        for line in lines:
            shares, rates = line._phase_shares(), month_rates.get(line, {})
            # a dearer month carries more of the cost: its weight is its days x (hours x its rate + material)
            weights = {month: share * (line.hours_expected * rates.get(month, 0.0) + line.material_cost) for month, share in shares.items()}
            parts = cmc_utils.spread(currency.round(line.cost_expected), weights if sum(weights.values()) else shares, currency.rounding)
            for month, amount in parts.items():
                phased[line.task_id.id, month] += amount
        self._cmc_evm_add_contingency(phased)
        # why sudo: the baseline rows are written by the engine only, whoever prepares the estimate
        self.baseline_line_ids.sudo().unlink()
        self.env["cmc.evm.baseline.line"].sudo().create([
            {"version_id": self.id, "task_id": task_id, "date": month, "planned_value": amount}
            for (task_id, month), amount in phased.items()
        ])

    def _cmc_evm_add_contingency(self, phased):
        """Add to `phased` ({(task id, month): amount}) the EMV of the risks, over the months of the work package
        in proportion to its estimate. A risk with an EMV must name a work package that has an estimate (FS-0605 §5.2)."""
        months_by_task = defaultdict(dict)
        for (task_id, month), amount in phased.items():
            months_by_task[task_id][month] = amount
        unassigned = self.risk_ids.filtered(lambda risk: risk.emv and risk.task_id.id not in months_by_task)
        if unassigned:
            raise UserError(self.env._(
                "Assign a work package with an estimate to these risks before planning: %s", ", ".join(unassigned.mapped("name")),
            ))
        emv_by_task = defaultdict(float)
        for risk in self.risk_ids:
            emv_by_task[risk.task_id.id] += risk.emv
        for task_id, emv in emv_by_task.items():
            weights = months_by_task.get(task_id)
            if weights and sum(weights.values()):
                for month, amount in cmc_utils.spread(self.currency_id.round(emv), weights, self.currency_id.rounding).items():
                    phased[task_id, month] += amount

    def _cmc_evm_month_rates(self, lines):
        """{line: {month: hourly rate}} from the rate card of THIS version: the latest row valid from the month (one search)."""
        if not lines:
            return {}
        rates = self.env["cmc.rate"].search([
            ("holder_model", "=", "account.analytic.account"), ("holder_id", "in", lines.center_id.ids),
            ("driver_id", "=", self.cmc_rate_driver_id.id), ("component", "=", "total"),
            ("origin_model", "=", self._name), ("origin_id", "=", self.id), ("company_id", "=", self.company_id.id),
        ], order="date, id")
        card = defaultdict(list)
        for rate in rates:
            card[rate.holder_id].append((rate.date, rate.value))
        month_rates = {}
        for line in lines:
            entries = card[line.center_id.id]
            dates = [date for date, _value in entries]
            month_rates[line] = by_month = {}
            for month in line._phase_shares():
                if not (found := bisect_right(dates, month)):
                    raise UserError(self.env._(
                        "No rate on the rate card for %(center)s in %(month)s.", center=line.center_id.display_name, month=month,
                    ))
                by_month[month] = entries[found - 1][1]
        return month_rates
