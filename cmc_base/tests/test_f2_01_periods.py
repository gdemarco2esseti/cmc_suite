"""FS-0105 RF-BAS-026 (DL-006/007/008) - control periods: close, reopen, and what a closed month freezes.

CONTRACT (docs/plans/2026-12-20-fase2-01-lotto-A.md §2.3)
- ``cmc.control.period``: company_id, version_id (empty = Actual), date (first of the month), state open/closed,
  closed_by_id, closed_on, log_ids (``cmc.control.period.log``: action close/reopen, user_id, date, reason).
  Unique (company, version, month). A month without a record is open.
- ``action_close()`` / ``action_reopen(reason)``: Controller only (AccessError); the reason is mandatory.
- ``_cmc_is_closed``, ``_cmc_closed_months``, ``_cmc_first_open_date``, ``_cmc_generate_periods`` (api.model).
- Guards: measures of the version, analytic lines of the Actual (write of cost fields / unlink / create without
  journal item), Compute / Reset of a run whose span touches a closed month (``cmc.plan.version`` exempt).
"""

from datetime import date

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .f2_01_common import DEC, NOV, NOV_DAY, OCT, OCT_DAY, SEP_DAY, F201Mixin

CLOSED_OCT_ACTUAL = r"The period of October 2026 is closed for version Actual"


@tagged("post_install", "-at_install")
class TestF201Periods(F201Mixin, TransactionCase):
    """RF-BAS-026: a closed month of a version freezes its data until the Controller reopens it."""

    @property
    def Period(self):
        # a property, not a class attribute: setUpClass must not need the model (red per test, not per class)
        return self.env["cmc.control.period"]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("Periods")
        cls.oct_cost = cls._f201_cost(1000.00, OCT_DAY)
        cls.nov_cost = cls._f201_cost(500.00, NOV_DAY)

    # ---- open / closed bookkeeping -------------------------------------------------

    def test_month_without_record_is_open(self):
        # DL-006: periods are lazy, a month nobody closed is open
        self.assertFalse(self.Period._cmc_is_closed(self.company, OCT_DAY))
        self.assertEqual(self.Period._cmc_first_open_date(self.company, date(2026, 10, 28)), OCT)

    def test_period_date_normalized_and_named(self):
        # RF-BAS-026: a period is a calendar month of a version
        period = self._f201_period(date(2026, 10, 17))
        self.assertRecordValues(period, [{"date": OCT, "state": "open", "version_id": False}])
        self.assertIn("2026", period.name)

    def test_period_unique_per_company_version_month(self):
        # RF-BAS-026: one record per (company, version, month)
        self._f201_period(OCT)
        with self.assertRaises(Exception) as caught, mute_logger("odoo.sql_db"):
            self._f201_period(date(2026, 10, 3))
            self.env.flush_all()
        self.assertIsInstance(caught.exception, (IntegrityError, ValidationError))

    def test_same_month_other_version_is_another_period(self):
        # RF-BAS-026: the Actual and a budget have their own periods
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        actual = self._f201_period(OCT)
        budget = self._f201_period(OCT, version=version)
        self.assertNotEqual(actual, budget)

    def test_generate_periods_creates_missing_months(self):
        # DL-006: «Generate periods» creates the twelve months of a year, idempotent
        self._f201_period(date(2027, 3, 1))
        self.Period._cmc_generate_periods(self.company, 2027)
        self.Period._cmc_generate_periods(self.company, 2027)
        periods = self.Period.search([
            ("company_id", "=", self.company.id), ("version_id", "=", False),
            ("date", ">=", date(2027, 1, 1)), ("date", "<=", date(2027, 12, 31)),
        ])
        self.assertEqual(sorted(periods.mapped("date")), [date(2027, month, 1) for month in range(1, 13)])
        self.assertEqual(set(periods.mapped("state")), {"open"})

    # ---- close / reopen ------------------------------------------------------------

    def test_close_by_controller_records_user_date_and_log(self):
        # AC-05: the period is closed with user and date, and the history says so
        period = self._f201_close(OCT)
        self.assertRecordValues(period, [{"state": "closed", "closed_by_id": self.manager.id}])
        self.assertTrue(period.closed_on)
        self.assertRecordValues(period.log_ids, [{"action": "close", "user_id": self.manager.id}])
        self.assertTrue(self.Period._cmc_is_closed(self.company, OCT_DAY))
        self.assertFalse(self.Period._cmc_is_closed(self.company, NOV_DAY))

    def test_close_refused_to_analyst(self):
        # DL-002 / RF-BAS-026: only the Controller closes a period
        period = self._f201_period(OCT)
        with self.assertRaises(AccessError):
            period.with_user(self.analyst).action_close()
        self.assertEqual(period.state, "open")

    def test_reopen_refused_to_analyst(self):
        # AC-07: the Analyst has no «Reopen»
        period = self._f201_close(OCT)
        with self.assertRaises(AccessError):
            period.with_user(self.analyst).action_reopen("Late invoice")
        self.assertEqual(period.state, "closed")

    def test_reopen_requires_reason(self):
        # RF-BAS-026: a reopening is always justified
        period = self._f201_close(OCT)
        for reason in ("", False):
            with self.assertRaisesRegex(UserError, "Give the reason for reopening the period"):
                period.with_user(self.manager).action_reopen(reason)
        self.assertEqual(period.state, "closed")

    def test_reopen_logs_user_and_reason(self):
        # AC-06: the history records user, date and reason of the reopening
        period = self._f201_close(OCT)
        period.with_user(self.manager).action_reopen("Fattura manutenzione tardiva")
        self.assertEqual(period.state, "open")
        self.assertRecordValues(
            period.log_ids.sorted("id"),
            [
                {"action": "close", "user_id": self.manager.id, "reason": False},
                {"action": "reopen", "user_id": self.manager.id, "reason": "Fattura manutenzione tardiva"},
            ],
        )
        self.assertTrue(all(period.log_ids.mapped("date")))
        self.assertFalse(self.Period._cmc_is_closed(self.company, OCT_DAY))

    def test_reopen_wizard_reopens_with_reason(self):
        # RF-BAS-026: the UI reopens through a wizard asking the reason
        period = self._f201_close(OCT)
        wizard = self.env["cmc.control.period.reopen.wizard"].with_user(self.manager).with_context(
            active_model="cmc.control.period", active_id=period.id, active_ids=period.ids
        ).create({"reason": "Late invoice"})
        wizard.action_reopen()
        self.assertEqual(period.state, "open")

    def test_closed_months_and_first_open_date(self):
        # DL-008: a late posting goes to the first open month after the closed ones
        oct_period = self._f201_close(OCT)
        nov_period = self._f201_close(NOV)
        self.assertEqual(
            self.Period._cmc_closed_months(self.company, date(2026, 9, 1), date(2026, 12, 31)), oct_period | nov_period
        )
        self.assertEqual(self.Period._cmc_first_open_date(self.company, date(2026, 10, 28)), DEC)
        self.assertEqual(self.Period._cmc_first_open_date(self.company, SEP_DAY), date(2026, 9, 1))

    def test_closing_other_company_does_not_freeze_this_one(self):
        # RF-BAS-031: periods are per company
        other = self.env["res.company"].create({"name": "F201 Periods other"})
        other_controller = new_test_user(
            self.env, login="f201_periods_other_controller", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=other.id, company_ids=[(6, 0, other.ids)],
        )
        self._f201_period(OCT, company=other).with_user(other_controller).action_close()
        self.assertTrue(self.Period._cmc_is_closed(other, OCT_DAY))
        self.assertFalse(self.Period._cmc_is_closed(self.company, OCT_DAY))
        self.oct_cost.amount = -1100.0
        self.assertEqual(self.oct_cost.amount, -1100.0)

    # ---- measures (AC-05) ------------------------------------------------------------

    def _measure(self, day, version=False, user=None, quantity=10.0):
        return self.env["cmc.measure.quantity"].with_user(user or self.analyst).create({
            "driver_id": self.driver.id, "date": day, "company_id": self.company.id,
            "version_id": version.id if version else False, "quantity": quantity, "note": "Floor plan",
        })

    def test_measure_of_closed_month_frozen(self):
        # AC-05: a manual measure of October is no longer editable once October is closed
        measure = self._measure(OCT)
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            measure.with_user(self.analyst).quantity = 12.0
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            measure.with_user(self.analyst).unlink()
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self._measure(OCT_DAY)
        self.assertEqual(measure.quantity, 10.0)

    def test_measure_cannot_move_into_closed_month(self):
        # DL-007: writing a November measure into a closed October is a change of October
        measure = self._measure(NOV)
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            measure.with_user(self.analyst).date = OCT

    def test_measure_of_open_month_still_editable(self):
        # DL-007: only the closed month is frozen
        self._f201_close(OCT)
        measure = self._measure(NOV)
        measure.with_user(self.analyst).quantity = 15.0
        self.assertEqual(measure.quantity, 15.0)

    def test_measure_of_budget_not_frozen_by_actual_period(self):
        # RF-BAS-026: each version has its own periods; closing the Actual does not freeze a draft budget
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        self._f201_close(OCT)
        measure = self._measure(OCT, version=version)
        measure.with_user(self.analyst).quantity = 20.0
        self.assertEqual(measure.quantity, 20.0)

    def test_measure_of_budget_frozen_by_its_period(self):
        # RF-BAS-026: closing October of the budget freezes the budget measures of October
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        measure = self._measure(OCT, version=version)
        self._f201_close(OCT, version=version)
        with self.assertRaisesRegex(UserError, r"The period of October 2026 is closed for version F201 Budget"):
            measure.with_user(self.analyst).quantity = 30.0

    # ---- analytic lines (DL-007/008) ---------------------------------------------------

    def test_analytic_line_cost_write_refused_in_closed_month(self):
        # DL-007: the cost of a closed month does not change
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self.oct_cost.amount = -1300.0
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self.oct_cost.cmc_behavior = "variable"
        self.assertEqual(self.oct_cost.amount, -1000.0)

    def test_analytic_line_description_still_editable_in_closed_month(self):
        # DL-007: only the cost fields are frozen, a label is not a figure
        self._f201_close(OCT)
        self.oct_cost.name = "F201 cost (renamed)"
        self.assertEqual(self.oct_cost.name, "F201 cost (renamed)")

    def test_analytic_line_unlink_refused_in_closed_month(self):
        # DL-007: a cost of a closed month cannot be deleted
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self.oct_cost.unlink()
        self.assertTrue(self.oct_cost.exists())

    def test_analytic_line_cannot_move_into_closed_month(self):
        # DL-007: dating a November cost into closed October changes October
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self.nov_cost.date = OCT_DAY

    def test_analytic_line_without_journal_item_refused_in_closed_month(self):
        # DL-008: a timesheet or hand line dated in a closed month is refused (only accounting moves forward)
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self._f201_cost(200.0, OCT_DAY)

    def test_analytic_line_in_open_month_untouched(self):
        # DL-008: nothing moves when the month is open
        self._f201_close(OCT)
        line = self._f201_cost(200.0, NOV_DAY)
        self.assertRecordValues(line, [{"date": NOV_DAY, "cmc_competence_date": False}])
        line.amount = -250.0
        self.assertEqual(line.amount, -250.0)

    def test_analytic_line_guard_cost_independent_of_batch_size(self):
        # Plan §6: the guard reads the closed periods once per batch, never once per line (fixture of volume)
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            self._f201_cost(1.0, OCT_DAY)
        vals = [
            {"name": "F201 volume %s" % i, "account_id": self.center.id, "amount": -10.0 - i,
             "date": SEP_DAY if i % 2 else NOV_DAY, "company_id": self.company.id, "cmc_behavior": "fixed"}
            for i in range(40)
        ]
        with self._f201_capture_queries() as queries:
            lines = self.env["account.analytic.line"].create(vals)
        create_hits = [q for q in queries if "cmc_control_period" in str(q)]
        self.assertLessEqual(len(create_hits), 2, "the period guard of create scales with the lines: %s queries" % len(create_hits))
        with self._f201_capture_queries() as queries:
            lines.write({"amount": -7.0})
        write_hits = [q for q in queries if "cmc_control_period" in str(q)]
        self.assertLessEqual(len(write_hits), 2, "the period guard of write scales with the lines: %s queries" % len(write_hits))

    # ---- runs (AC-14) ---------------------------------------------------------------------

    def test_compute_run_on_closed_period_refused(self):
        # AC-14: a new October run of the Actual cannot be computed while October is closed
        run = self._f201_closing(compute=False)
        self._f201_close(OCT)
        # DL-028 (RN-004): the analyst cannot reopen, so the message points to the Controller
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL + r": ask a Controlling Manager to reopen it"):
            run.with_user(self.analyst).action_compute()
        self.assertEqual(run.state, "draft")

    def test_compute_run_spanning_closed_month_refused(self):
        # DL-007 (d): a run whose span TOUCHES the closed month is frozen too
        run = self._f201_closing(compute=False, date_from=date(2026, 9, 1), date_to=date(2026, 12, 31))
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            run.with_user(self.analyst).action_compute()

    def test_reset_run_on_closed_period_refused(self):
        # DL-007 (d): a computed October run keeps its results while October is closed
        run = self._f201_closing()
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT_ACTUAL):
            run.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(run.state, "done")

    def test_compute_run_on_open_period_after_reopen(self):
        # RF-BAS-026: once reopened, October can be recomputed
        run = self._f201_closing(compute=False)
        period = self._f201_close(OCT)
        period.with_user(self.manager).action_reopen("Late invoice")
        run.with_user(self.analyst).action_compute()
        self.assertEqual(run.state, "done")

    def test_plan_version_approval_not_subject_to_periods(self):
        # Plan §2.3: approving a version is not a recompute of a period
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        self._f201_close(OCT)
        self._f201_close(OCT, version=version)
        version.with_user(self.manager).action_approve()
        self.assertEqual(version.state, "done")

    # ---- RN-003 / DL-023: a closed period keeps its month, version and company -----------------------------

    def _f201_budget(self):
        return self.env["cmc.plan.version"].create(
            {"name": "F201 Budget DL023", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )

    def _assert_still_closed_october(self, period):
        # the close is where it was: same month, same version, same company, same history
        period.invalidate_recordset()
        self.assertRecordValues(period, [{"date": OCT, "version_id": False, "company_id": self.company.id, "state": "closed"}])
        self.assertTrue(self.Period._cmc_is_closed(self.company, OCT_DAY))
        self.assertEqual(period.log_ids.mapped("action"), ["close"])

    def test_dl023_closed_period_date_write_refused(self):
        # DL-023 / RN-003: the Controller cannot move a closed October to another month by RPC (no history of it)
        period = self._f201_close(OCT)
        with self.assertRaises(UserError):
            period.with_user(self.manager).write({"date": date(2031, 10, 1)})
        self._assert_still_closed_october(period)

    def test_dl023_closed_period_version_write_refused(self):
        # DL-023: a closed month of the Actual cannot become a month of the budget
        period = self._f201_close(OCT)
        budget = self._f201_budget()
        with self.assertRaises(UserError):
            period.with_user(self.manager).write({"version_id": budget.id})
        self._assert_still_closed_october(period)
        self.assertFalse(self.Period._cmc_is_closed(self.company, OCT_DAY, version=budget))

    def test_dl023_closed_period_company_write_refused(self):
        # DL-023: a closed month cannot change company (the other company would inherit a close nobody made)
        other = self.env["res.company"].create({"name": "F201 DL023 other"})
        self.manager.sudo().company_ids = [(4, other.id)]
        period = self._f201_close(OCT)
        with self.assertRaises(UserError):
            period.with_user(self.manager).write({"company_id": other.id})
        self._assert_still_closed_october(period)
        self.assertFalse(self.Period._cmc_is_closed(other, OCT_DAY))

    def test_dl023_closed_period_refuses_also_in_sudo(self):
        # DL-023 + DL-016: the guard holds for the superuser too (engines write in sudo)
        period = self._f201_close(OCT)
        with self.assertRaises(UserError):
            period.sudo().write({"date": date(2031, 10, 1)})
        self._assert_still_closed_october(period)

    def test_dl023_reopened_period_can_change_month(self):
        # DL-023: after the reopening (logged, with reason) the month can be changed
        period = self._f201_close(OCT)
        period.with_user(self.manager).action_reopen("Wrong month")
        period.with_user(self.manager).write({"date": date(2031, 10, 1)})
        self.assertRecordValues(period, [{"date": date(2031, 10, 1), "state": "open"}])
        self.assertEqual(period.log_ids.sorted("id").mapped("action"), ["close", "reopen"])
        self.assertFalse(self.Period._cmc_is_closed(self.company, OCT_DAY))

    def test_dl023_open_period_free_to_change(self):
        # DL-023: only a CLOSED period is pinned; an open one is plain configuration
        period = self._f201_period(OCT)
        period.with_user(self.manager).write({"date": date(2026, 9, 3)})
        self.assertEqual(period.date, date(2026, 9, 1))
