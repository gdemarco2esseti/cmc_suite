"""DL-090 «fotografia completa alla chiusura» (answer of Giulia, 21/12: «sì, fotografia completa»). Supersedes the queue
mirrors of DL-058/083/086/087/088 and ``_cmc_restore_gaps``.

CONTRACT (docs/decisioni.md DL-090, with DL-028, DL-076, DL-079, DL-086 §1)
- At the close of an Actual month ``cmc.gl.month.balance`` stores, per company, month, account and reference date, every
  component of FS-0106 AC-15: ``photo`` (general ledger, as today), ``classified``, ``queue``, ``excluded`` and the
  ``exclusion_reason`` of the row; each component has its ``<component>_baseline`` and ``<component>_carried``
  (``classified_baseline``, ``classified_carried``, ``queue_baseline``, ``queue_carried``, ``excluded_baseline``,
  ``excluded_carried``; the general ledger keeps ``baseline`` and ``carried``).
- Reading (``_cmc_classification_totals``, completeness, the balance reader): a closed month reads its photograph; an open
  month reads the live plus, per component, the difference (live - baseline + carried) of the closed months feeding it.
  AC-15 holds by construction in every month.
- The engine is live only: a queue item always lives in the reference month of its line; when it is not needed any more,
  in an open month it is deleted, in a closed month it is archived (``cmc.unclassified.item.active = False``).
- RN-030: moving only the end date of an approved exclusion keeps the approval; a change that alters the outcome on a
  closed month is refused (DL-028 message); the closed month reads its photograph anyway.

Invariants: (I1) a closed month never moves; (I2) AC-15 difference 0 in every month (unless a real difference is made on
purpose, RN-029); (I3) the sum of all months is the live general ledger.

Numbers (ronin round 11, RN-028/029/030; the fixture of test_f2_01d_reference_month): bill B of 15/11 for 1,000.00 on
63.10 (mapped, no rule: queue «no rule»), October closed; «reopened» = November closed, B reposted at 1,500.00 (it lives in
December, DL-080), November reopened. Today RN-028 gives November +1,000 / December -1,000 until a reclassification, and
RN-029 hides a real difference of 100.00 after any forcing.
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from . import test_f2_01d_reference_month as reference
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, F201bCommon

NO_LIMIT = reference.NO_LIMIT
OPEN, REOPENED = reference.OPEN, reference.REOPENED
DEC_END = date(2026, 12, 31)
# the components of AC-15 stored on the photograph rows (DL-090 contract)
COMPONENTS = ("photo", "classified", "queue", "excluded")
BASELINES = {"photo": "baseline", "classified": "classified_baseline", "queue": "queue_baseline", "excluded": "excluded_baseline"}
CARRIED = {"photo": "carried", "classified": "classified_carried", "queue": "queue_carried", "excluded": "excluded_carried"}


@tagged("post_install", "-at_install")
class TestF201eFullPhotograph(F201bCommon):
    """DL-090: the close photographs every component of AC-15; a closed month reads it whole, the open month the differences."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers reused from test_f2_01d_reference_month / test_f2_01c_photograph (their tests are not inherited) ----

    _totals = reference.TestF201dReferenceMonth._totals
    _gl_diff = reference.TestF201dReferenceMonth._gl_diff
    _live_total = reference.TestF201dReferenceMonth._live_total
    _assert_i3 = reference.TestF201dReferenceMonth._assert_i3
    _photo = reference.TestF201dReferenceMonth._photo
    _draft = reference.TestF201dReferenceMonth._draft
    _cancel = reference.TestF201dReferenceMonth._cancel
    _isolated = reference.TestF201dReferenceMonth._isolated
    _month_figures = reference.TestF201dReferenceMonth._month_figures
    _force = reference.TestF201dReferenceMonth._force
    _exclude_from = reference.TestF201dReferenceMonth._exclude_from
    _state = reference.TestF201dReferenceMonth._state

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _row_sums(self, month, fields=COMPONENTS):
        """{field: sum over the photograph rows of `month`}, rounded to the cent."""
        rows = self._photo(month)
        return {name: round(sum(rows.mapped(name)), 2) for name in fields}

    def _assert_photo_in_balance(self, month, msg):
        """The photograph of `month` is in balance on its own: gl = classified + queue + excluded."""
        sums = self._row_sums(month)
        self.assertEqual(round(sums["photo"] - sums["classified"] - sums["queue"] - sums["excluded"], 2), 0.00, msg)

    def _mix(self):
        """November with every component: R-030 classifies 1,000.00 on 63.10, 1,500.00 on 66.99 unmapped (queue), 300.00
        on 71.01 excluded «financial»."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._map(self.acc_interest, reason="financial")
        bills = {
            "classified": self._bill(self.acc_consulting, 1000.00, day=NOV_DAY),
            "queue": self._bill(self.acc_other, 1500.00, day=NOV_DAY),
            "excluded": self._bill(self.acc_interest, 300.00, day=NOV_DAY),
        }
        self.assertEqual(self._month_figures(NOV), (2800.00, 1000.00, 1500.00, 300.00, 0.00), "precondition: the mix of November")
        return bills

    # ---- a. the close takes every component --------------------------------------------------------------------------

    def test_dl090_close_photographs_every_component(self):
        # DL-090: closing November stores gl, classified, queue and excluded (with its reason) on the photograph rows,
        # equal to the totals November reads; every baseline equals its value, nothing carried
        self._mix()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=NO_LIMIT)
        self.assertEqual(november.state, "closed", "precondition")
        self.assertEqual(
            self._row_sums(NOV), {"photo": 2800.00, "classified": 1000.00, "queue": 1500.00, "excluded": 300.00},
            "the photograph holds every component of AC-15",
        )
        self.assertEqual(
            self._row_sums(NOV, tuple(BASELINES.values())),
            {"baseline": 2800.00, "classified_baseline": 1000.00, "queue_baseline": 1500.00, "excluded_baseline": 300.00},
            "baseline = value at the close, per component",
        )
        self.assertEqual(set(self._row_sums(NOV, tuple(CARRIED.values())).values()), {0.00}, "nothing carried at the close")
        excluded_rows = self._photo(NOV, account=self.acc_interest)
        self.assertEqual(set(excluded_rows.mapped("exclusion_reason")), {"financial"}, "the reason of the excluded row")
        self.assertEqual(self._month_figures(NOV), (2800.00, 1000.00, 1500.00, 300.00, 0.00), "November reads its photograph")

    def test_dl090_closed_month_reads_photo_not_live(self):
        # DL-090 / I1: after the close every component of November is read from the photograph: the queue bill reset in
        # December, the classified bill cancelled, the excluded bill cancelled: November does not move; December reads the
        # differences per component and is in balance; I3
        bills = self._mix()
        self._close(OCT, threshold=0)
        self._close(NOV, threshold=NO_LIMIT)
        november = self._month_figures(NOV)
        bills["queue"].with_user(self.accountant).button_draft()
        self._cancel(bills["classified"])
        self._cancel(bills["excluded"])
        self.assertEqual(self._month_figures(NOV), november, "I1: every component of closed November")
        self.assertEqual(self._month_figures(DEC), (-2800.00, -1000.00, -1500.00, -300.00, 0.00), "December: the differences per component")
        self._assert_i3()

    # ---- b. RN-028: repost in a reopened month of a bill that lives beyond it ------------------------------------------

    def test_dl090_rn028_repost_in_reopened_month_in_balance_without_reclassify(self):
        # DL-090 / RN-028 (ronin round 11, c.py): reopened November, B (lives in December) reset and posted again - same
        # price, at 1,200, or forced before - lives in November again: every month in balance WITHOUT a reclassification
        # (today: November +1,000, December -1,000); re-closing November photographs a month in balance
        cases = {
            # variant: (price, forced, November figures, December figures)
            "same price": (None, False, (2500.00, 0.00, 2500.00, 0.00, 0.00), (-1000.00, 0.00, -1000.00, 0.00, 0.00)),
            "at 1,200": (1200.00, False, (2200.00, 0.00, 2200.00, 0.00, 0.00), (-1000.00, 0.00, -1000.00, 0.00, 0.00)),
            "forced": (None, True, (2500.00, 1500.00, 1000.00, 0.00, 0.00), (-1000.00, 0.00, -1000.00, 0.00, 0.00)),
        }
        for variant, (price, forced, nov_figures, dec_figures) in cases.items():
            with self.subTest(variant=variant), self._isolated():
                bill, november, _start = self._state(REOPENED, forced=forced)
                accountant_bill = self._draft(bill, price=price) if price else self._draft(bill)
                accountant_bill.action_post()
                self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV, "precondition: November is open again")
                self.assertEqual(self._month_figures(NOV), nov_figures, "November: live + carried photograph, in balance")
                self.assertEqual(self._month_figures(DEC), dec_figures, "December: the carried differences, in balance")
                self._assert_i3()
                november.with_user(self.controller).action_close()
                self.assertEqual(november.state, "closed", "precondition")
                self.assertEqual(self._month_figures(NOV), nov_figures, "the new photograph of November")
                self._assert_photo_in_balance(NOV, "the photograph rows of November are in balance")
                self.assertEqual(self._month_figures(DEC), dec_figures, "December does not move at the re-close")
                self._assert_i3()

    # ---- c. RN-029: a real difference is not hidden --------------------------------------------------------------------

    def test_dl090_rn029_real_difference_stays_visible(self):
        # DL-090 / RN-029 (ronin round 11, d.py): a distribution analytic line of E (400 on MON) changed by hand to 300 in
        # November makes a real difference of 100.00 (AC-15); forcing another bill C (300.00) must not hide it: November
        # still shows 100.00 (today: `_cmc_restore_gaps` turns it into a queue item on C, difference 0). Reopened
        # November (carried) and open November (control) behave the same
        for state in (REOPENED, OPEN):
            with self.subTest(state=state), self._isolated():
                self._state(state)
                bill_e = self._bill(self.acc_consulting, 400.00, day=date(2026, 11, 22), distribution=[(self.mon, 100.0)])
                bill_c = self._bill(self.acc_consulting, 300.00, day=date(2026, 11, 20))
                core = self._analytic(bill_e, self.acc_consulting).filtered(lambda line: line.cmc_origin not in ("rule", "forced"))
                self.assertEqual(len(core), 1, "precondition: one distribution line on E")
                core.write({"amount": -300.00})
                self.assertEqual(self._month_figures(NOV), (1700.00, 300.00, 1300.00, 0.00, 100.00), "the real difference shows")
                self._force(bill_c)
                self.assertFalse(self._queue(bill_c), "C is forced whole")
                self.assertFalse(self._queue(bill_e), "no item is born on E without a reclassification")
                self.assertEqual(
                    self._month_figures(NOV), (1700.00, 600.00, 1000.00, 0.00, 100.00),
                    "forcing C does not hide the difference of 100.00",
                )

    # ---- d. RN-030: the end date of an approved exclusion -------------------------------------------------------------

    def _excluded_november_closed(self):
        """63.10 excluded from 01/11 («extraordinary», approved); bill of 15/11 for 1,000.00; October and November closed."""
        self._close(OCT, threshold=0)
        exclusion = self._exclude_from(NOV)
        exclusion.with_user(self.controller).action_approve()
        self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        self._close(NOV, threshold=0)
        self.assertEqual(self._month_figures(NOV), (1000.00, 0.00, 0.00, 1000.00, 0.00), "precondition: November excluded")
        self.assertTrue(exclusion.approved, "precondition")
        return exclusion

    def test_dl090_rn030_moving_end_date_keeps_approval(self):
        # DL-090 / RN-030: the Controller moves the end of the approved exclusion to 30/11 (only open months change): the
        # approval stays (today: lost, also for the closed November it covers) and the photograph of November does not move
        exclusion = self._excluded_november_closed()
        november = self._month_figures(NOV)
        rows = self._row_sums(NOV, ("photo",))
        exclusion.with_user(self.controller).date_to = NOV_END
        self.assertTrue(exclusion.approved, "RN-030: moving only the end date keeps the approval")
        self.assertEqual(self._month_figures(NOV), november, "I1: closed November reads its photograph")
        self.assertEqual(self._row_sums(NOV, ("photo",)), rows, "I1: the photograph rows do not change")
        self.assertEqual(self._row_sums(NOV, ("excluded",)), {"excluded": 1000.00}, "the photograph keeps the excluded component")

    def test_dl090_rn030_change_of_outcome_on_closed_month_refused(self):
        # DL-090 / RN-030 + DL-028: a change that alters the outcome on closed November (the end moved to 20/11, or another
        # reason) is refused; the approval and November stay as they were
        exclusion = self._excluded_november_closed()
        november = self._month_figures(NOV)
        for vals in ({"date_to": date(2026, 11, 20)}, {"exclusion_reason": "financial"}):
            with self.subTest(vals=vals):
                with self.assertRaises(UserError):
                    exclusion.with_user(self.controller).write(vals)
                self.assertTrue(exclusion.approved, "the approval is untouched")
                self.assertEqual(self._month_figures(NOV), november, "I1")

    # ---- e. a stale item of a closed month is archived -----------------------------------------------------------------

    def test_dl090_stale_item_of_closed_month_archived(self):
        # DL-090: B waits in the queue of November, November closed; the accountant resets B in December: the item of
        # closed November is archived (active False), not deleted, and still readable by the Analyst with
        # active_test=False; closed November keeps its figures; December reads the queue difference (-1,000), in balance
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        item = self._queue(bill)
        self.assertEqual(len(item), 1, "precondition: B waits in November")
        self._close(NOV, threshold=NO_LIMIT)
        november = self._month_figures(NOV)
        bill.with_user(self.accountant).button_draft()
        self.assertFalse(self._queue(bill), "no active item: B is a draft")
        self.assertTrue(item.exists(), "the item of closed November is not deleted")
        self.assertFalse(item.active, "it is archived")
        seen = self.env["cmc.unclassified.item"].with_user(self.analyst).with_context(active_test=False).search(
            [("move_line_id", "in", bill.sudo().line_ids.ids)]
        )
        self.assertEqual(seen, item.with_user(self.analyst), "the Analyst reads the archived item with active_test=False")
        self.assertEqual((item.date.replace(day=1), round(item.amount, 2)), (NOV, 1000.00), "the item keeps its month and amount")
        self.assertEqual(self._month_figures(NOV), november, "I1: closed November")
        self.assertEqual(self._month_figures(DEC), (-1000.00, 0.00, -1000.00, 0.00, 0.00), "December: the differences, in balance")
        self._assert_i3()

    # ---- f. reopen: the full photograph, then the live -----------------------------------------------------------------

    def test_dl090_reopen_reads_full_photo_then_live(self):
        # DL-090 reopen: November closed with every component; in December the classified bill is cancelled, the queue
        # bill reposted at 2,000 and the excluded bill cancelled. Right after the reopen November reads its photograph in
        # every component; December keeps the differences; then a new bill of 200.00 in November is read live on top
        bills = self._mix()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=NO_LIMIT)
        photo = self._month_figures(NOV)
        self._cancel(bills["classified"])
        self._draft(bills["queue"], price=2000.00).action_post()
        self._cancel(bills["excluded"])
        december = self._month_figures(DEC)
        self.assertEqual(december, (-800.00, -1000.00, 500.00, -300.00, 0.00), "precondition: December reads the differences")
        november.with_user(self.controller).action_reopen("F2E riapertura di novembre")
        self.assertEqual(november.state, "open", "precondition")
        self.assertEqual(self._month_figures(NOV), photo, "right after the reopen: the photograph, every component")
        self.assertEqual(self._month_figures(DEC), december, "December keeps the differences (carried)")
        self._assert_i3()
        self._bill(self.acc_other, 200.00, day=NOV_DAY)
        self.assertEqual(self._month_figures(NOV), (3000.00, 1000.00, 1700.00, 300.00, 0.00), "then live: +200 in the queue")
        self.assertEqual(self._month_figures(DEC), december, "December does not move")
        self._assert_i3()
