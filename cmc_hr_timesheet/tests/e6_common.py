"""Shared fixture of the lot E6 tests (FS-0107 completion and QC-09; contract docs/plans/2026-12-21-lotto-E6-contract.md).

A dedicated company «E6 <label>» in EUR (no demo data in the figures), October 2026: the centre MON (code ``MON``), the jobs
C-101 and C-102 (usage ``job``), an internal project of MON, a working calendar of 168 hours in October 2026 (Monday-Friday
8-12 / 13-17, UTC, with the public holiday of Friday 02/10: 21 days x 8 h), the payroll of MON (45.000,00, nature of class
Personnel) and three real users: the Controller (``group_cmc_manager``), the Analyst (``group_cmc_user``) and an internal
user without any CdG group. The hours are logged through ``account.analytic.line.create`` (hr_timesheet values them at the
employee hourly cost: the real producer of the amounts). The mixin is a plain class (no test methods).
"""

from datetime import date, datetime

from odoo.tests.common import new_test_user

OCT, OCT_END = date(2026, 10, 1), date(2026, 10, 31)
NOV, NOV_END = date(2026, 11, 1), date(2026, 11, 30)
HOURLY_COST = 32.0
# working days of October 2026 without the holiday of 02/10 (Thursday 01/10 first): the days the hours are logged on
OCT_DAYS = [day for day in (date(2026, 10, n) for n in range(1, 32)) if day.weekday() < 5 and day != date(2026, 10, 2)]


class E6Mixin:
    @classmethod
    def _e6_setup(cls, label):
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.company = cls.env["res.company"].create({"name": "E6 %s" % label, "currency_id": eur.id})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, lang="en_US"))
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        tag = label.lower()
        common = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.manager = new_test_user(
            cls.env, login="e6_%s_controller" % tag, name="E6 %s Controller" % label,
            groups="base.group_user,cmc_base.group_cmc_manager", **common,
        )
        cls.analyst = new_test_user(
            cls.env, login="e6_%s_analyst" % tag, name="E6 %s Analyst" % label,
            groups="base.group_user,cmc_base.group_cmc_user", **common,
        )
        cls.outsider = new_test_user(cls.env, login="e6_%s_outsider" % tag, name="E6 %s outsider" % label, groups="base.group_user", **common)
        Element = cls.env["cmc.cost.element"]
        cls.personnel = Element.create({
            "name": "E6 %s Personale" % label, "code": "E6P%s" % label[:6].upper(), "company_id": cls.company.id,
            "cmc_economic_class": "personnel",
        })
        cls.services = Element.create({
            "name": "E6 %s Servizi" % label, "code": "E6S%s" % label[:6].upper(), "company_id": cls.company.id,
            "cmc_economic_class": "services",
        })
        Account = cls.env["account.analytic.account"]
        cls.mon = Account.create({
            "name": "Montaggio", "code": "MON", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id,
        })
        cls.acc_c101 = Account.create({"name": "C-101 E6 %s" % label, "plan_id": cls.plan.id, "company_id": cls.company.id})
        cls.acc_c102 = Account.create({"name": "C-102 E6 %s" % label, "plan_id": cls.plan.id, "company_id": cls.company.id})
        Project = cls.env["project.project"]
        cls.c101 = Project.create({"name": "C-101", "account_id": cls.acc_c101.id, "company_id": cls.company.id, "cmc_timesheet_usage": "job"})
        cls.c102 = Project.create({"name": "C-102", "account_id": cls.acc_c102.id, "company_id": cls.company.id, "cmc_timesheet_usage": "job"})
        cls.internal = Project.create({
            "name": "MON attrezzaggi", "account_id": cls.mon.id, "company_id": cls.company.id, "cmc_timesheet_usage": "internal",
        })
        cls.calendar = cls._calendar("E6 %s 40h" % label)
        cls.company.cmc_labour_rate_mode = "employee"
        # FS-0107 §8.1: the payroll of MON from the general ledger, nature of class Personnel
        cls.payroll = cls.env["account.analytic.line"].create({
            "name": "Personale MON ottobre", "date": OCT_END, "company_id": cls.company.id, "amount": -45000.0,
            "account_id": cls.mon.id, "cmc_behavior": "fixed", "cmc_cost_element_id": cls.personnel.id,
        })

    @classmethod
    def _calendar(cls, name, holiday=date(2026, 10, 2)):
        """Monday-Friday 8-12 / 13-17 in UTC; one public holiday (a leave without resource) on `holiday`."""
        attendances = [
            (0, 0, {"name": "%s %s" % (period, day), "dayofweek": str(day), "hour_from": start, "hour_to": stop, "day_period": period})
            for day in range(5) for period, start, stop in (("morning", 8.0, 12.0), ("afternoon", 13.0, 17.0))
        ]
        calendar = cls.env["resource.calendar"].create({
            "name": name, "tz": "UTC", "company_id": cls.company.id, "attendance_ids": attendances,
        })
        if holiday:
            cls.env["resource.calendar.leaves"].create({
                "name": "Festa", "calendar_id": calendar.id, "resource_id": False,
                "date_from": datetime(holiday.year, holiday.month, holiday.day, 0, 0, 0),
                "date_to": datetime(holiday.year, holiday.month, holiday.day, 23, 59, 59),
            })
        return calendar

    @classmethod
    def _employee(cls, name, cost=HOURLY_COST, center=True, calendar=None, **vals):
        """calendar None = the 168-hour calendar of the fixture; False = no working calendar (fully flexible)."""
        calendar = cls.calendar if calendar is None else calendar
        employee = cls.env["hr.employee"].create({
            "name": name, "hourly_cost": cost, "company_id": cls.company.id, "tz": "UTC",
            "resource_calendar_id": calendar.id if calendar else False, **vals,
        })
        if center:
            employee.cmc_center_id = cls.mon if center is True else center
        return employee

    @classmethod
    def _log(cls, employee, project, hours, chunk=10.0, days=None, user=None):
        """`hours` of `employee` on `project` in October, in lines of at most `chunk` hours on the working days."""
        Line = cls.env["account.analytic.line"]
        if user:
            Line = Line.with_user(user)
        days = days or OCT_DAYS
        vals, left, index = [], hours, 0
        while left > 0:
            qty = min(chunk, left)
            vals.append({
                "name": "ore", "project_id": project.id, "employee_id": employee.id, "unit_amount": qty,
                "date": days[index % len(days)],
            })
            left -= qty
            index += 1
        return Line.create(vals)

    def _run(self, user=None, date_from=OCT, date_to=OCT_END):
        """The labour transfer of the month, created and computed by `user` (default the Analyst, FS-0107 §3)."""
        Transfer = self.env["cmc.labour.transfer"].with_user(user or self.analyst)
        run = Transfer.create({
            "name": "Manodopera da fogli ore", "company_id": self.company.id, "date_from": date_from, "date_to": date_to,
        })
        run.action_compute()
        return run.sudo()

    @staticmethod
    def _warnings(run):
        return (run.compute_warning or "").splitlines()

    @staticmethod
    def _mod(run, project):
        """Labour charged to the job (positive cost) by the run."""
        legs = run.posted_line_ids.filtered(lambda line: line.amount < 0 and line.cmc_cost_object_id.res_id == project.id)
        return -sum(legs.mapped("amount"))

    def _relief(self, run, center=None):
        return sum(run.posted_line_ids.filtered(lambda line: line.account_id == (center or self.mon)).mapped("amount"))

    def _period(self, month=OCT):
        Period = self.env["cmc.control.period"]
        found = Period.search([("company_id", "=", self.company.id), ("version_id", "=", False), ("date", "=", month)])
        return found or Period.create({"company_id": self.company.id, "date": month})

    def _close(self, month=OCT):
        period = self._period(month)
        period.with_user(self.manager).action_close()
        self.assertEqual(period.state, "closed", "precondition: %s closed" % month)
        return period

    def _qc09(self, month=OCT, user=None):
        period = self._period(month)
        period.with_user(user or self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-09")
        self.assertEqual(len(result), 1, "one result of QC-09")
        return result

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.env.cr.sql_log_count - before
