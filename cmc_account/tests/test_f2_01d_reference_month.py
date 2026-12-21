"""DL-083 invariant «un mese di riferimento» (ronin RN-025/026, round 9; rule 10 of Carlo).

CONTRACT (docs/decisioni.md DL-083, with DL-008, DL-021, DL-058, DL-068, DL-076, DL-079, DL-080, DL-081)
- The analytic lines of the engine (rule, forcing), the queue items and ``cmc_month`` of a journal item share ONE reference
  month: the effective month of ``_cmc_effective_months``. ``_cmc_classify_gl`` carries the reference date in its outcomes;
  ``_cmc_suite_line_vals`` (the single point) gives the rule and forcing lines that date, and ``cmc_competence_date`` = the
  date of the journal item when the two differ (the DL-008 shift).
- Case table: event x state of the month of the date; in every state FS-0106 AC-15 difference 0 in every month, I3, and no
  closed month moves.
- RN-026: at the close, the closed months feeding the closed one are read by month and account; a non-zero difference is
  absorbed by adding it to the baseline of the row (account, first day of the closed month), never rewriting the day rows.

Invariants (as in test_f2_01c_photograph): (I1) a closed month never moves; (I2) AC-15 difference 0; (I3) the sum of all
months is the live general ledger.
"""

from contextlib import closing, contextmanager
from datetime import date
from unittest.mock import patch

from odoo.api import Environment
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from . import test_f2_01c_photograph as photograph
from .f2_01b_common import DEC, NOV, NOV_DAY, OCT, F201bCommon

JAN_27 = date(2027, 1, 1)
# the months the case table checks (October is closed in every state)
CHECKED = (OCT, NOV, DEC, JAN_27)
# the queue never blocks a close here: the cases are about where the numbers live, not about the threshold
NO_LIMIT = 1e9
FORCE_REASON = "Quota associativa di categoria"
PHOTO_TABLE = "cmc_gl_month_balance"

OPEN, CLOSED, REOPENED = "open", "closed", "reopened"
POST, DRAFT, CANCEL, FORCE, UNFORCE, RECLASSIFY, APPROVE = (
    "post", "reset to draft", "cancel", "force", "cancel forcing", "reclassify apply", "exclusion approval",
)
# DL-068 / DL-007: forcing (and cancelling a forcing) on an item of a closed month is refused by design
REFUSED = {(CLOSED, FORCE), (CLOSED, UNFORCE)}


@tagged("post_install", "-at_install")
class TestF201dReferenceMonth(F201bCommon):
    """DL-083: one reference month for the journal item, its engine analytic lines and its queue items.

    Case table (``test_dl083_case_table``): the bill B of 15/11 for 1,000.00 on 63.10 (mapped, no rule: queue «no rule»),
    October closed. Three states of November, the month of the date:
      - open: November open, B lives in November;
      - closed: November closed with B in its photograph;
      - reopened: November closed, B reposted at 1,500.00 (``cmc_month`` = December, DL-080), November reopened (RN-025).
    Seven events: post (a new bill of 15/11 for 300.00), reset to draft (B left in draft), cancel (B), force (B to SG,
    Analyst), cancel forcing (Analyst; B forced first), reclassify apply (rule R-031 -> SG from the first open month,
    Controller), exclusion approval (63.10 excluded from the first open month, approved by the Controller).

    All 21 combinations run, one subTest each; none collapses. Two are refused by design and assert the refusal instead:
      - closed x force: DL-068, the item of a closed month is not forced;
      - closed x cancel forcing: DL-007, the forcing of a line of a closed month does not change (B forced before the
        close of November).
    The «first open month» of reclassify / approval is November (open, reopened) or December (closed: AC-10 refuses a
    mapping starting in a closed month). Each subTest runs in a savepoint rolled back at its end.
    """

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers reused from test_f2_01c_photograph (plain functions: its tests are not inherited) ------------------

    _totals = photograph.TestF201cPhotograph._totals
    _gl_diff = photograph.TestF201cPhotograph._gl_diff
    _live_total = photograph.TestF201cPhotograph._live_total
    _assert_i3 = photograph.TestF201cPhotograph._assert_i3
    _photo = photograph.TestF201cPhotograph._photo
    _photo_total = photograph.TestF201cPhotograph._photo_total
    _draft = photograph.TestF201cPhotograph._draft
    _cancel = photograph.TestF201cPhotograph._cancel

    # ---- helpers --------------------------------------------------------------------------------------------------

    @contextmanager
    def _isolated(self):
        """Run a case and roll it back: the cases of the table never see each other."""
        savepoint = self.env.cr.savepoint()
        try:
            yield
        finally:
            with closing(savepoint):
                pass
            self.env.invalidate_all()

    def _month_figures(self, month):
        totals = self._totals(month, month_end(month))
        return (totals["gl_total"], totals["classified"], totals["queue"], round(sum(totals["excluded"].values()), 2), totals["difference"])

    def _snapshot(self, months=CHECKED):
        return {month: self._month_figures(month) for month in months}

    def _force(self, bill, user=None):
        wizard = self.env["cmc.force.classification.wizard"].with_user(user or self.analyst).create({
            "move_line_id": self._gl_lines(bill, self.acc_consulting).id, "destination_id": self.sg.id, "reason": FORCE_REASON,
        })
        return wizard.action_apply()

    def _forcing(self, bill):
        return self.env["cmc.manual.classification"].sudo().search([
            ("move_line_id", "=", self._gl_lines(bill, self.acc_consulting).id), ("forced_destination", "=", True),
        ])

    def _forced_lines(self, bill):
        return self._suite(bill, self.acc_consulting).filtered(lambda line: line.cmc_origin == "forced")

    def _exclude_from(self, start):
        """The mapping of 63.10 ends the day before `start`; 63.10 excluded from `start`, not yet approved."""
        # why sudo: the mapping of setUp is looked up as it is stored
        old = self.env["cmc.account.mapping"].sudo().search([
            ("company_id", "=", self.company.id), ("account_id", "=", self.acc_consulting.id),
        ])
        self.assertEqual(len(old), 1, "precondition: one mapping of 63.10")
        old.with_user(self.controller).date_to = date.fromordinal(start.toordinal() - 1)
        return self._map(self.acc_consulting, reason="extraordinary", date_from=start, approve=False)

    def _state(self, state, forced=False):
        """(bill B, November period, first open month) in `state`; `forced`: B forced to SG while November is open."""
        self._close(OCT, threshold=NO_LIMIT)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        self.assertTrue(self._queue(bill), "precondition: no rule, B waits in the queue")
        if state == OPEN:
            if forced:
                self._force(bill)
            return bill, None, NOV
        if forced and state == CLOSED:
            # the only way to have a forcing on a closed month: forced while open, then the close
            self._force(bill)
        november = self._close(NOV, threshold=NO_LIMIT)
        if state == CLOSED:
            return bill, november, DEC
        self._draft(bill, price=1500.00).action_post()
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC, "precondition: DL-080")
        november.with_user(self.controller).action_reopen("F2D riapertura di novembre")
        self.assertEqual(november.state, "open", "precondition")
        if forced:
            self._force(bill)
        return bill, november, NOV

    def _event(self, event, bill, start):
        if event == POST:
            self._bill(self.acc_consulting, 300.00, day=NOV_DAY)
        elif event == DRAFT:
            bill.with_user(self.accountant).button_draft()
        elif event == CANCEL:
            self._cancel(bill)
        elif event == FORCE:
            self._force(bill)
        elif event == UNFORCE:
            self._forcing(bill).with_user(self.analyst).action_cancel()
        elif event == RECLASSIFY:
            self._rule("R-031", self.sg, sequence=10, account=self.acc_consulting, date_from=start)
            self.env["account.move.line"].with_user(self.controller)._cmc_reclassify_apply(self.company, start, month_end(DEC))
        elif event == APPROVE:
            self._exclude_from(start).with_user(self.controller).action_approve()

    # ---- 1. RN-025 -----------------------------------------------------------------------------------------------

    def test_rn025_forcing_after_reopen_keeps_both_months_in_balance(self):
        # DL-083 / RN-025: B of 15/11 for 1,000 (queue), October and November closed; reposted at 1,500 (lives in
        # December, DL-080); November reopened; the Analyst forces B to SG. The forced line is born in the reference
        # month of B (01/12, competence 15/11): November and December stay in balance (today: -500 / +500), and the
        # second close of November photographs a month in balance
        bill, november, _start = self._state(REOPENED)
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "precondition: November reads its photograph, in balance")
        self.assertEqual(self._gl_diff(DEC), (500.00, 0.00), "precondition: December, in balance")
        self._force(bill)
        forced = self._forced_lines(bill)
        self.assertEqual(round(sum(forced.mapped("amount")), 2), -1500.00, "the whole line forced to SG")
        self.assertEqual(set(forced.mapped("date")), {DEC}, "DL-083: born in the reference month of the line (01/12)")
        self.assertEqual(set(forced.mapped("cmc_competence_date")), {NOV_DAY}, "DL-083: the date of the journal item as competence")
        self.assertEqual(self._gl_diff(NOV)[1], 0.00, "I2: November in balance after the forcing")
        self.assertEqual(self._gl_diff(DEC)[1], 0.00, "I2: December in balance after the forcing")
        self._assert_i3()
        november.with_user(self.controller).action_close()
        self.assertEqual(november.state, "closed", "precondition")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "the new photograph of November is in balance")
        self.assertEqual(self._gl_diff(DEC)[1], 0.00, "I2: December")
        self._assert_i3()

    # ---- 2. case table --------------------------------------------------------------------------------------------

    def test_dl083_case_table(self):
        # DL-083 case table: event x state of the month of the date; AC-15 difference 0 in October..January, I3, and every
        # month closed before the event keeps its figures (see the class docstring for the table and the two refusals)
        for state in (OPEN, CLOSED, REOPENED):
            for event in (POST, DRAFT, CANCEL, FORCE, UNFORCE, RECLASSIFY, APPROVE):
                with self.subTest(state=state, event=event), self._isolated():
                    bill, _november, start = self._state(state, forced=event == UNFORCE)
                    closed = [month for month in CHECKED if month < start]
                    before = self._snapshot()
                    if (state, event) in REFUSED:
                        with self.assertRaises(UserError):
                            self._event(event, bill, start)
                        self.assertEqual(self._snapshot(), before, "a refused event changes nothing")
                        continue
                    self._event(event, bill, start)
                    after = self._snapshot()
                    for month in closed:
                        self.assertEqual(after[month], before[month], "I1: closed %s does not move" % month)
                    self.assertEqual(
                        {month: figures[-1] for month, figures in after.items()}, dict.fromkeys(CHECKED, 0.00),
                        "I2: AC-15 difference 0 in every month",
                    )
                    self._assert_i3()

    # ---- 3. RN-026: the close absorbs the feeders by month and account ------------------------------------------------

    def _close_cost(self, days):
        """{rows read from the ledger and the photograph, UPDATE statements on the photograph, photograph rows of November
        written} of the close of December,
        fed by closed November with `days` days of bills: per day d a kept bill of 100+d and a bill of 50 cancelled in
        December, so every day of November has a difference and a different baseline."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        cancelled = []
        for day in range(1, days + 1):
            self._bill(self.acc_consulting, 100.00 + day, day=date(2026, 11, day))
            cancelled.append(self._bill(self.acc_consulting, 50.00, day=date(2026, 11, day)))
        self._close(NOV, threshold=0)
        for bill in cancelled:
            self._cancel(bill)
        self.assertEqual(self._gl_diff(DEC), (-50.00 * days, 0.00), "precondition: the differences of November in December")
        december = self._period(DEC)
        self.env.flush_all()
        self.env.invalidate_all()
        fetched = []
        execute_query = Environment.execute_query

        def counting(env, query):
            rows = execute_query(env, query)
            # only the reads of the ledger and of the photograph (DL-082: the flush may read users/partners for the bus)
            if any(table in query.code for table in ("account_move_line", PHOTO_TABLE)) and query.code.lstrip().upper().startswith("SELECT"):
                fetched.append(len(rows))
            return rows

        # Odoo 19 flushes rows with different values in ONE UPDATE statement: the rows written are counted at the ORM write
        Balance = type(self.env["cmc.gl.month.balance"])
        balance_write = Balance.write
        written = []

        def counting_write(records, vals):
            written.extend(row.id for row in records if row.month == NOV)
            return balance_write(records, vals)

        with patch.object(Environment, "execute_query", counting), patch.object(Balance, "write", counting_write), \
                self._capture_queries() as queries:
            december.with_user(self.controller).action_close()
        self.assertEqual(december.state, "closed", "precondition")
        self.assertEqual(self._gl_diff(NOV), (round(sum(150.00 + day for day in range(1, days + 1)), 2), 0.00), "I1: November")
        self.assertEqual(self._gl_diff(DEC), (-50.00 * days, 0.00), "the photograph of December holds the differences")
        updates = sum(1 for query in queries if 'UPDATE "%s"' % PHOTO_TABLE in query)
        return {"rows read (ledger + photograph)": sum(fetched), "UPDATE on the photograph": updates, "November rows written": len(set(written))}

    def test_rn026_close_absorbs_feeders_by_month_and_account(self):
        # DL-083 / RN-026 cost of access: closing December, fed by closed November, reads November by month and account
        # (rows read do not grow with its days) and absorbs the difference on the row (account, 01/11), not rewriting the
        # day rows: the same rows read, UPDATE statements and November rows written with 1 or 10 days of November (Odoo 19
        # batches rows with different values in one UPDATE, so the rows written are what tells the per-day rewrite)
        with self._isolated():
            one = self._close_cost(1)
        with self._isolated():
            ten = self._close_cost(10)
        # all the figures in one assertion: the report shows them at once
        self.assertEqual(
            ten, one,
            "10 days of closed November cost the close of December what 1 day costs: read by month and account, absorbed on (account, 01/11)",
        )
