"""DL-093 (ronin round 12, OBJECTION, the redesign holds): three guards inside the DL-090 delivery, no new mirror.

CONTRACT (docs/decisioni.md DL-093, with DL-028, DL-057 W4, DL-063, DL-083, DL-090, DL-091, DL-092)
- RN-031: when an exclusion covers a closed month, archiving it, removing its approval or setting it back to «proposed»
  is refused with the DL-028 message («The period of ... is closed for version Actual: ...»). The DL-028 guard now also
  covers ``active``, ``state`` and the approval fields. An exclusion that covers only open months is not concerned
  (DL-057 W4 unchanged).
- RN-032: the core distribution analytic lines are born at the reference date of the journal item, like the engine lines
  (DL-083): ``_prepare_analytic_lines`` goes through ``_cmc_reference_months`` for the date and the competence
  (``cmc_competence_date`` = the date of the journal item when the two differ).
- RN-033: the close of an Actual month is refused when AC-15 does not hold (difference != 0 to the cent). The message gives
  the accounts and the amounts and says what to do: reclassify the month, or correct the analytic line. DL-063 (queue
  threshold) keeps blocking the close as before.
- Migrations: 19.0.1.11.0 and 19.0.1.12.0 were never released; they fold into one 19.0.1.11.0 and the module goes back to
  19.0.1.11.0.
- Simplification: ``account.move.line._cmc_effective_months`` goes away, callers use ``_cmc_reference_months``.

Numbers: the fixtures of test_f2_01e_full_photograph (the November «mix»: 1,000.00 classified on 63.10, 1,500.00 queue on
66.99, 300.00 excluded «financial» on 71.01) and of test_f2_01d_reference_month («reopened»: bill B of 15/11 for 1,000.00
on 63.10 in the queue, November closed, B reposted at 1,500.00 so it lives in December, November reopened).
"""

import os
from datetime import date

from odoo.exceptions import UserError
from odoo.modules.module import get_manifest
from odoo.tests.common import tagged

from . import test_f2_01e_full_photograph as full
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, F201bCommon

NO_LIMIT = full.NO_LIMIT
OPEN, REOPENED = full.OPEN, full.REOPENED
DEC_END = full.DEC_END
# DL-028: the message of a closed month, for the Controller («reopen it ...») and for the Analyst («ask a Controlling Manager»)
CLOSED_NOV = r"The period of November 2026 is closed for version Actual"
MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@tagged("post_install", "-at_install")
class TestF201fCloseGuards(F201bCommon):
    """DL-093: RN-031 (exclusion of a closed month), RN-032 (distribution lines at the reference date), RN-033 (no close
    with an AC-15 difference), the migration fold and the removal of ``_cmc_effective_months``."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers reused from test_f2_01e_full_photograph / test_f2_01d_reference_month (their tests are not inherited) --

    _totals = full.TestF201eFullPhotograph._totals
    _gl_diff = full.TestF201eFullPhotograph._gl_diff
    _live_total = full.TestF201eFullPhotograph._live_total
    _assert_i3 = full.TestF201eFullPhotograph._assert_i3
    _photo = full.TestF201eFullPhotograph._photo
    _draft = full.TestF201eFullPhotograph._draft
    _cancel = full.TestF201eFullPhotograph._cancel
    _isolated = full.TestF201eFullPhotograph._isolated
    _month_figures = full.TestF201eFullPhotograph._month_figures
    _force = full.TestF201eFullPhotograph._force
    _exclude_from = full.TestF201eFullPhotograph._exclude_from
    _state = full.TestF201eFullPhotograph._state
    _row_sums = full.TestF201eFullPhotograph._row_sums
    _assert_photo_in_balance = full.TestF201eFullPhotograph._assert_photo_in_balance
    _mix = full.TestF201eFullPhotograph._mix

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _closed_mix(self):
        """The November mix, October and November closed; the approved exclusion of 71.01 (from 01/01) covers both."""
        self._mix()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=NO_LIMIT)
        self.assertEqual(november.state, "closed", "precondition")
        exclusion = self.env["cmc.account.mapping"].sudo().search([
            ("company_id", "=", self.company.id), ("account_id", "=", self.acc_interest.id),
        ])
        self.assertEqual(len(exclusion), 1, "precondition: one exclusion of 71.01")
        self.assertTrue(exclusion.approved and exclusion.state == "confirmed" and exclusion.active, "precondition")
        return november, exclusion

    def _distribution_line(self, bill, account):
        lines = self._analytic(bill, account).filtered(lambda line: line.cmc_origin in ("distribution", "excluded"))
        self.assertEqual(len(lines), 1, "precondition: one distribution line")
        return lines

    def _hand_difference(self):
        """RN-029 fixture in open November: bill E of 22/11 for 400.00 on 63.10 distributed 100% on MON; its distribution
        line changed by hand to 300.00: a real AC-15 difference of 100.00 on 63.10."""
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 400.00, day=date(2026, 11, 22), distribution=[(self.mon, 100.0)])
        line = self._distribution_line(bill, self.acc_consulting)
        line.write({"amount": -300.00})
        self.assertEqual(self._month_figures(NOV), (400.00, 300.00, 0.00, 0.00, 100.00), "precondition: a difference of 100.00")
        return bill, line

    # ---- 1. RN-031: an exclusion covering a closed month ---------------------------------------------------------------

    def test_dl093_rn031_closed_exclusion_changes_refused_controller(self):
        # DL-093 / RN-031: the Controller archives, un-approves or sets back to «proposed» the exclusion of 71.01 that covers
        # closed October and November: refused with the DL-028 message (today: allowed, December reads -300 excluded and a
        # difference of 300.00); the exclusion and every month stay as they were
        _november, exclusion = self._closed_mix()
        november = self._month_figures(NOV)
        actions = {
            "archive": lambda rec: rec.action_archive(),
            "un-approve": lambda rec: rec.write({"approved": False}),
            "proposed": lambda rec: rec.write({"state": "proposed"}),
        }
        for name, action in actions.items():
            with self.subTest(action=name), self._isolated():
                with self.assertRaisesRegex(UserError, CLOSED_NOV.replace("November", "(October|November)")):
                    action(exclusion.with_user(self.controller))
                self.assertRecordValues(exclusion, [{"active": True, "approved": True, "state": "confirmed"}])
                self.assertEqual(self._month_figures(NOV), november, "I1: closed November")
                self.assertEqual(self._month_figures(DEC)[4], 0.00, "I2: December in balance")

    def test_dl093_rn031_closed_exclusion_changes_refused_analyst(self):
        # DL-093 / RN-031: the Analyst (who can write mappings, ronin q.py: archive ALLOWED) archives or sets back to
        # «proposed» the exclusion covering closed months: refused (DL-028, the Analyst's wording «ask a Controlling
        # Manager»); removing the approval is refused to him anyway (DL-057, AccessError is a UserError)
        _november, exclusion = self._closed_mix()
        november = self._month_figures(NOV)
        actions = {
            "archive": (lambda rec: rec.action_archive(), "ask a Controlling Manager"),
            "proposed": (lambda rec: rec.write({"state": "proposed"}), "ask a Controlling Manager"),
            "un-approve": (lambda rec: rec.write({"approved": False}), ""),
        }
        for name, (action, wording) in actions.items():
            with self.subTest(action=name), self._isolated():
                with self.assertRaisesRegex(UserError, wording):
                    action(exclusion.with_user(self.analyst))
                self.assertRecordValues(exclusion, [{"active": True, "approved": True, "state": "confirmed"}])
                self.assertEqual(self._month_figures(NOV), november, "I1: closed November")
                self.assertEqual(self._month_figures(DEC)[4], 0.00, "I2: December in balance")

    def test_dl093_rn031_open_months_exclusion_unchanged(self):
        # DL-093 / RN-031 + DL-057 W4: an approved exclusion that covers only open months (66.99 from 01/12, November
        # closed) can still be archived, un-approved and set back to «proposed» by the Controller, archived and set back to
        # «proposed» by the Analyst; the Analyst moving its end still drops the approval (W4)
        self._closed_mix()
        exclusion = self._map(self.acc_other, reason="extraordinary", date_from=DEC)
        self.assertTrue(exclusion.approved, "precondition")
        cases = {
            ("controller", "archive"): (self.controller, lambda rec: rec.action_archive(), {"active": False}),
            ("controller", "un-approve"): (self.controller, lambda rec: rec.write({"approved": False}), {"approved": False}),
            ("controller", "proposed"): (self.controller, lambda rec: rec.write({"state": "proposed"}), {"state": "proposed"}),
            ("analyst", "archive"): (self.analyst, lambda rec: rec.action_archive(), {"active": False}),
            ("analyst", "proposed"): (self.analyst, lambda rec: rec.write({"state": "proposed"}), {"state": "proposed"}),
            ("analyst", "end date (W4)"): (self.analyst, lambda rec: rec.write({"date_to": DEC_END}), {"approved": False}),
        }
        for (who, name), (user, action, expected) in cases.items():
            with self.subTest(user=who, action=name), self._isolated():
                action(exclusion.with_user(user))
                self.assertRecordValues(exclusion.with_context(active_test=False), [expected])

    # ---- 2. RN-032: distribution analytic lines at the reference date --------------------------------------------------

    def test_dl093_rn032_distribution_in_reopened_month_born_at_reference_date(self):
        # DL-093 / RN-032 (ronin p.py test_e): reopened November, B (1,500.00) lives in December; the accountant sets its
        # analytic distribution to 100% MON, then to 40%. The distribution line is born at the reference date of B (01/12)
        # with competence 15/11 (today: 15/11, no competence: November -1,500 / December +1,500); November reads its
        # photograph, December is in balance; re-closing November photographs a month in balance
        bill, november, _start = self._state(REOPENED)
        self.assertEqual(self._month_figures(NOV), (1000.00, 0.00, 1000.00, 0.00, 0.00), "precondition: November")
        move_line = self._gl_lines(bill, self.acc_consulting)
        cases = (
            (100.0, -1500.00, (500.00, 1500.00, -1000.00, 0.00, 0.00)),
            (40.0, -600.00, (500.00, 600.00, -100.00, 0.00, 0.00)),
        )
        for percent, amount, december in cases:
            with self.subTest(percent=percent):
                move_line.with_user(self.accountant).analytic_distribution = {str(self.mon.id): percent}
                self.env.flush_all()
                line = self._distribution_line(bill, self.acc_consulting)
                self.assertRecordValues(line, [{"date": DEC, "cmc_competence_date": NOV_DAY, "amount": amount}])
                self.assertEqual(self._month_figures(NOV), (1000.00, 0.00, 1000.00, 0.00, 0.00), "November: its photograph")
                self.assertEqual(self._month_figures(DEC), december, "December: the distribution lives here, in balance")
                self._assert_i3()
        november.with_user(self.controller).action_close()
        self.assertEqual(november.state, "closed", "the re-close of November passes (RN-033: no difference)")
        self.assertEqual(self._month_figures(NOV), (1000.00, 0.00, 1000.00, 0.00, 0.00), "the new photograph of November")
        self._assert_photo_in_balance(NOV, "the photograph rows of November are in balance")
        self.assertEqual(self._month_figures(DEC), (500.00, 600.00, -100.00, 0.00, 0.00), "December does not move")
        self._assert_i3()

    def test_dl093_rn032_distribution_in_own_open_month_unchanged(self):
        # DL-093 / RN-032 control: B lives in open November, its own month; the accountant distributes it 100% MON: the
        # line keeps the date of the journal item and no competence, as before; November in balance
        bill, _november, _start = self._state(OPEN)
        move_line = self._gl_lines(bill, self.acc_consulting)
        move_line.with_user(self.accountant).analytic_distribution = {str(self.mon.id): 100.0}
        self.env.flush_all()
        line = self._distribution_line(bill, self.acc_consulting)
        self.assertRecordValues(line, [{"date": NOV_DAY, "cmc_competence_date": False, "amount": -1000.00}])
        self.assertEqual(self._month_figures(NOV), (1000.00, 1000.00, 0.00, 0.00, 0.00), "November in balance")

    def test_dl093_rn032_distribution_at_posting_in_own_month_unchanged(self):
        # DL-093 / RN-032 control: a bill of 15/11 posted with its distribution in open November (October closed): the
        # distribution line is dated 15/11 without competence, as before
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 400.00, day=NOV_DAY, distribution=[(self.mon, 100.0)])
        line = self._distribution_line(bill, self.acc_consulting)
        self.assertRecordValues(line, [{"date": NOV_DAY, "cmc_competence_date": False, "amount": -400.00}])

    # ---- 3. RN-033: no close with an AC-15 difference ------------------------------------------------------------------

    def test_dl093_rn033_close_with_difference_refused(self):
        # DL-093 / RN-033: November with a real AC-15 difference of 100.00 on 63.10 (RN-029 fixture): the Controller's
        # close is refused, the message names the account; November stays open and no photograph is taken (today: it
        # closes and the difference becomes history)
        self._hand_difference()
        period = self._period(NOV)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        with self.assertRaisesRegex(UserError, r"63\.10"):
            period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "open", "November stays open")
        self.assertFalse(self._photo(NOV), "no photograph of a month that does not balance")

    def test_dl093_rn033_close_passes_after_fix(self):
        # DL-093 / RN-033: the close refused for the difference of 100.00 passes once it is fixed - the analytic line
        # corrected back to 400.00, or the month reclassified by the Controller - and photographs a month in balance
        fixes = {
            "correct the analytic line": lambda line: line.write({"amount": -400.00}),
            "reclassify": lambda line: self.env["account.move.line"].with_user(self.controller)._cmc_reclassify_apply(
                self.company, NOV, NOV_END
            ),
        }
        for name, fix in fixes.items():
            with self.subTest(fix=name), self._isolated():
                _bill, line = self._hand_difference()
                period = self._period(NOV)
                self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
                with self.assertRaises(UserError):
                    period.with_user(self.controller).action_close()
                fix(line)
                self.assertEqual(self._month_figures(NOV)[4], 0.00, "precondition: the difference is fixed")
                period.with_user(self.controller).action_close()
                self.assertEqual(period.state, "closed", "the close passes")
                self._assert_photo_in_balance(NOV, "the photograph of November is in balance")

    def test_dl093_rn033_balanced_month_closes_as_before(self):
        # DL-093 / RN-033 control: the November mix (every component, difference 0) closes as before
        self._mix()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=NO_LIMIT)
        self.assertEqual(november.state, "closed", "a month in balance closes")
        self.assertEqual(self._month_figures(NOV), (2800.00, 1000.00, 1500.00, 300.00, 0.00), "its photograph")

    def test_dl093_rn033_queue_threshold_still_blocks(self):
        # DL-093 / DL-063: a month in balance with 1,500.00 in the queue and a threshold of 1,000.00 is still refused by the
        # queue check (QC-02); with the threshold raised it closes
        self._mix()
        self._close(OCT, threshold=0)
        period = self._period(NOV)
        self.company.sudo().cmc_unclassified_threshold = 1000.00
        with self.assertRaisesRegex(UserError, "QC-02"):
            period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "open", "November stays open")
        self.company.sudo().cmc_unclassified_threshold = 1500.00
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed", "at the threshold it closes")

    # ---- 4. simplification -----------------------------------------------------------------------------------------

    def test_dl093_effective_months_removed(self):
        # DL-093: the thin wrapper `_cmc_effective_months` is gone; `_cmc_reference_months` is the one function
        MoveLine = self.env["account.move.line"]
        self.assertFalse(hasattr(MoveLine, "_cmc_effective_months"), "_cmc_effective_months must not exist any more")
        self.assertTrue(hasattr(MoveLine, "_cmc_reference_months"), "the one reference-month function stays")

    # ---- 5. migration fold -----------------------------------------------------------------------------------------

    def test_dl093_migrations_folded(self):
        # DL-093: 19.0.1.11.0 and 19.0.1.12.0 were never released: one migration 19.0.1.11.0; lot C1 (DL-107) then adds 19.0.1.12.0; D2 (DL-124) 19.0.1.14.0; the merge (DL-224) 19.0.1.15.0; lot F with FS-0112 19.0.1.17.0 (the step of 19.0.1.15.0 moved there)
        self.assertEqual(get_manifest("cmc_account")["version"], "19.0.1.17.0", "manifest version")
        migrations = set(os.listdir(os.path.join(MODULE_DIR, "migrations")))
        self.assertIn("19.0.1.11.0", migrations, "the folded migration")
