from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import format_date

from .cmc_quality_check import CMC_QC_ACTION
from .cmc_run_mixin import CMC_RUN_STATE
from .cmc_utils import month_end, month_start

# why: close/reopen are the only way to move a period between states. An object() cannot
# travel over RPC, so a plain write cannot forge a closed (or reopened) month.
CMC_PERIOD_ACTION = object()
PERIOD_STATE_FIELDS = {"state", "closed_by_id", "closed_on", "check_summary"}
PERIOD_KEY_FIELDS = {"date", "version_id", "company_id"}


class CmcOperational:
    """Context ``cmc_operational``: core or a bridge is writing for a document. It never allows writing a closed line."""

    def __init__(self):
        # why: core books one move at a time; the closed months of the Actual are read once per operation
        self.closed = {}

    @classmethod
    def of(cls, records):
        # why isinstance: the context travels over RPC, an instance cannot
        value = records.env.context.get("cmc_operational")
        return value if isinstance(value, cls) else None

    @classmethod
    def on(cls, records):
        return records if cls.of(records) else records.with_context(cmc_operational=cls())


class CmcControlPeriod(models.Model):
    """A calendar month of a version (empty = the Actual): once closed it freezes its data (DL-006/007).
    A month without a record is open."""

    _name = "cmc.control.period"
    _description = "Control Period"
    _order = "date desc, id desc"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    version_id = fields.Many2one(
        "cmc.plan.version", string="Plan Version", check_company=True, ondelete="cascade", index=True,
        help="Empty = the Actual (Consuntivo).",
    )
    date = fields.Date(required=True, index=True, help="First day of the month.")
    name = fields.Char(compute="_compute_name")
    state = fields.Selection(
        selection=[("open", "Open"), ("closed", "Closed")], default="open", required=True, readonly=True, copy=False,
    )
    closed_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    closed_on = fields.Datetime(readonly=True, copy=False)
    log_ids = fields.One2many("cmc.control.period.log", "period_id", string="History", readonly=True)
    quality_result_ids = fields.One2many("cmc.quality.check.result", "period_id", string="Quality Checks", readonly=True)
    check_summary = fields.Text(readonly=True, copy=False, help="The checks not passed as they stood when the period was closed.")

    _period_uniq = models.UniqueIndex("(company_id, COALESCE(version_id, 0), date)")

    @api.depends("date", "version_id.name")
    def _compute_name(self):
        for period in self:
            month = format_date(self.env, period.date, date_format="MMMM y") if period.date else ""
            period.name = "%s — %s" % (month, period.version_id.name or self.env._("Actual"))

    # ---- CRUD -----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_state_write(*vals_list)
        return super().create([self._cmc_month_vals(vals) for vals in vals_list])

    def write(self, vals):
        self._cmc_check_state_write(vals)
        if PERIOD_KEY_FIELDS & vals.keys() and self.filtered(lambda p: p.state == "closed"):
            raise UserError(self.env._("A closed period keeps its month, version and company: reopen it first."))
        return super().write(self._cmc_month_vals(vals))

    @api.model
    def _cmc_month_vals(self, vals):
        if vals.get("date"):
            vals = {**vals, "date": month_start(fields.Date.to_date(vals["date"]))}
        return vals

    @api.model
    def _cmc_check_state_write(self, *vals_list):
        if self.env.context.get("cmc_period_action") is not CMC_PERIOD_ACTION and any(
            PERIOD_STATE_FIELDS & vals.keys() for vals in vals_list
        ):
            raise UserError(self.env._("Use Close or Reopen to change the state of a period."))

    # ---- actions --------------------------------------------------------

    def _cmc_check_manager(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager closes or reopens a control period."))

    def _cmc_log(self, action, reason=False):
        # why sudo: the history is append-only, nobody writes it by hand (read-only ACL)
        self.env["cmc.control.period.log"].sudo().create([
            {"period_id": period.id, "action": action, "user_id": self.env.uid, "reason": reason} for period in self
        ])

    def action_close(self):
        self._cmc_check_manager()
        # one at a time, by date: the hook of the next month sees the previous one closed
        for period in self.filtered(lambda p: p.state == "open").sorted("date"):
            summary = False
            if not period.version_id:
                summary = period._cmc_close_gate()
                period._cmc_before_close()
            period.with_context(cmc_period_action=CMC_PERIOD_ACTION).write({
                "state": "closed", "closed_by_id": self.env.uid, "closed_on": fields.Datetime.now(), "check_summary": summary,
            })
            period._cmc_log("close")
        self._cmc_sync_closed_count()
        return True

    def _cmc_before_close(self):
        """Hook: what the modules that own the data do after the checks passed and before the state changes."""
        self._cmc_review_model()

    def _cmc_review_model(self):
        """AC-12: ask for a review of the model when the headcount of a center moved beyond the threshold since the last review.
        It never blocks the close."""
        self.ensure_one()
        company, headcount = self.company_id, self.env.ref("cmc_base.cmc_driver_headcount", raise_if_not_found=False)
        if not (company.cmc_model_review_date and headcount):
            return
        base_month = month_start(company.cmc_model_review_date)
        if base_month == self.date:
            return
        rows = self.env["cmc.measure.quantity"]._read_group(
            Domain("company_id", "=", company.id) & Domain("version_id", "=", False) & Domain("driver_id", "=", headcount.id)
            & Domain("date", "in", [base_month, self.date]),
            ["center_id", "date:month"], ["quantity:sum"],
        )
        quantities = {(center, fields.Date.to_date(month)): quantity for center, month, quantity in rows}
        changes = {
            center: abs(quantity - quantities[(center, base_month)]) / quantities[(center, base_month)] * 100
            for (center, month), quantity in quantities.items() if month == self.date and quantities.get((center, base_month))
        }
        headcount._cmc_schedule_reminders([
            (headcount, self.env.user, self.env._(
                "Review the model: the headcount of %(center)s changed by %(percent)s%% since the last review",
                center=center.code or center.name, percent=round(percent),
            ), fields.Date.context_today(self))
            for center, percent in changes.items() if percent > company.cmc_model_review_threshold
        ])

    def _cmc_evaluate_checks(self):
        """Evaluate the checks of the Actual period and store the results; returns them."""
        self.ensure_one()
        # why sudo: the checks read the data of the company whoever runs them; the access is gated by the callers
        period = self.sudo()
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(period.company_id)
        Result = self.env["cmc.quality.check.result"].sudo().with_context(cmc_qc_action=CMC_QC_ACTION)
        period.quality_result_ids.with_context(cmc_qc_action=CMC_QC_ACTION).unlink()
        return Result.create(Check._cmc_evaluate(period))

    def _cmc_close_gate(self):
        """DL-105: the one gate of the close. Returns the summary of the checks not passed."""
        results = self._cmc_evaluate_checks()
        blocking = results.filtered(lambda r: r.state == "blocking")
        if blocking:
            raise UserError(self.env._(
                "The period cannot be closed: %(count)s blocking check(s) not passed (%(checks)s)",
                count=len(blocking), checks="; ".join("%s: %s" % (r.code, r.message) for r in blocking),
            ))
        return "\n".join("%s: %s" % (r.code, r.message) for r in results if r.state in ("warning", "blocking")) or False

    def action_cmc_run_quality_checks(self):
        if not self.env.su and not (self.env.user.has_group("cmc_base.group_cmc_user") and self.company_id <= self.env.companies):
            raise AccessError(self.env._("You are not allowed to run the quality checks of this company."))
        for period in self:
            if period.state == "closed":
                raise UserError(self.env._("The results of a closed period are frozen: reopen it to evaluate the checks again."))
            if period.version_id:
                raise UserError(self.env._("Only the Actual is evaluated: a plan version has no quality checks."))
            period._cmc_evaluate_checks()
        return True

    def action_reopen(self, reason):
        self._cmc_check_manager()
        if not reason or not reason.strip():
            raise UserError(self.env._("Give the reason for reopening the period."))
        closed = self.filtered(lambda p: p.state == "closed")
        closed.with_context(cmc_period_action=CMC_PERIOD_ACTION).write(
            {"state": "open", "closed_by_id": False, "closed_on": False}
        )
        closed._cmc_log("reopen", reason.strip())
        closed._cmc_flag_confirmed_runs(reason.strip())
        self._cmc_sync_closed_count()
        return True

    @api.model
    def _cmc_sync_closed_count(self):
        counts = {company.id: count for company, count in self.sudo()._read_group([("state", "=", "closed")], ["company_id"], ["__count"])}
        for company in self.env["res.company"].sudo().search([]):
            if company.cmc_closed_period_count != counts.get(company.id, 0):
                company.cmc_closed_period_count = counts.get(company.id, 0)

    def _cmc_flag_confirmed_runs(self, reason):
        """Warn the confirmed runs that touch a reopened month: their inputs may change from now on."""
        Register = self.env["cmc.run.register"].with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        note = self.env._(
            "Period reopened on %(date)s by %(user)s: %(reason)s",
            date=format_date(self.env, fields.Date.context_today(self)), user=self.env.user.name, reason=reason,
        )
        for period in self:
            Register.search([
                ("state", "=", "confirmed"), ("company_id", "=", period.company_id.id),
                ("version_id", "=", period.version_id.id), ("date_from", "<=", month_end(period.date)),
                ("date_to", ">=", period.date),
            ]).write({"reopen_note": note})

    @api.model
    def action_generate_year(self, *years):
        """Create the missing months of each year and say how many were created (the list alone gave no
        feedback when every month already existed)."""
        self.env["cmc.control.period"]._cmc_check_manager()
        created = self.browse()
        for year in years:
            created |= self._cmc_generate_periods(self.env.company, int(year))
        message = (
            self.env._("%(count)s months created.", count=len(created)) if created
            else self.env._("Every month already has its period: nothing to create.")
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": message, "type": "success" if created else "info", "next": {"type": "ir.actions.client", "tag": "soft_reload"}},
        }

    # ---- API used by the guards ----------------------------------------

    @api.model
    def _cmc_closed_keys(self, triples):
        """The subset of (company id, version id or False, month) triples that are closed: ONE query."""
        triples = {(company, version or False, month_start(day)) for company, version, day in triples if company and day}
        if not triples:
            return set()
        # why: the guards sit on every analytic line write; the count lives on the company, already in the
        # cache when a line is written, so a company with nothing closed (the usual case) costs no query
        companies = self.env["res.company"].sudo().browse({company for company, _v, _m in triples})
        triples = {key for key in triples if companies.browse(key[0]).cmc_closed_period_count}
        if not triples:
            return set()
        operation = CmcOperational.of(self)
        if operation and not any(version for _company, version, _month in triples):
            return {key for key in triples if key[2] in self._cmc_operation_months(operation, key[0])}
        months = [month for _company, _version, month in triples]
        # why sudo: the guard protects the data of every user, whoever the periods are visible to
        periods = self.sudo().search_fetch(
            Domain("state", "=", "closed")
            & Domain("company_id", "in", list({company for company, _v, _m in triples}))
            & Domain("version_id", "in", list({version for _c, version, _m in triples}))
            & Domain("date", ">=", min(months)) & Domain("date", "<=", max(months)),
            ["company_id", "version_id", "date"],
        )
        return {(p.company_id.id, p.version_id.id or False, p.date) for p in periods} & triples

    @api.model
    def _cmc_operation_months(self, operation, company_id):
        """The closed months of the Actual of a company, read once per operation."""
        if company_id not in operation.closed:
            # why sudo: as above
            operation.closed[company_id] = set(self.sudo().search_fetch(
                [("state", "=", "closed"), ("company_id", "=", company_id), ("version_id", "=", False)], ["date"],
            ).mapped("date"))
        return operation.closed[company_id]

    @api.model
    def _cmc_is_closed(self, company, day, version=False):
        version = version or self.env["cmc.plan.version"]
        return bool(self._cmc_closed_keys([(company.id, version.id, day)]))

    @api.model
    def _cmc_closed_months(self, company, date_from, date_to, version=False):
        version = version or self.env["cmc.plan.version"]
        return self.sudo().search([
            ("state", "=", "closed"), ("company_id", "=", company.id), ("version_id", "=", version.id or False),
            ("date", ">=", month_start(date_from)), ("date", "<=", date_to),
        ])

    @api.model
    def _cmc_first_open_date(self, company, day, version=False):
        version = version or self.env["cmc.plan.version"]
        month = month_start(day)
        operation = CmcOperational.of(self)
        if operation and not version:
            closed = self._cmc_operation_months(operation, company.id)
        else:
            closed = set(self._cmc_closed_months(company, month, date(9999, 12, 31), version).mapped("date"))
        while month in closed:
            month += relativedelta(months=1)
        return month

    @api.model
    def _cmc_check_open(self, company, dates, version=False, recompute=False):
        version = version or self.env["cmc.plan.version"]
        self._cmc_check_open_many([(company.id, version.id, day) for day in dates], recompute=recompute)

    @api.model
    def _cmc_check_open_many(self, triples, recompute=False):
        """UserError on the first closed (company id, version id, date) of `triples`."""
        closed = self._cmc_closed_keys(triples)
        if not closed:
            return
        _company, version_id, month = min(closed, key=lambda key: key[2])
        version = self.env["cmc.plan.version"].sudo().browse(version_id)
        args = {
            "month": format_date(self.env, month, date_format="MMMM y"),
            "version": version.name or self.env._("Actual"),
        }
        # RN-004/RN-006: production, warehouse and accounting users hit the guard too, through core code that runs
        # in sudo, so env.su says nothing about who is acting: env.user is still the real user (only the true
        # superuser, from a shell or a script, reads "reopen it")
        if not self.env.user._is_superuser() and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise UserError(self.env._(
                "The period of %(month)s is closed for version %(version)s: ask a Controlling Manager to reopen it.", **args
            ))
        raise UserError(
            self.env._("The period of %(month)s is closed for version %(version)s: reopen it to recompute.", **args)
            if recompute
            else self.env._("The period of %(month)s is closed for version %(version)s: reopen it to change its data.", **args)
        )

    @api.model
    def _cmc_generate_periods(self, company, year, version=False):
        """Create the months of `year` that have no period yet (idempotent)."""
        version = version or self.env["cmc.plan.version"]
        Period = self.sudo()
        existing = set(Period.search([
            ("company_id", "=", company.id), ("version_id", "=", version.id or False),
            ("date", ">=", date(year, 1, 1)), ("date", "<=", date(year, 12, 31)),
        ]).mapped("date"))
        return Period.create([
            {"company_id": company.id, "version_id": version.id or False, "date": date(year, month, 1)}
            for month in range(1, 13)
            if date(year, month, 1) not in existing
        ])

    @api.model
    def _cmc_generate_default_periods(self):
        """Current and next year of the Actual, for every company (install and update: idempotent)."""
        self._cmc_sync_closed_count()
        year = fields.Date.today().year
        for company in self.env["res.company"].sudo().search([]):
            for target in (year, year + 1):
                self._cmc_generate_periods(company, target)


class CmcControlPeriodLog(models.Model):
    _name = "cmc.control.period.log"
    _description = "Control Period History"
    _order = "date desc, id desc"

    period_id = fields.Many2one("cmc.control.period", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="period_id.company_id", store=True, index=True)
    action = fields.Selection(selection=[("close", "Closed"), ("reopen", "Reopened")], required=True)
    user_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user)
    date = fields.Datetime(required=True, default=fields.Datetime.now)
    reason = fields.Text()


class CmcControlPeriodReopenWizard(models.TransientModel):
    _name = "cmc.control.period.reopen.wizard"
    _description = "Reopen Control Periods"

    period_ids = fields.Many2many(
        "cmc.control.period", string="Periods",
        default=lambda self: [Command.set(self.env.context.get("active_ids") or [])],
    )
    reason = fields.Text(required=True)

    def action_reopen(self):
        self.ensure_one()
        self.period_ids.action_reopen(self.reason)
        return {"type": "ir.actions.act_window_close"}
