import logging
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_quality_check import month_label
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_base.models.cmc_utils import is_whole_months, month_end, month_range, spread

from .cmc_hours import format_hours

_logger = logging.getLogger(__name__)

MOD_XMLID = "cmc_base.cmc_element_mod"
ABSORBED_XMLID = "cmc_hr_timesheet.cmc_element_absorbed_labour"


class CmcLabourTransfer(models.Model):
    _name = "cmc.labour.transfer"
    _inherit = ["cmc.run.mixin"]
    _description = "Labour Transfer from Timesheets"
    _order = "date_to desc, id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    compute_warning = fields.Text(readonly=True, copy=False, help="What the last computation could not transfer cleanly.")
    posted_line_ids = fields.One2many("account.analytic.line", "cmc_labour_transfer_id", string="Posted Lines")
    read_ids = fields.One2many("cmc.labour.transfer.read", "transfer_id", string="Hours Read")

    _cmc_input_fields = ("company_id", "date_from", "date_to")
    _cmc_output_fields = ("compute_warning",)
    _cmc_result_fields = ("posted_line_ids", "read_ids")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(run.date_to < run.date_from for run in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))

    # ---- compute ------------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        if self.company_id.cmc_labour_source == "operator":
            raise UserError(self.env._(
                "The labour hours of %(company)s come from the production operators: choose Timesheets as the source to transfer "
                "the timesheet hours",
                company=self.company_id.display_name,
            ))
        self._cmc_check_period()
        warnings = []
        costs, hours, line_ids = self._cmc_job_costs(warnings)
        vals_list = self._cmc_job_leg_vals(costs) if costs else []
        # the counter legs relieve exactly what the job legs charged
        relief = defaultdict(float)
        for (_project, center, month), cost in costs.items():
            relief[center, month] += cost
        vals_list += self._cmc_counter_leg_vals(relief, hours, warnings)
        self.env["account.analytic.line"].create(vals_list)
        # why sudo: the reads are engine rows, no user creates them
        lines = self.env["account.analytic.line"].sudo().browse(line_ids)
        self.env["cmc.labour.transfer.read"].sudo().create([self._cmc_read_vals(line) for line in lines])
        self.write({"compute_warning": "\n".join(warnings) or False})

    def _cmc_check_closing(self):
        # why: the closing froze the cost of the centers net of this transfer; moving it afterwards would change the
        # gross (and the capacity rate) under a certified figure
        # why sudo: the closing must be seen whatever the user's record rules show
        closing = self.env["cmc.closing.run"].sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "=", "done"), ("version_id", "=", False),
            ("date_from", "<=", self.date_to), ("date_to", ">=", self.date_from),
        ], limit=1)
        if closing:
            raise UserError(self.env._(
                "The closing run %(closing)s covers this period: reopen it before computing or resetting the labour transfer, "
                "then compute the closing again.",
                closing=closing.name,
            ))

    def _cmc_check_no_dependents(self):
        for run in self:
            run._cmc_check_closing()
        super()._cmc_check_no_dependents()

    def _cmc_check_period(self):
        self._cmc_check_closing()
        if not is_whole_months(self.date_from, self.date_to):
            raise UserError(self.env._("A labour transfer covers whole months (from the 1st to the last day of a month)."))
        # why sudo: an overlapping transfer must be seen whatever the user's record rules show; it would relieve the
        # centers twice (V7)
        overlap = self.sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "=", "done"), ("id", "!=", self.id),
            ("date_from", "<=", self.date_to), ("date_to", ">=", self.date_from),
        ], limit=1)
        if overlap:
            raise UserError(self.env._(
                "%(run)s already transfers the hours of this period: reset it to draft before computing another one.",
                run=overlap.display_name,
            ))

    def _cmc_job_costs(self, warnings):
        """({(project, center, month): cost (positive)}, {(center, month): hours}, ids of the lines read), in one aggregate."""
        company = self.company_id
        # why sudo + active_test: the figure must not depend on the timesheets the user sees nor on archived records
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        job_domain = Line._cmc_transfer_window_domain(self) & Line._cmc_labour_timesheet_domain(company)
        rows = self._cmc_job_rows(Line, job_domain)
        if company.cmc_labour_project_scope == "job_plan" and not Line._cmc_job_plan(company):
            warnings.append(self.env._("Set the analytic plan of the cost object type Job: no project generates direct labour"))
        for employee in self.env["hr.employee"].union(*(employee for _project, employee, center, *_rest in rows if not center)):
            warnings.append(self.env._(
                "The employee %(employee)s has no cost center: their hours cannot be taken off any center", employee=employee.display_name,
            ))
        no_account = self.env["project.project"].union(*(project for project, *_rest in rows if not project.account_id))
        if no_account:
            warnings.append(self.env._(
                "Jobs without an analytic account receive no labour: %s.", ", ".join(no_account.mapped("display_name")),
            ))
        rows = [row for row in rows if row[2] and row[0].account_id]
        by_center_rate = company.cmc_labour_rate_mode == "center"
        rates = self._cmc_approved_rates([(row[0], row[2], row[3]) for row in rows]) if by_center_rate else {}
        costs, valued, unvalued = self._cmc_value_rows(rows, rates if by_center_rate else None)
        zero = defaultdict(float)
        for _project, employee, _center, _month, hours, *_rest in unvalued:
            if hours:
                zero[employee] += hours
        if by_center_rate and zero:
            warnings.append(self.env._(
                "Timesheet hours valued at zero are not transferred: %s.",
                ", ".join(self.env._("%(employee)s %(hours)s h", employee=e.display_name, hours=h) for e, h in zero.items()),
            ))
        elif not by_center_rate:
            # why a read of its own: a line without cost inside a valued group would otherwise go unreported
            for employee, project, hours in Line._read_group(
                job_domain & Domain("amount", "=", 0.0) & Domain("unit_amount", "!=", 0.0), ["employee_id", "project_id"], ["unit_amount:sum"],
            ):
                warnings.append(self.env._(
                    "The employee %(employee)s has no hourly cost: %(hours)s hours on %(job)s not valued",
                    employee=employee.display_name, hours=format_hours(self.env, hours), job=project.name,
                ))
        for employee, month, logged, available, excess in self.env["hr.employee"]._cmc_excess_hours(company, self.date_from, self.date_to):
            warnings.append(self.env._(
                "%(employee)s: %(hours)s hours logged in %(month)s against %(available)s available (+%(excess)s)",
                employee=employee.display_name, month=month_label(self.env, month), hours=format_hours(self.env, logged),
                available=format_hours(self.env, available), excess=format_hours(self.env, excess),
            ))
        hours = defaultdict(float)
        line_ids = []
        for _project, _employee, center, month, qty, _amount, ids in valued:
            hours[center, month] += qty
            line_ids += ids
        return costs, hours, line_ids

    @api.model
    def _cmc_job_rows(self, Line, domain):
        """[(project, employee, center, month, hours, amount, line ids)] of the job hours in `domain`."""
        rows = Line._read_group(
            domain, ["project_id", "employee_id", "employee_id.cmc_center_id", "date:month"], ["unit_amount:sum", "amount:sum", "id:array_agg"],
        )
        return [(project, employee, center, fields.Date.to_date(month), *totals) for project, employee, center, month, *totals in rows]

    def _cmc_value_rows(self, rows, rates):
        """(costs by (project, center, month), rows whose hours are transferred, rows at zero cost). `rates`: {(center id,
        month): hourly rate}, None with the employee method. The one rule of what a transfer reads."""
        currency = self.company_id.currency_id
        costs = defaultdict(float)
        valued, unvalued = [], []
        for row in rows:
            project, _employee, center, month, hours, amount, _ids = row
            cost = hours * rates[center.id, month] if rates is not None else -amount
            costs[project, center, month] += cost
            (valued if currency.round(cost) else unvalued).append(row)
        costs = {key: currency.round(cost) for key, cost in costs.items()}
        costs = {key: cost for key, cost in costs.items() if cost}
        return costs, [row for row in valued if (row[0], row[2], row[3]) in costs], unvalued

    def _cmc_read_vals(self, line):
        return {
            "transfer_id": self.id, "line_id": line.id, "company_id": self.company_id.id, "date": line.date.replace(day=1),
            "hours": line.unit_amount, "project_id": line.project_id.id, "employee_id": line.employee_id.id,
        }

    @api.model
    def _cmc_rebuild_reads(self):
        """Reads of the transfers computed before they were recorded, from the job timesheets of their months that existed
        when they were computed. Transfers that already have reads are left alone."""
        # why sudo + active_test: migration of engine rows, whatever the rules and the archived records
        runs = self.sudo().search([("state", "=", "done"), ("posted_line_ids", "!=", False), ("read_ids", "=", False)])
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        computed = {row.res_id: row.computed_on for row in runs._cmc_registers()}
        vals_list = []
        for company, company_runs in runs.grouped("company_id").items():
            windows = []
            for run in company_runs:
                # why one second more: computed_on has no microseconds, create_date does
                until = computed.get(run.id) or max(run.posted_line_ids.mapped("create_date"))
                windows.append(Line._cmc_transfer_window_domain(run) & Domain("create_date", "<", until + timedelta(seconds=1)))
            rows = self._cmc_job_rows(Line, Line._cmc_labour_timesheet_domain(company) & Domain.OR(windows))
            rows = [row for row in rows if row[2] and row[0].account_id]
            rates = None
            if company.cmc_labour_rate_mode == "center":
                # why no error on a rate gone missing: the transfer was computed, its hours decide
                rates = defaultdict(lambda: 1.0, {
                    (rate.center_id.id, rate.date): rate.hourly_rate
                    for rate in self.env["cmc.labour.rate"].sudo().search([("company_id", "=", company.id)])
                })
            by_month = {month: run for run in company_runs for month in month_range(run.date_from, run.date_to)}
            valued = company_runs[:1]._cmc_value_rows(rows, rates)[1]
            lines = Line.browse([line_id for row in valued for line_id in row[-1]])
            lines.fetch(["date", "unit_amount", "project_id", "employee_id"])
            vals_list += [by_month[line.date.replace(day=1)]._cmc_read_vals(line) for line in lines]
        # why the sentinel: the reads are result rows of a computed run
        self.env["cmc.labour.transfer.read"].with_context(cmc_run_state=CMC_RUN_STATE).sudo().create(vals_list)
        for run in runs:
            read, posted = sum(run.read_ids.mapped("hours")), sum(run.posted_line_ids.mapped("unit_amount"))
            if not float_compare(read, posted, precision_digits=2):
                continue
            _logger.warning(
                "Labour transfer %s (id %s): %.2f hours rebuilt from the timesheets, %.2f on its posted lines.",
                run.name, run.id, read, posted,
            )
            message = self.env._(
                "Hours rebuilt at the upgrade: %(read)s, against %(posted)s posted. Check the timesheets of these months.",
                read=format_hours(self.env, read), posted=format_hours(self.env, posted),
            )
            warnings = (run.compute_warning or "").splitlines()
            if message not in warnings:
                # why the sentinel: an output of the computed run
                run.with_context(cmc_run_state=CMC_RUN_STATE).compute_warning = "\n".join([*warnings, message])

    def action_reset_to_draft(self):
        # why sudo: the hours read are engine rows; a line left in a closed month is read by no one from now on
        # why browse the ids: the prefetch of read_ids.line_id dies with the reads, one query per line
        lines = self.env["account.analytic.line"].sudo().browse(self.sudo().read_ids.line_id.ids)
        res = super().action_reset_to_draft()
        lines._cmc_core_timesheets()._cmc_mark_late_hours()
        return res

    def _cmc_approved_rates(self, rows):
        centers = self.env["account.analytic.account"].union(*(row[1] for row in rows))
        # why sudo: certified company scope, whatever the rate rules show the user
        rates = self.env["cmc.labour.rate"].sudo().search([
            ("company_id", "=", self.company_id.id), ("center_id", "in", centers.ids), ("date", "in", [row[2] for row in rows]),
        ])
        by_key = {(rate.center_id.id, rate.date): rate for rate in rates}
        approved = {}
        for _project, center, month in rows:
            rate = by_key.get((center.id, month))
            if not rate or rate.state != "approved":
                raise UserError(self.env._(
                    "The approved labour rate of %(center)s for %(month)s is missing",
                    center=center.code or center.display_name, month=month_label(self.env, month),
                ))
            approved[center.id, month] = rate.hourly_rate
        return approved

    def _cmc_job_leg_vals(self, costs):
        projects = self.env["project.project"].union(*(key[0] for key in costs))
        # one batch of cost objects, aligned with the projects
        objects = dict(zip(
            projects.ids, self.env["cmc.cost.object"]._cmc_ensure_objects(projects, company=self.company_id, object_type="project"),
            strict=True,
        ))
        mod = self.env.ref(MOD_XMLID)
        return [
            {
                "name": "%s - %s" % (self.name, project.display_name), "date": month_end(month), "company_id": self.company_id.id,
                "amount": -cost, project.account_id.plan_id._column_name(): project.account_id.id,
                "cmc_cost_object_id": objects[project.id].id, "cmc_cost_element_id": mod.id, "cmc_behavior": "variable",
                "cmc_directness": "direct", "cmc_labour_transfer_id": self.id, "cmc_is_relocation": True,
            }
            for (project, _center, month), cost in costs.items()
        ]

    def _cmc_counter_leg_vals(self, relief, hours, warnings):
        """Relief of each center and month, split fixed/variable pro rata of its GROSS cost (AD-136, V12)."""
        company, currency = self.company_id, self.company_id.currency_id
        absorbed = self.env.ref(ABSORBED_XMLID)
        # the legs of this very transfer (and of any other) never count in the gross cost
        gross = ~Domain(self.env["account.analytic.line"]._cmc_labour_transfer_domain())
        centers_by_month = defaultdict(lambda: self.env["account.analytic.account"])
        for center, month in relief:
            centers_by_month[month] |= center
        vals_list = []
        for month, centers in centers_by_month.items():
            costs = {
                behavior: centers._cmc_cost_groups(month, month_end(month), behavior=behavior, company=company, extra_domain=gross)
                for behavior in ("fixed", "variable")
            }
            for center in centers:
                amount = relief[center, month]
                weights = {behavior: max(costs[behavior].get(center.id, 0.0), 0.0) for behavior in costs}
                gross_cost = sum(weights.values())
                if amount > gross_cost:
                    warnings.append(self.env._(
                        "The relief of %(center)s in %(month)s (%(relief)s) exceeds its gross cost (%(cost)s).",
                        center=center.display_name, month=month.strftime("%Y-%m"), relief=amount, cost=gross_cost,
                    ))
                if gross_cost <= 0:
                    weights = {"fixed": 1.0}
                shares = spread(amount, weights, currency.rounding)
                # the hours sit on the first leg only: the legs of a month are one transfer, not several
                first = next((behavior for behavior, share in shares.items() if share), None)
                vals_list += [
                    {
                        "name": self.name, "date": month_end(month), "company_id": company.id, "amount": share,
                        "unit_amount": hours[center, month] if behavior == first else 0.0,
                        center.plan_id._column_name(): center.id, "cmc_cost_element_id": absorbed.id, "cmc_behavior": behavior,
                        "cmc_labour_transfer_id": self.id, "cmc_is_relocation": True,
                    }
                    for behavior, share in shares.items() if share
                ]
        return vals_list
