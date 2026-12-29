from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain

from odoo.tools import float_is_zero

MOD_XMLID = "cmc_base.cmc_element_mod"


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_plan_account_ids = fields.Many2many(
        "account.analytic.account", string="Accounts of the Line", compute="_compute_cmc_plan_account_ids",
        search="_search_cmc_plan_account_ids", help="The analytic accounts of the line, in every plan column.",
    )

    @api.depends(lambda self: self._get_plan_fnames())
    def _compute_cmc_plan_account_ids(self):
        fnames = self._get_plan_fnames()
        for line in self:
            line.cmc_plan_account_ids = self.env["account.analytic.account"].union(*(line[fname] for fname in fnames))

    def _search_cmc_plan_account_ids(self, operator, value):
        if operator != "in":
            return NotImplemented
        return Domain.OR(Domain(fname, "in", value) for fname in self._get_plan_fnames())

    @api.model
    def _cmc_perimeter_neutral_domain(self):
        # why any!: the flag says nothing about the account, so it is not filtered by the user's rules
        job_account = Domain("cmc_is_job_account", "=", True)
        return (
            super()._cmc_perimeter_neutral_domain() & Domain("project_id", "=", False)
            & Domain.AND(Domain(fname, "not any!", job_account) for fname in self._get_plan_fnames())
        )

    @api.depends(lambda self: ["project_id", "cmc_labour_transfer_id", *(f"{fname}.cmc_is_job_account" for fname in self._get_plan_fnames())])
    def _compute_cmc_perimeter_neutral(self):
        super()._compute_cmc_perimeter_neutral()

    def _cmc_perimeter_job(self):
        accounts = self.cmc_plan_account_ids.with_context(active_test=False)
        return self.project_id or accounts.project_ids[:1]

    cmc_labour_transfer_id = fields.Many2one(
        "cmc.labour.transfer", string="Labour Transfer", index="btree_not_null", ondelete="restrict", readonly=True, copy=False,
        help="Labour transfer run that posted this system line.",
    )

    cmc_after_close_month = fields.Date(
        string="Logged After Close In", readonly=True, copy=False, index="btree_not_null",
        help="Set when hours of a closed month are logged, changed or moved out: the first open month then, whose checks report them.",
    )

    cmc_labour_read_ids = fields.One2many("cmc.labour.transfer.read", "line_id", string="Read by Labour Transfers", readonly=True)

    _cmc_labour_transfer_requires_relocation = models.Constraint(
        "CHECK(cmc_labour_transfer_id IS NULL OR cmc_is_relocation IS TRUE)",
        "A line linked to a labour transfer must be a relocation posting.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_late_month_write(vals_list)
        lines = super().create(vals_list)
        lines._cmc_stamp_project_object()
        return lines

    def write(self, vals):
        self._cmc_check_late_month_write([vals])
        # why here too: hr_timesheet refuses foreign lines first, hiding the CMC allocation lock message
        self._cmc_check_relocation_lock([vals])
        # must sit above hr_timesheet in the MRO: its checks refuse foreign writes
        if self._cmc_classification_gate(vals):
            return True
        # read before the write: a line moved out of a closed month must be marked too
        left = {}
        triggered = vals.keys() & self._cmc_late_triggers()
        if triggered:
            left = {line.id: (line.company_id, line.date) for line in self._cmc_core_timesheets()}
        res = super().write(vals)
        # why task_id: project_id is a stored compute on task_id, a task-only write moves the line
        if "project_id" in vals or "task_id" in vals:
            self._cmc_stamp_project_object()
        if triggered:
            self._cmc_core_timesheets()._cmc_mark_late_hours(left)
        return res

    def _cmc_check_late_month_write(self, vals_list):
        if not self.env.su and any("cmc_after_close_month" in vals for vals in vals_list):
            raise AccessError(self.env._("The month of late hours is set by the system only."))

    # ---- hours of closed months (AD-206) ------------------------------------

    @api.model
    def _cmc_late_triggers(self):
        """Fields whose change, on a line of a closed month, is reported by the checks of the first open one."""
        return {"unit_amount", "date", "project_id", "task_id", "employee_id"}

    def _compute_project_id(self):
        # why: a task moved to another project moves its hours without any write() on them
        before = {line.id: line.project_id for line in self if line.id}
        super()._compute_project_id()
        moved = self.filtered(lambda line: before.get(line.id) and line.project_id != before[line.id])
        moved._cmc_core_timesheets()._cmc_mark_late_hours()

    def _cmc_core_timesheets(self):
        """The timesheets of the core app: a project and no link to a run or to an operational source."""
        links = (*self._cmc_relocation_link_fields(), *self._cmc_operational_link_fields())
        # why sudo: the links are read whatever the user may see; the lines stay in the caller's environment
        return self & self.sudo().filtered(
            lambda line: line.project_id and not line.move_line_id and not any(line[fname] for fname in links)
        )

    def _cmc_in_closed_month(self):
        closed = self.env["cmc.control.period"]._cmc_closed_keys(self._cmc_period_keys())
        if not closed:
            return self.browse()
        return self.filtered(lambda line: (line.company_id.id, False, line.date.replace(day=1)) in closed)

    def _cmc_mark_late_hours(self, left=None):
        """Mark the lines that are, were before the write (`left`: {id: (company, date)}) or were transferred in a closed
        month, each on the calendar of that company; never clear."""
        Period = self.env["cmc.control.period"]
        left = left or {}
        months = {}
        for line in self:
            days = [(line.company_id, line.date), *([left[line.id]] if line.id in left else [])]
            months[line.id] = {(company, day.replace(day=1)) for company, day in days}
        # why sudo: the month a company transferred the line in counts, whoever changes it and wherever it went
        for read in self.sudo().cmc_labour_read_ids:
            months[read.line_id.id].add((read.company_id, read.date))
        closed = Period._cmc_closed_keys([(company.id, False, month) for keys in months.values() for company, month in keys])
        first_open = {}
        marks = defaultdict(list)
        for line in self:
            keys = [(company, month) for company, month in months[line.id] if (company.id, False, month) in closed]
            if not keys:
                continue
            for key in keys:
                if key not in first_open:
                    first_open[key] = Period._cmc_first_open_date(*key)
            month = max(first_open[key] for key in keys)
            if line.cmc_after_close_month != month:
                marks[month].append(line.id)
        for month, ids in marks.items():
            # why sudo: the marker is system data, set whoever logs the hours
            self.browse(ids).sudo().write({"cmc_after_close_month": month})

    def _cmc_shift_late_lines(self):
        # why: an employee's timesheet is never refused nor moved by the closed month; it is marked instead
        timesheets = self._cmc_core_timesheets()
        super(AccountAnalyticLine, self - timesheets)._cmc_shift_late_lines()
        timesheets._cmc_mark_late_hours()

    def _cmc_check_period_write(self, vals):
        # why the vals test: a timesheet losing its project would enter the cost base of the closed month
        exempt = self._cmc_core_timesheets() if vals.get("project_id", True) else self.browse()
        super(AccountAnalyticLine, self - exempt)._cmc_check_period_write(vals)

    def _cmc_period_unlink_keys(self):
        # why: hours no transfer read leave no figure behind: a closed month does not keep them. The month a transfer
        # read them in keeps them even after they moved out of it
        timesheets = self._cmc_core_timesheets()
        keys = super(AccountAnalyticLine, self - timesheets)._cmc_period_unlink_keys()
        # why sudo: whoever deletes has no right on the reads
        for read in timesheets.sudo().cmc_labour_read_ids:
            keys += [(read.company_id.id, False, read.date), (read.company_id.id, False, read.line_id.date)]
        return keys

    def _cmc_capacity_rows(self):
        # why: late hours must not resync the capacity analyses of a closed month
        return super(AccountAnalyticLine, self - self._cmc_core_timesheets()._cmc_in_closed_month())._cmc_capacity_rows()

    @api.model
    def _cmc_period_guarded_fields(self):
        return super()._cmc_period_guarded_fields() - {"cmc_after_close_month"}

    # ---- readers of the hours -----------------------------------------------

    @api.model
    def _cmc_read_timesheet_domain(self, company):
        """Every timesheet of the company the management control reads (excluded projects out)."""
        return Domain([
            ("company_id", "=", company.id), ("project_id", "!=", False), ("employee_id", "!=", False),
            ("project_id.cmc_timesheet_usage", "!=", "excluded"),
        ])

    @api.model
    def _cmc_transfer_window_domain(self, run):
        """The lines of the run's months that no other executed transfer read."""
        return (
            Domain("date", ">=", run.date_from) & Domain("date", "<=", run.date_to)
            & Domain("cmc_labour_read_ids", "not any", [("transfer_id", "!=", run.id)])
        )

    @api.model
    def _cmc_job_plan(self, company):
        # why sudo: configuration read by the engine whatever the user's rules show
        return self.env["cmc.cost.object.type"].sudo().search(
            [("company_id", "=", company.id), ("object_type", "=", "job")], limit=1
        ).plan_id

    @api.model
    def _cmc_job_hours_domain(self, company):
        """Timesheets on the projects that generate direct labour, per the company scope."""
        domain = self._cmc_read_timesheet_domain(company)
        if company.cmc_labour_project_scope == "marked":
            return domain & Domain("project_id.cmc_timesheet_usage", "=", "job")
        plan = self._cmc_job_plan(company)
        return domain & Domain("project_id.account_id.root_plan_id", "=", plan.id) if plan else Domain.FALSE

    @api.model
    def _cmc_labour_timesheet_domain(self, company):
        """The job hours the transfer reads; a hook for the modules that narrow them."""
        return self._cmc_job_hours_domain(company)

    def _cmc_group_center(self):
        """Hours on a project belong to the group of the employee; excluded projects to none."""
        centers = super()._cmc_group_center()
        # why sudo: the center of the employee is read by the engine whatever the user sees
        for line in self.sudo().filtered(lambda line: line.project_id and line.employee_id):
            if line.project_id.cmc_timesheet_usage == "excluded":
                centers[line.id] = self.env["account.analytic.account"]
            elif line.employee_id.cmc_center_id:
                centers[line.id] = line.employee_id.cmc_center_id
        return centers

    @api.model
    def _cmc_group_center_domain(self, centers):
        return super()._cmc_group_center_domain(centers) | (
            Domain("project_id", "!=", False) & Domain("employee_id.cmc_center_id", "in", centers.ids)
        )

    def _cmc_stamp_project_object(self):
        """Hours on a project are cost of that project (AD-106); one batch per company."""
        # why sudo: employees logging hours have no CMC group nor rights on the registry
        # M61: only an empty or project-type object is the bridge's own; a hand-set object of another type stays
        lines = self.sudo().filtered(
            lambda line: line.project_id
            and (not line.cmc_cost_object_id or line.cmc_cost_object_id.object_type == "project")
        )
        for company in lines.company_id:
            company_lines = lines.filtered(lambda line: line.company_id == company)
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(
                company_lines.project_id, company=company, object_type="project"
            )
            by_project = dict(zip(company_lines.project_id.ids, objects.ids, strict=True))
            for project, group in company_lines.grouped("project_id").items():
                group.write({"cmc_cost_object_id": by_project[project.id]})

    @api.model
    def _cmc_classify_trigger_fields(self):
        # the timesheet grid, the portal and most imports create the row first
        # and write project/employee/hours afterwards.
        return super()._cmc_classify_trigger_fields() | {
            "project_id", "employee_id", "unit_amount",
            # M60: directness depends on the resolved object, which the stamp writes after create
            "cmc_cost_object_id",
        }

    def _cmc_is_timesheet_mod(self):
        """Direct labour (K12): hours with a project, an employee, and the shared direct-labour predicate."""
        self.ensure_one()
        return bool(
            self.project_id and self.employee_id
            and not float_is_zero(self.unit_amount, precision_digits=2)
            and self._cmc_is_direct_labour()
        )

    @api.model
    def _cmc_bridge_profiles(self):
        # direct labor (MOD): hours on a productive center, scaling with the hours
        return super()._cmc_bridge_profiles() + [{
            "key": "timesheet_mod",
            "match": "_cmc_is_timesheet_mod",
            "element": MOD_XMLID,
            "behavior": "variable",
            "directness": "direct",
        }]

    @api.model
    def _cmc_relocation_link_fields(self):
        return (*super()._cmc_relocation_link_fields(), "cmc_labour_transfer_id")

    @api.model
    def _cmc_labour_transfer_domain(self):
        # one predicate for every reader that must not count the legs of the transfer (AD-137)
        return Domain("cmc_labour_transfer_id", "!=", False)

    @api.model
    def _cmc_cost_base_domain(self):
        # why: AD-135, the core timesheet amounts are the payroll already booked on the centers; the hours enter the
        # suite only through the labour transfer
        return super()._cmc_cost_base_domain() + [("project_id", "=", False)]

    @api.model
    def _cmc_transfer_leg_domain(self):
        return Domain(super()._cmc_transfer_leg_domain()) | self._cmc_labour_transfer_domain()

    @api.model
    def _cmc_revenue_excluded_domain(self):
        # why: AD-135, only the lines the base cost domain used to hold (not income) and the transfer now ignores
        return (
            Domain(super()._cmc_cost_base_domain()) & Domain("project_id", "!=", False)
            & ~self._cmc_labour_transfer_domain()
        ) | Domain(super()._cmc_revenue_excluded_domain())

    @api.model
    def _cmc_source_fields(self):
        # a timesheet (project) and its labour transfer
        return (*super()._cmc_source_fields(), "project_id", "cmc_labour_transfer_id")
