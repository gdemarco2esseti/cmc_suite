"""FS-0410 US-06: spending against ABC cost by department and resource (Frost, tab. 6.7); percentages are on the ABC cost."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_utils import month_start

from .cmc_abc_engine import RESOURCE_STAGES


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_abm_variance_pct = fields.Float(string="ABM Variance Threshold (%)", default=15.0)

    @api.constrains("cmc_abm_variance_pct")
    def _check_cmc_abm_variance_pct(self):
        if self.filtered(lambda company: company.cmc_abm_variance_pct < 0):
            raise ValidationError(self.env._("The ABM variance threshold cannot be negative."))


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_abm_variance_pct = fields.Float(related="company_id.cmc_abm_variance_pct", readonly=False)


class CmcAbmVariance(models.Model):
    _name = "cmc.abm.variance"
    _description = "ABM Variance Report"
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    run_id = fields.Many2one(
        "cmc.abc.run", string="Run of the Period", required=True, ondelete="cascade", index=True, check_company=True,
        domain="[('state', '=', 'done')]",
    )
    reference_run_id = fields.Many2one(
        "cmc.abc.run", string="Reference Run", ondelete="set null", check_company=True, domain="[('state', '=', 'done')]",
        help="Its unit costs give the ABC cost of the volume of the period. Empty: what the run charges at its own rates.",
    )
    warning = fields.Text(readonly=True, copy=False)
    threshold_pct = fields.Float(
        string="Attention Threshold (%)", compute="_compute_threshold_pct", store=True, readonly=False, precompute=True)
    line_ids = fields.One2many("cmc.abm.variance.line", "variance_id", string="By Resource", readonly=True)
    center_line_ids = fields.One2many("cmc.abm.variance.center", "variance_id", string="By Department", readonly=True)

    @api.depends("company_id")
    def _compute_threshold_pct(self):
        for report in self:
            report.threshold_pct = report.company_id.cmc_abm_variance_pct

    @api.constrains("run_id", "reference_run_id")
    def _check_runs(self):
        if any(run.state != "done" for run in self.run_id | self.reference_run_id):
            raise ValidationError(self.env._("A variance report reads computed runs."))

    def action_compute(self):
        self.check_access("write")
        for report in self:
            if any(run.state != "done" for run in report.run_id | report.reference_run_id):
                raise UserError(self.env._("A variance report reads computed runs."))
            figures, mute = report._cmc_figures()
            vals_list, by_center = [], defaultdict(lambda: [0.0, 0.0])
            for (center_id, resource_id), (actual, abc) in figures.items():
                vals_list.append(report._cmc_variance_vals(actual, abc, center_id=center_id, resource_id=resource_id))
                by_center[center_id][0] += vals_list[-1]["actual_amount"]
                by_center[center_id][1] += vals_list[-1]["abc_amount"]
            centers = [report._cmc_variance_vals(actual, abc, center_id=center_id) for center_id, (actual, abc) in by_center.items()]
            # why sudo: the rows are results of this action, users only read them
            report.sudo().line_ids.unlink()
            report.sudo().center_line_ids.unlink()
            self.env["cmc.abm.variance.line"].sudo().create(vals_list)
            self.env["cmc.abm.variance.center"].sudo().create(centers)
            report.sudo().warning = mute and self.env._(
                "The cost of these activities does not follow the volume: only one of the two runs measures them in minutes, "
                "and minutes cannot be told in the unit of their driver, or some documents have no cost object: %s", ", ".join(mute.mapped("name")))
        return True

    def _cmc_variance_vals(self, actual, abc, **vals):
        actual, abc = self.company_id.currency_id.round(actual), self.company_id.currency_id.round(abc)
        variance = self.company_id.currency_id.round(actual - abc)
        percent = variance / abc * 100.0 if abc else 0.0
        over = float_compare(abs(percent), self.threshold_pct, precision_digits=2) > 0 if abc else bool(variance)
        return {
            "variance_id": self.id, "actual_amount": actual, "abc_amount": abc, "variance_amount": variance, "variance_percent": percent,
            "over_threshold": over, "date": month_start(self.run_id.date_from) if self.run_id.date_from else False, **vals,
        }

    def _cmc_resource_flows(self, run):
        """[(resource, center id, activity, amount)] of the spending of a run."""
        groups = self.env["cmc.abc.flow"]._read_group(
            [("run_id", "=", run.id), ("stage", "in", RESOURCE_STAGES), ("source_resource_id", "!=", False)],
            ["source_resource_id", "center_id", "target_activity_id"], ["amount:sum"],
        )
        return [(resource, center.id or resource.center_id.id, activity, amount) for resource, center, activity, amount in groups]

    def _cmc_figures(self):
        """({(center id, resource id): [actual spending, ABC cost]}, activities whose volume has no common unit in the two runs)."""
        self.ensure_one()
        run, reference = self.run_id, self.reference_run_id
        costs = {row.activity_id.id: row for row in run.activity_cost_ids}
        flows = self._cmc_resource_flows(run)
        figures = defaultdict(lambda: [0.0, 0.0])
        for resource, center, activity, amount in flows:
            figures[(center, resource.id)][0] += amount
            if not reference and activity:
                # the share the run does not leave as unused capacity
                row = costs[activity.id]
                figures[(center, resource.id)][1] += amount * (1 - row.unused_cost / row.total_cost) if row.total_cost else amount
        mute = self.env["cmc.abc.activity"]
        if not reference:
            return figures, mute
        # activities are matched through their origin, resources through their code
        ref_flows = self._cmc_resource_flows(reference)
        target_of = run._cmc_tag_targets(self.env["cmc.abc.activity"].union(*(activity for _r, _c, activity, _a in ref_flows)))
        ref_costs = {row.activity_id.id: row for row in reference.activity_cost_ids}
        no_cost = self.env["cmc.abc.activity.cost"]
        resource_of = {(center, resource.code): resource.id for resource, center, _activity, _amount in flows}
        for resource, center, activity, amount in ref_flows:
            target = activity and target_of.get(activity.id)
            if not target:
                continue
            pair = ref_costs.get(activity.id, no_cost)._cmc_comparable_qty(costs.get(target, no_cost))
            if pair is None:
                mute |= activity
            used, volume = pair or (0.0, 0.0)
            # an activity without a driver, or whose two quantities have no common unit, has a cost that does not follow the volume
            abc = amount / used * volume if used else (amount if target in costs else 0.0)
            figures[(center, resource_of.get((center, resource.code), resource.id))][1] += abc
        return figures, mute


class CmcAbmVarianceRow(models.AbstractModel):
    _name = "cmc.abm.variance.row"
    _description = "ABM Variance Figures"

    variance_id = fields.Many2one("cmc.abm.variance", string="Variance Report", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="variance_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Department", index=True)
    date = fields.Date(index=True)
    actual_amount = fields.Monetary(string="Actual Spending")
    abc_amount = fields.Monetary(string="ABC Cost")
    variance_amount = fields.Monetary(string="Variance")
    variance_percent = fields.Float(string="Variance on ABC Cost (%)", digits=(16, 4), aggregator=None)
    over_threshold = fields.Boolean(string="Over the Threshold")


class CmcAbmVarianceLine(models.Model):
    _name = "cmc.abm.variance.line"
    _inherit = ["cmc.abm.variance.row"]
    _description = "ABM Variance by Resource"
    _order = "variance_id, center_id, id"

    resource_id = fields.Many2one("cmc.abc.resource", index=True, ondelete="cascade")


class CmcAbmVarianceCenter(models.Model):
    _name = "cmc.abm.variance.center"
    _inherit = ["cmc.abm.variance.row"]
    _description = "ABM Variance by Department"
    _order = "variance_id, center_id, id"
