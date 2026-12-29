from collections import defaultdict
from datetime import datetime, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL

from odoo.addons.cmc_base.models import cmc_utils

INDEX_FIELDS = ("cpi", "spi", "tcpi")
MONEY_FIELDS = ("cv", "sv", "eac", "eac_atypical", "eac_composite", "etc", "vac")


class CmcEvmRun(models.Model):
    _name = "cmc.evm.run"
    _inherit = ["cmc.run.mixin"]
    _description = "EVM Status Report"
    _order = "status_date desc, id desc"
    _check_company_auto = True

    _cmc_input_fields = ("company_id", "project_id", "baseline_id", "job_run_id", "status_date", "control_limit")
    _cmc_result_fields = ("task_line_ids", "curve_ids")
    _cmc_output_fields = ("bac", "pv", "ev", "ac", *MONEY_FIELDS, *INDEX_FIELDS, "rule_of_seven", "out_of_control_count")

    name = fields.Char(required=True, default=lambda self: self.env._("EVM status"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    project_id = fields.Many2one("project.project", string="Job", required=True, check_company=True, index=True)
    baseline_id = fields.Many2one(
        "cmc.plan.version", required=True, check_company=True, domain="[('version_type', '=', 'baseline'), ('cmc_superseded', '=', False)]",
    )
    job_run_id = fields.Many2one("cmc.job.cost.run", string="Job Cost Run", required=True, check_company=True, ondelete="restrict")
    status_date = fields.Date(required=True)
    control_limit = fields.Monetary(help="Band on the monthly cost variance. 0 = no limit.")
    bac = fields.Monetary(string="BAC", readonly=True, copy=False)
    pv = fields.Monetary(string="PV", readonly=True, copy=False)
    ev = fields.Monetary(string="EV", readonly=True, copy=False)
    ac = fields.Monetary(string="AC", readonly=True, copy=False)
    cv = fields.Monetary(string="CV", readonly=True, copy=False)
    sv = fields.Monetary(string="SV", readonly=True, copy=False)
    cpi = fields.Float(string="CPI", digits=(16, 4), readonly=True, copy=False)
    spi = fields.Float(string="SPI", digits=(16, 4), readonly=True, copy=False)
    tcpi = fields.Float(string="TCPI", digits=(16, 4), readonly=True, copy=False)
    eac = fields.Monetary(string="EAC", readonly=True, copy=False, help="BAC / CPI.")
    eac_atypical = fields.Monetary(string="EAC (atypical)", readonly=True, copy=False, help="AC + BAC - EV.")
    eac_composite = fields.Monetary(string="EAC (composite)", readonly=True, copy=False, help="AC + (BAC - EV) / (CPI x SPI).")
    etc = fields.Monetary(string="ETC", readonly=True, copy=False)
    vac = fields.Monetary(string="VAC", readonly=True, copy=False)
    rule_of_seven = fields.Boolean(readonly=True, copy=False, help="Seven consecutive months of variance on the same side.")
    out_of_control_count = fields.Integer(readonly=True, copy=False)
    task_line_ids = fields.One2many("cmc.evm.task.line", "run_id")
    curve_ids = fields.One2many("cmc.evm.curve", "run_id")
    is_latest = fields.Boolean(
        string="Latest Status Report", compute="_compute_is_latest", search="_search_is_latest",
        help="The computed report with the latest status date of its job.",
    )

    @api.depends("project_id", "state", "status_date")
    def _compute_is_latest(self):
        latest = set(self._cmc_latest_ids(self.project_id.ids))
        for run in self:
            run.is_latest = run.id in latest

    def _search_is_latest(self, operator, value):
        if operator not in ("=", "!="):
            raise UserError(self.env._("Unsupported search on the latest status report."))
        positive = bool(value) == (operator == "=")
        return Domain("id", "in" if positive else "not in", self._cmc_latest_ids())

    def _cmc_latest_ids(self, project_ids=None):
        """Ids of the computed report with the latest status date of each job (the highest id on a tie), in one query."""
        self.env.flush_all()
        self.env.cr.execute(SQL(
            "SELECT DISTINCT ON (project_id) id FROM cmc_evm_run WHERE state = 'done' %s ORDER BY project_id, status_date DESC, id DESC",
            SQL("AND project_id IN %s", tuple(project_ids)) if project_ids else SQL(),
        ))
        return [row[0] for row in self.env.cr.fetchall()]

    @api.constrains("baseline_id", "project_id")
    def _check_baseline(self):
        for run in self:
            if run.baseline_id.version_type != "baseline" or run.baseline_id.project_id != run.project_id:
                raise ValidationError(self.env._("The baseline must be a baseline version of the job of the report."))

    def _cmc_reset_values(self):
        return dict.fromkeys((*MONEY_FIELDS, *INDEX_FIELDS, "bac", "pv", "ev", "ac", "out_of_control_count"), 0) | {"rule_of_seven": False}

    # ---- engine ---------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        baseline, job_run = self.baseline_id, self.job_run_id
        sheet = self._cmc_check_sources()
        self._cmc_record_usage(baseline)
        self._cmc_record_usage(job_run)
        # why sudo: the engine reads the plan and the tasks of the run company and writes the result rows (read-only for users)
        engine = self.sudo()
        currency = self.company_id.currency_id
        rows = engine.env["cmc.evm.baseline.line"]._read_group([("version_id", "=", baseline.id)], ["task_id", "date:day"], ["planned_value:sum"])
        bac_by_task, pv_by_task, pv_by_month = defaultdict(float), defaultdict(float), defaultdict(float)
        status_month = cmc_utils.month_start(self.status_date)
        for task, month, value in rows:
            bac_by_task[task.id] += value
            pv_by_month[month] += value
            if month < status_month:
                pv_by_task[task.id] += value
            elif month == status_month:  # only the days up to the status date
                pv_by_task[task.id] += currency.round(cmc_utils.prorate(value, (month, cmc_utils.month_end(month)), (month, self.status_date)))
        progress = self._cmc_progress_at_status_date(engine, bac_by_task)
        ev_by_task = {task: currency.round(bac * progress[task] / 100.0) for task, bac in bac_by_task.items()}
        pv, ev = sum(pv_by_task.values()), sum(ev_by_task.values())
        ac = sheet.prime_cost if baseline.evm_cost_basis == "direct" else sheet.job_cost
        engine.env["cmc.evm.task.line"].create([
            {"run_id": self.id, "task_id": task, "bac": bac, "percent_complete": progress[task], "pv": pv_by_task[task],
             "ev": ev_by_task[task], "sv": ev_by_task[task] - pv_by_task[task]}
            for task, bac in bac_by_task.items()
        ])
        breaches, cvs = self._cmc_create_curve(engine, pv_by_month, ev, ac)
        indices = cmc_utils.evm_indices(baseline.bac, pv, ev, ac)
        self.write({
            "bac": baseline.bac, "pv": pv, "ev": ev, "ac": ac,
            **{key: currency.round(indices[key] or 0.0) for key in MONEY_FIELDS},
            **{key: indices[key] or 0.0 for key in INDEX_FIELDS},
            "rule_of_seven": cmc_utils.rule_of_seven(cvs), "out_of_control_count": len(breaches),
        })

    def _cmc_progress_at_status_date(self, engine, task_ids):
        """{task id: progress %} on the status date, from the tracked history (two queries, whatever its size):
        the last value tracked before the end of that day, else the value before the first later change, else the current one."""
        tasks = engine.env["project.task"].browse(task_ids)
        progress = dict(zip(tasks.ids, tasks.mapped("cmc_progress"), strict=True))
        if not progress:
            return progress
        engine.env.flush_all()
        field = engine.env["ir.model.fields"]._get("project.task", "cmc_progress")
        cutoff = datetime.combine(self.status_date + timedelta(days=1), datetime.min.time())
        # why DISTINCT ON: one row per task is read, never the history; the earlier-value pass comes first, the later one overrides it
        queries = (
            """SELECT DISTINCT ON (m.res_id) m.res_id, t.old_value_float FROM mail_tracking_value t JOIN mail_message m ON m.id = t.mail_message_id
                WHERE t.field_id = %s AND m.model = 'project.task' AND m.res_id IN %s AND m.date >= %s ORDER BY m.res_id, m.date, t.id""",
            """SELECT DISTINCT ON (m.res_id) m.res_id, t.new_value_float FROM mail_tracking_value t JOIN mail_message m ON m.id = t.mail_message_id
                WHERE t.field_id = %s AND m.model = 'project.task' AND m.res_id IN %s AND m.date < %s ORDER BY m.res_id, m.date DESC, t.id DESC""",
        )
        for query in queries:
            engine.env.cr.execute(SQL(query, field.id, tuple(progress), cutoff))
            progress.update(engine.env.cr.fetchall())
        return progress

    def _cmc_check_sources(self):
        """The job sheet of the project when the sources can be measured, else UserError."""
        if self.baseline_id.state != "done":
            raise UserError(self.env._("%s is not approved: measure against an approved baseline.", self.baseline_id.display_name))
        job_run = self.job_run_id
        if job_run.state != "done" or job_run.date_to != self.status_date:
            raise UserError(self.env._("The job cost run must be computed and end on the status date."))
        sheet = self.env["cmc.job.sheet"].search([("run_id", "=", job_run.id), ("project_id", "=", self.project_id.id)], limit=1)
        if not sheet:
            raise UserError(self.env._("%(run)s holds no cost sheet of %(job)s.", run=job_run.display_name, job=self.project_id.display_name))
        return sheet

    def _cmc_create_curve(self, engine, pv_by_month, ev, ac):
        """One row per month: cumulative PV/EV/AC (earlier months from the earlier reports) and monthly variance.
        Returns (out of control indexes, monthly variances up to the status month)."""
        currency = self.company_id.currency_id
        status_month = cmc_utils.month_start(self.status_date)
        # earlier computed reports of the same baseline: the latest of each month is its closing figure
        lineage = self.baseline_id._cmc_revisions().ids
        history = {
            cmc_utils.month_start(past.status_date): (past.ev, past.ac)
            for past in engine.search_fetch([
                ("state", "=", "done"), ("baseline_id", "in", lineage), ("project_id", "=", self.project_id.id),
                ("status_date", "<", status_month),
            ], ["status_date", "ev", "ac"], order="status_date, id")
        }
        months = cmc_utils.month_range(self.baseline_id.date_from, max(self.baseline_id.date_to, self.status_date))
        vals, cvs = [], []
        pv_cum = ev_cum = ac_cum = 0.0
        for month in months:
            forecast = month > status_month
            pv_cum += pv_by_month.get(month, 0.0)
            prev_ev, prev_ac = ev_cum, ac_cum
            if forecast:
                ev_cum = ac_cum = 0.0
            elif month == status_month:
                ev_cum, ac_cum = ev, ac
            elif month in history:
                ev_cum, ac_cum = history[month]
            month_ev, month_ac = (0.0, 0.0) if forecast else (ev_cum - prev_ev, ac_cum - prev_ac)
            cv = currency.round(month_ev - month_ac)
            if not forecast:
                cvs.append(cv)
            vals.append({
                "run_id": self.id, "date": month, "pv": pv_by_month.get(month, 0.0), "pv_cumulative": pv_cum,
                "ev": month_ev, "ac": month_ac, "cv": cv, "is_forecast": forecast, "out_of_control": False,
                # why omitted on a forecast: NULL, not 0, so a line chart stops at the status month
                **({} if forecast else {"ev_cumulative": ev_cum, "ac_cumulative": ac_cum}),
            })
        limit = self.control_limit
        breaches = cmc_utils.control_breaches(cvs, -limit, limit) if limit > 0 else []
        for index in breaches:
            vals[index]["out_of_control"] = True
        engine.env["cmc.evm.curve"].create(vals)
        return breaches, cvs


class CmcEvmTaskLine(models.Model):
    _name = "cmc.evm.task.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "EVM Task Line"
    _order = "run_id, task_id"

    run_id = fields.Many2one("cmc.evm.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    task_id = fields.Many2one("project.task", required=True, ondelete="restrict")
    bac = fields.Monetary(string="BAC")
    percent_complete = fields.Float()
    pv = fields.Monetary(string="PV")
    ev = fields.Monetary(string="EV")
    sv = fields.Monetary(string="SV")


class CmcEvmCurve(models.Model):
    _name = "cmc.evm.curve"
    _inherit = ["cmc.run.result.mixin"]
    _description = "EVM Curve"
    _order = "run_id, date"

    run_id = fields.Many2one("cmc.evm.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    date = fields.Date(required=True, help="First day of the month.")
    pv = fields.Monetary(string="PV")
    ev = fields.Monetary(string="EV")
    ac = fields.Monetary(string="AC")
    cv = fields.Monetary(string="CV")
    pv_cumulative = fields.Monetary(string="PV (cumulative)", aggregator="max")
    ev_cumulative = fields.Monetary(string="EV (cumulative)", aggregator="max")
    ac_cumulative = fields.Monetary(string="AC (cumulative)", aggregator="max")
    is_forecast = fields.Boolean()
    out_of_control = fields.Boolean()
