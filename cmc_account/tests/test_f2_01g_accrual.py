"""Lot B2 «competenza mensile» (FS-0106 US-07, §5.4, §7.2 «Costo con competenza», AC-14, AC-15, §11 «quote uguali, resto
sull'ultimo mese»).

CONTRACT (docs/decisioni.md DL-094..DL-097, with DL-042, DL-083, DL-090, DL-093)
- ``account.move.line.cmc_accrual_date_from`` / ``cmc_accrual_date_to`` (Date): both or none, ``to >= from``, else
  ValidationError. With the Enterprise ``deferred_start_date`` on the same line: ValidationError (DL-096), both ways.
- DL-095: the classified analytic lines of a line with accrual dates (core distribution, rule, forcing) are split into equal
  quotas over the calendar months touched by the interval, the rounding remainder on the last month. The quota of the
  reference month is dated at the reference date of the line (``_cmc_reference_months``), the others on the 1st of their
  month; the quotas of months before the reference month collapse into the reference month. Queue items and excluded lines
  are NOT spread.
- DL-097: ``account.analytic.line.cmc_reference_date`` (stored): the reference date of the journal item, set only on the
  quotas of a spread line. AC-15 has a fifth component: ``_cmc_classification_totals`` returns ``deferred`` (positive =
  postponed: + in the reference month, - in the month of the quota) and ``difference = gl - classified - replaced -
  excluded - queue - deferred``. ``cmc.gl.month.balance`` gets ``deferred``, ``deferred_baseline``, ``deferred_carried``,
  photographed at the close and read from the photograph by a closed month.

Numbers of AC-14: policy of 6,000.00 posted on 15/11/2026 with accrual 01/11/2026-31/10/2027: 12 quotas of 500.00 (15/11,
then 01/12 ... 01/10/2027). Window November: classified 500, deferred 5,500. December: classified 500, deferred -500.
November-December: deferred 5,000.

Invariants (as in test_f2_01e): (I1) a closed month never moves; (I2) AC-15 difference 0 in every month; (I3) the sum of all
months is the live general ledger.
"""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from . import test_f2_01e_full_photograph as full
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, F201bCommon

NO_LIMIT = full.NO_LIMIT
SEP = date(2026, 9, 1)
JAN_27 = date(2027, 1, 1)
OCT_20 = date(2026, 10, 20)
DEC_END = date(2026, 12, 31)
ACCRUAL_FROM = date(2026, 11, 1)
ACCRUAL_TO = date(2027, 10, 31)
# the twelve months of the AC-14 policy
POLICY_MONTHS = [NOV, DEC] + [date(2027, month, 1) for month in range(1, 11)]
POLICY_DATES = [NOV_DAY] + POLICY_MONTHS[1:]


@tagged("post_install", "-at_install")
class TestF201gAccrual(F201bCommon):
    """DL-095/096/097: the monthly accrual of a cost line spreads its classified analytic lines; AC-15 shows «deferred»."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers reused from test_f2_01e_full_photograph (its tests are not inherited) ----------------------------

    _totals = full.TestF201eFullPhotograph._totals
    _live_total = full.TestF201eFullPhotograph._live_total
    _assert_i3 = full.TestF201eFullPhotograph._assert_i3
    _photo = full.TestF201eFullPhotograph._photo
    _draft = full.TestF201eFullPhotograph._draft
    _isolated = full.TestF201eFullPhotograph._isolated
    _force = full.TestF201eFullPhotograph._force

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _accrued_bill(self, amount, date_from=ACCRUAL_FROM, date_to=ACCRUAL_TO, day=NOV_DAY, account=None, distribution=None,
                      post=True, user=None, **line_vals):
        """A vendor bill of one line with accrual dates, created and posted by the accountant (US-07: «Come Contabile»)."""
        account = account or self.acc_consulting
        line = {
            "name": "F2G %s" % account.code, "quantity": 1.0, "price_unit": amount, "account_id": account.id,
            "tax_ids": [Command.clear()], "cmc_accrual_date_from": date_from, "cmc_accrual_date_to": date_to, **line_vals,
        }
        if distribution:
            line["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
        move = self.env["account.move"].with_user(user or self.accountant).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": self.company_data["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create(line)],
        })
        if post:
            move.action_post()
        return move

    def _rule_policy(self, amount=6000.00, **kwargs):
        """R-030 on 63.10 to AMM, then the AC-14 policy (or another amount / interval)."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        return self._accrued_bill(amount, **kwargs)

    def _quotas(self, lines):
        """[(date, amount as a positive cost)] of analytic lines, by date."""
        return sorted((line.date, round(-line.amount, 2)) for line in lines)

    def _figures(self, date_from, date_to=None, user=None):
        """The AC-15 components of the window, rounded: gl, classified, queue, excluded (sum), deferred, difference."""
        totals = self._totals(date_from, date_to or month_end(date_from), user=user)
        return {
            "gl": totals["gl_total"], "classified": totals["classified"], "queue": totals["queue"],
            "excluded": round(sum(totals["excluded"].values()), 2), "deferred": round(totals["deferred"], 2),
            "difference": totals["difference"],
        }

    def _assert_balanced(self, months, msg):
        for month in months:
            self.assertEqual(self._figures(month)["difference"], 0.00, "%s (%s)" % (msg, month))

    def _row_sums(self, month, fields):
        rows = self._photo(month)
        return {name: round(sum(rows.mapped(name)), 2) for name in fields}

    # ---- 1. AC-14: the spread --------------------------------------------------------------------------------------

    def test_ac14_rule_line_spread_in_twelve_equal_quotas(self):
        # TS AC-14 / DL-095: the policy of 6,000.00 classified by R-030 is split into 12 quotas of 500.00 on AMM: November
        # at the reference date of the line (15/11), December..October 2027 on the 1st of their month; each quota keeps the
        # rule, the nature and the reference date of the journal item (DL-097)
        bill = self._rule_policy()
        quotas = self._suite(bill, self.acc_consulting)
        self.assertEqual(self._quotas(quotas), [(day, 500.00) for day in POLICY_DATES], "12 quotas of 500.00")
        self.assertEqual(set(quotas.mapped("cmc_origin")), {"rule"}, "every quota is a rule line")
        self.assertEqual(quotas.mapped("account_id"), self.amm, "every quota on AMM")
        self.assertEqual(quotas.mapped("cmc_cost_element_id"), self.n_con, "every quota keeps the nature of the mapping")
        self.assertEqual(set(quotas.mapped("cmc_reference_date")), {NOV_DAY}, "DL-097: the reference date of the journal item")
        self.assertFalse(self._queue(bill), "nothing in the queue")
        # AC-14 «novembre riceve 500,00»: a report that filters the analytic lines by date
        november = quotas.filtered(lambda line: NOV <= line.date <= NOV_END)
        self.assertEqual(round(-sum(november.mapped("amount")), 2), 500.00, "November receives 500.00")

    def test_ac14_core_distribution_spread(self):
        # DL-095: the core distribution of the line (100% MON, AS-IS) is spread too: 12 distribution quotas of 500.00 on MON
        bill = self._accrued_bill(6000.00, distribution=[(self.mon, 100.0)])
        core = self._analytic(bill, self.acc_consulting)
        self.assertEqual(self._quotas(core), [(day, 500.00) for day in POLICY_DATES], "12 distribution quotas of 500.00")
        self.assertEqual(set(core.mapped("cmc_origin")), {"distribution"}, "they stay distribution lines")
        self.assertEqual(core.mapped("account_id"), self.mon, "every quota on MON")
        self.assertEqual(set(core.mapped("cmc_reference_date")), {NOV_DAY}, "DL-097: the reference date of the journal item")

    def test_ac14_ac15_deferred_by_window(self):
        # TS AC-14 / AC-15 / DL-097: the reconciliation of November shows 5,500.00 «Rinviati per competenza»; December receives
        # 500.00 and its deferred is -500.00; the window November-December reads 5,000.00 («i rinviati scendono a 5.000»);
        # the whole accrual window has nothing deferred; every window is in balance
        self._rule_policy()
        self.assertEqual(
            self._figures(NOV),
            {"gl": 6000.00, "classified": 500.00, "queue": 0.00, "excluded": 0.00, "deferred": 5500.00, "difference": 0.00},
            "November",
        )
        self.assertEqual(
            self._figures(DEC),
            {"gl": 0.00, "classified": 500.00, "queue": 0.00, "excluded": 0.00, "deferred": -500.00, "difference": 0.00},
            "December",
        )
        self.assertEqual(
            self._figures(NOV, DEC_END),
            {"gl": 6000.00, "classified": 1000.00, "queue": 0.00, "excluded": 0.00, "deferred": 5000.00, "difference": 0.00},
            "November-December",
        )
        self.assertEqual(
            self._figures(NOV, ACCRUAL_TO),
            {"gl": 6000.00, "classified": 6000.00, "queue": 0.00, "excluded": 0.00, "deferred": 0.00, "difference": 0.00},
            "the whole accrual window",
        )
        self._assert_balanced(POLICY_MONTHS, "I2: every month of the accrual")

    def test_ac14_line_without_accrual_not_spread(self):
        # DL-097: a line without accrual dates keeps one rule line at its date, no reference date on it, nothing deferred
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 6000.00, day=NOV_DAY)
        lines = self._suite(bill, self.acc_consulting)
        self.assertEqual(self._quotas(lines), [(NOV_DAY, 6000.00)], "one line, not spread")
        self.assertFalse(any(lines.mapped("cmc_reference_date")), "no reference date without accrual")
        self.assertEqual(self._figures(NOV)["deferred"], 0.00, "nothing deferred")

    # ---- 2. FS-0106 §11: equal quotas, remainder on the last month ------------------------------------------------------

    def test_rounding_remainder_on_last_month(self):
        # FS-0106 §11 / DL-095: 1,000.00 over November-January: 333.33, 333.33, 333.34 (the remainder on the last month)
        bill = self._rule_policy(1000.00, date_to=date(2027, 1, 31))
        self.assertEqual(
            self._quotas(self._suite(bill, self.acc_consulting)),
            [(NOV_DAY, 333.33), (DEC, 333.33), (date(2027, 1, 1), 333.34)],
            "equal quotas, remainder on the last month",
        )
        self.assertEqual(self._figures(NOV)["deferred"], 666.67, "November defers the two later quotas")

    def test_calendar_months_touched(self):
        # DL-095: the months are the calendar months touched by the interval, without weighing the days: 15/11-14/01 touches
        # three months (three equal quotas); an interval inside one month gives one quota, nothing deferred
        cases = {
            "15/11-14/01": (date(2026, 11, 15), date(2027, 1, 14), [(NOV_DAY, 300.00), (DEC, 300.00), (date(2027, 1, 1), 300.00)], 600.00),
            "one month": (date(2026, 11, 3), date(2026, 11, 27), [(NOV_DAY, 900.00)], 0.00),
        }
        for case, (date_from, date_to, quotas, deferred) in cases.items():
            with self.subTest(case=case), self._isolated():
                bill = self._rule_policy(900.00, date_from=date_from, date_to=date_to)
                self.assertEqual(self._quotas(self._suite(bill, self.acc_consulting)), quotas, "quotas")
                self.assertEqual(self._figures(NOV)["deferred"], deferred, "deferred of November")
                self.assertEqual(self._figures(NOV)["difference"], 0.00, "I2")

    # ---- 3. FS-0106 §7.2: accrual starting before the reference month ---------------------------------------------------

    def test_quotas_before_reference_month_collapse(self):
        # FS-0106 §7.2 «primo periodo aperto con competenza» / DL-095: accrual September 2026-August 2027 (6,000.00, 12
        # quotas of 500.00), September and October closed. Posted on 15/11: September, October and November collapse into
        # November at 15/11 (1,500.00), December..August on the 1st. Dated 20/10 in closed October (a late line, it lives in
        # November, DL-062): the same, at the reference date 01/11. November defers 4,500.00 and is in balance
        later = [(date(2026, 12, 1), 500.00)] + [(date(2027, month, 1), 500.00) for month in range(1, 9)]
        for case, day, reference in (("posted in November", NOV_DAY, NOV_DAY), ("late line of October", OCT_20, NOV)):
            with self.subTest(case=case), self._isolated():
                self._close(SEP, threshold=0)
                self._close(OCT, threshold=0)
                bill = self._rule_policy(date_from=SEP, date_to=date(2027, 8, 31), day=day)
                quotas = self._suite(bill, self.acc_consulting)
                self.assertEqual(self._quotas(quotas), [(reference, 1500.00)] + later, "three quotas in November, then one a month")
                self.assertEqual(set(quotas.mapped("cmc_reference_date")), {reference}, "the reference date of the journal item")
                self.assertEqual(
                    self._figures(NOV),
                    {"gl": 6000.00, "classified": 1500.00, "queue": 0.00, "excluded": 0.00, "deferred": 4500.00, "difference": 0.00},
                    "November",
                )
                self.assertEqual(self._figures(OCT)["classified"], 0.00, "I1: closed October receives nothing")

    # ---- 4. what is not spread: the queue and the exclusion -------------------------------------------------------------

    def test_queue_line_not_spread_then_spread_when_classified(self):
        # DL-095: 63.10 has no rule: the policy waits in the queue whole (one item of 6,000.00 at 15/11, «no rule»), nothing
        # deferred. The Controller adds R-031 to SG and applies the reclassification of November: 12 quotas of 500.00 on SG,
        # the queue item goes, November defers 5,500.00
        bill = self._accrued_bill(6000.00)
        items = self._queue(bill)
        self.assertEqual(len(items), 1, "one queue item, not one per month")
        self.assertRecordValues(items, [{"reason": "no_rule", "amount": 6000.00, "date": NOV_DAY}])
        self.assertFalse(self._suite(bill), "no engine line")
        self.assertEqual(
            self._figures(NOV),
            {"gl": 6000.00, "classified": 0.00, "queue": 6000.00, "excluded": 0.00, "deferred": 0.00, "difference": 0.00},
            "the queue is not deferred",
        )
        self._rule("R-031", self.sg, sequence=10, account=self.acc_consulting)
        self.env["account.move.line"].with_user(self.controller)._cmc_reclassify_apply(self.company, NOV, NOV_END)
        quotas = self._suite(bill, self.acc_consulting)
        self.assertEqual(self._quotas(quotas), [(day, 500.00) for day in POLICY_DATES], "classified: 12 quotas")
        self.assertEqual(quotas.mapped("account_id"), self.sg, "on SG")
        self.assertFalse(self._queue(bill), "the item is gone")
        self.assertEqual(self._figures(NOV)["deferred"], 5500.00, "November defers 5,500.00")
        self.assertEqual(self._figures(NOV)["difference"], 0.00, "I2")

    def test_forced_line_spread(self):
        # DL-095: the Analyst forces the waiting policy to SG: the forcing is spread like a rule (12 forced quotas of 500.00)
        bill = self._accrued_bill(6000.00)
        self.assertTrue(self._queue(bill), "precondition: the policy waits in the queue")
        self._force(bill)
        quotas = self._suite(bill, self.acc_consulting)
        self.assertEqual(self._quotas(quotas), [(day, 500.00) for day in POLICY_DATES], "12 forced quotas")
        self.assertEqual(set(quotas.mapped("cmc_origin")), {"forced"}, "forced lines")
        self.assertEqual(self._figures(NOV)["deferred"], 5500.00, "November defers 5,500.00")
        self.assertEqual(self._figures(NOV)["difference"], 0.00, "I2")

    def test_excluded_line_not_spread(self):
        # DL-095: 71.01 excluded «financial» (approved): the line with accrual dates, distributed on MON by the accountant,
        # keeps one excluded analytic line of 6,000.00 at 15/11, no reference date; November: excluded 6,000.00, nothing
        # deferred, in balance
        self._map(self.acc_interest, reason="financial")
        bill = self._accrued_bill(6000.00, account=self.acc_interest, distribution=[(self.mon, 100.0)])
        lines = self._analytic(bill, self.acc_interest)
        self.assertEqual(self._quotas(lines), [(NOV_DAY, 6000.00)], "one line, not spread")
        self.assertTrue(all(lines.mapped("cmc_excluded")), "the line is excluded")
        self.assertFalse(any(lines.mapped("cmc_reference_date")), "an excluded line is no quota")
        self.assertEqual(
            self._figures(NOV),
            {"gl": 6000.00, "classified": 0.00, "queue": 0.00, "excluded": 6000.00, "deferred": 0.00, "difference": 0.00},
            "November",
        )

    def test_reclassify_preview_ignores_spread_line(self):
        # DL-095 + FS-0106 riclassificazione: a spread line whose classification did not change is not in the preview
        # (12 stored quotas are the same as one outcome of 6,000.00 on the same destination)
        bill = self._rule_policy()
        self.assertEqual(len(self._suite(bill, self.acc_consulting)), 12, "precondition: spread")
        diff = self.env["account.move.line"].with_user(self.controller)._cmc_reclassify_diff(self.company, NOV, NOV_END)
        self.assertEqual(diff, [], "nothing changed: no line in the preview")

    # ---- 5. validations ---------------------------------------------------------------------------------------------

    def test_accrual_dates_both_or_none(self):
        # DL-095: the two accrual dates go together
        for case, (date_from, date_to) in {"only from": (ACCRUAL_FROM, False), "only to": (False, ACCRUAL_TO)}.items():
            with self.subTest(case=case), self.assertRaises(ValidationError):
                self._accrued_bill(6000.00, date_from=date_from, date_to=date_to, post=False)

    def test_accrual_date_to_not_before_from(self):
        # DL-095: «al» cannot precede «dal», also when it is written on an existing line
        with self.assertRaises(ValidationError):
            self._accrued_bill(6000.00, date_from=ACCRUAL_TO, date_to=ACCRUAL_FROM, post=False)
        bill = self._accrued_bill(6000.00, post=False)
        line = self._gl_lines(bill, self.acc_consulting).with_user(self.accountant)
        with self.assertRaises(ValidationError):
            line.write({"cmc_accrual_date_to": date(2026, 10, 31)})

    def test_accrual_and_enterprise_deferred_dates_exclusive(self):
        # DL-096: a line with the Enterprise deferral (deferred_start_date) refuses the suite accrual dates, and the other way
        # round: spreading the analytic lines too would double the effect
        if "deferred_start_date" not in self.env["account.move.line"]._fields:
            self.skipTest("account_accountant not installed: no Enterprise deferral to exclude")
        deferral = {"deferred_start_date": ACCRUAL_FROM, "deferred_end_date": ACCRUAL_TO}
        with self.subTest(case="create with both"), self.assertRaises(ValidationError):
            self._accrued_bill(6000.00, post=False, **deferral)
        with self.subTest(case="deferral added to an accrued line"):
            line = self._gl_lines(self._accrued_bill(6000.00, post=False), self.acc_consulting).with_user(self.accountant)
            with self.assertRaises(ValidationError):
                line.write(deferral)
        with self.subTest(case="accrual added to a deferred line"):
            bill = self._accrued_bill(6000.00, date_from=False, date_to=False, post=False, **deferral)
            line = self._gl_lines(bill, self.acc_consulting).with_user(self.accountant)
            with self.assertRaises(ValidationError):
                line.write({"cmc_accrual_date_from": ACCRUAL_FROM, "cmc_accrual_date_to": ACCRUAL_TO})

    # ---- 6. the photograph (DL-090 + DL-097) --------------------------------------------------------------------------

    def test_close_photographs_deferred(self):
        # DL-097 / RN-033: November with the policy is in balance, so it closes; the photograph carries deferred 5,500.00
        # (baseline the same, nothing carried) and is in balance on its own; closed November reads deferred 5,500.00 from it
        self._rule_policy()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=0)
        self.assertEqual(november.state, "closed", "RN-033: AC-15 holds, the close succeeds")
        sums = self._row_sums(NOV, ("photo", "classified", "queue", "excluded", "deferred", "deferred_baseline", "deferred_carried"))
        self.assertEqual(
            sums,
            {"photo": 6000.00, "classified": 500.00, "queue": 0.00, "excluded": 0.00, "deferred": 5500.00,
             "deferred_baseline": 5500.00, "deferred_carried": 0.00},
            "the photograph holds the deferred component",
        )
        self.assertEqual(
            self._figures(NOV),
            {"gl": 6000.00, "classified": 500.00, "queue": 0.00, "excluded": 0.00, "deferred": 5500.00, "difference": 0.00},
            "closed November reads its photograph",
        )
        self.assertEqual(self._figures(DEC)["deferred"], -500.00, "December receives its quota")
        self._assert_balanced(POLICY_MONTHS, "I2")

    def test_repost_keeps_ac15_in_every_window(self):
        # DL-090 + DL-097 (RN-028 with accrual): the policy is reposted at 7,200.00.
        # - reopened November, then repost: the line lives in November again, 12 quotas of 600.00, November defers 6,600.00,
        #   December -600.00; re-closing November photographs it in balance;
        # - repost while November is closed (it lives in December, DL-080), then reopen: November never moves (I1), every
        #   month and the whole accrual window stay in balance (I2), I3
        for case in ("reopen then repost", "repost closed then reopen"):
            with self.subTest(case=case), self._isolated():
                bill = self._rule_policy()
                self._close(OCT, threshold=0)
                november = self._close(NOV, threshold=0)
                photo = self._figures(NOV)
                if case == "reopen then repost":
                    november.with_user(self.controller).action_reopen("F2G riapertura di novembre")
                    self._draft(bill, price=7200.00).action_post()
                    self.assertEqual(
                        self._quotas(self._suite(bill, self.acc_consulting)), [(day, 600.00) for day in POLICY_DATES], "12 quotas of 600.00"
                    )
                    self.assertEqual(
                        self._figures(NOV),
                        {"gl": 7200.00, "classified": 600.00, "queue": 0.00, "excluded": 0.00, "deferred": 6600.00, "difference": 0.00},
                        "reopened November, live",
                    )
                    self.assertEqual(self._figures(DEC)["deferred"], -600.00, "December receives 600.00")
                    november.with_user(self.controller).action_close()
                    self.assertEqual(november.state, "closed", "RN-033: the re-close succeeds")
                    self.assertEqual(self._row_sums(NOV, ("deferred",)), {"deferred": 6600.00}, "the new photograph")
                else:
                    self._draft(bill, price=7200.00).action_post()
                    self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC, "precondition: DL-080")
                    self.assertEqual(self._figures(NOV), photo, "I1: closed November")
                    self.assertEqual(self._figures(NOV, ACCRUAL_TO)["difference"], 0.00, "I2: the whole accrual window")
                    self._assert_balanced(POLICY_MONTHS[1:], "I2 with November closed")
                    self._assert_i3()
                    november.with_user(self.controller).action_reopen("F2G riapertura di novembre")
                    self.assertEqual(self._figures(NOV), photo, "right after the reopen: the photograph")
                self.assertEqual(self._figures(NOV, ACCRUAL_TO)["difference"], 0.00, "I2: the whole accrual window")
                self._assert_balanced(POLICY_MONTHS, "I2")
                self._assert_i3()

    # ---- 6 bis. ronin round 13 (DL-101) -------------------------------------------------------------------------------

    def _december_closed_november_reopened(self):
        """The AC-14 policy; October, November and December closed; November reopened (December stays closed).
        Returns (bill, November period, the quota of closed December)."""
        bill = self._rule_policy()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=0)
        december = self._close(DEC, threshold=0)
        self.assertEqual(december.state, "closed", "precondition: December closes in balance")
        december_quota = self._suite(bill, self.acc_consulting).filtered(lambda line: line.date == DEC)
        self.assertEqual(len(december_quota), 1, "precondition: one quota in December")
        november.with_user(self.controller).action_reopen("F2G riapertura di novembre")
        self.assertEqual(november.state, "open", "precondition")
        return bill, november, december_quota

    def test_rn034_repost_with_closed_later_month(self):
        # DL-101 / RN-034: a later month holding a quota (December) is closed and the policy is reposted at 7,200.00 in the
        # reopened reference month (November). The quota of closed December is detached and reversed in January: the
        # reversal carries the reference date of the line (15/11), so November, December, January and the whole accrual
        # window stay in balance, and November closes again (today: November -500 and the close refused)
        bill, november, december_quota = self._december_closed_november_reopened()
        self._draft(bill, price=7200.00).action_post()
        reversal = december_quota.cmc_reversal_id
        self.assertTrue(reversal, "precondition: the quota of closed December is reversed (DL-021)")
        self.assertEqual(reversal.cmc_reference_date, NOV_DAY, "RN-034: the reversal keeps the reference date of the line")
        for label, (date_from, date_to) in {
            "November": (NOV, NOV_END), "December": (DEC, DEC_END), "January": (JAN_27, month_end(JAN_27)),
            "the whole accrual window": (NOV, ACCRUAL_TO),
        }.items():
            self.assertEqual(self._figures(date_from, date_to)["difference"], 0.00, "I2: %s" % label)
        self._assert_i3()
        november.with_user(self.controller).action_close()
        self.assertEqual(november.state, "closed", "RN-033: November closes again")

    def test_rn034_new_accrual_dates_with_closed_later_month(self):
        # DL-101 / RN-034: same months; the accountant writes new accrual dates (November-April, 6 quotas) on the posted
        # line, whose reference month (November) is open: the quotas are rebuilt, the one of closed December reversed;
        # November, January and the whole accrual window stay in balance
        bill, _november, _december_quota = self._december_closed_november_reopened()
        line = self._gl_lines(bill, self.acc_consulting).with_user(self.accountant)
        line.write({"cmc_accrual_date_from": ACCRUAL_FROM, "cmc_accrual_date_to": date(2027, 4, 30)})
        for label, (date_from, date_to) in {
            "November": (NOV, NOV_END), "January": (JAN_27, month_end(JAN_27)), "the whole accrual window": (NOV, ACCRUAL_TO),
        }.items():
            self.assertEqual(self._figures(date_from, date_to)["difference"], 0.00, "I2: %s" % label)
        self._assert_i3()

    def test_rn034bis_accrual_dates_refused_on_closed_reference_month(self):
        # DL-101 / RN-034 bis: the reference month of the posted policy (November) is closed: changing its accrual dates is
        # refused (DL-028), not saved without effect; the dates and closed November stay as they were
        bill = self._rule_policy()
        self._close(OCT, threshold=0)
        self._close(NOV, threshold=0)
        november = self._figures(NOV)
        line = self._gl_lines(bill, self.acc_consulting)
        for vals in ({"cmc_accrual_date_to": date(2027, 4, 30)}, {"cmc_accrual_date_from": False, "cmc_accrual_date_to": False}):
            with self.subTest(vals=vals):
                with self.assertRaises(UserError):
                    line.with_user(self.accountant).write(vals)
                self.env.invalidate_all()
                self.assertRecordValues(line, [{"cmc_accrual_date_from": ACCRUAL_FROM, "cmc_accrual_date_to": ACCRUAL_TO}])
                self.assertEqual(self._figures(NOV), november, "I1: closed November")

    # ---- 7. roles ---------------------------------------------------------------------------------------------------

    def test_analyst_reads_deferred(self):
        # FS-0106 AC-14 / DL-047: the Analyst (CdG user, no accounting right) reads the reconciliation of November with the
        # deferred 5,500.00; the accountant without a CdG group does not read it
        self._rule_policy()
        self.assertEqual(
            self._figures(NOV, user=self.analyst),
            {"gl": 6000.00, "classified": 500.00, "queue": 0.00, "excluded": 0.00, "deferred": 5500.00, "difference": 0.00},
            "the Analyst reads the deferred component",
        )
        with self.assertRaises(AccessError):
            self._figures(NOV, user=self.accountant)

    # ---- 8. cost of access ------------------------------------------------------------------------------------------

    def test_totals_queries_do_not_grow_with_accruals(self):
        # DL-097 cost of access: «deferred» is two grouped reads: reading the totals of November costs the same queries
        # with one plain bill as with eight accrued bills over 2 to 24 months (no query per quota, per line or per month)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._bill(self.acc_consulting, 100.00, day=NOV_DAY)
        AML = self.env["account.move.line"].with_user(self.controller)

        def measure():
            AML._cmc_classification_totals(self.company, NOV, NOV_END)  # warm-up: ormcache of groups and rules
            self.env.flush_all()
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                AML._cmc_classification_totals(self.company, NOV, NOV_END)
            return len(queries)

        plain = measure()
        deferred = 0.0
        for index, months in enumerate((2, 3, 4, 6, 8, 12, 15, 24)):
            self._accrued_bill(1200.00, date_to=month_end(NOV + relativedelta(months=months - 1)), day=date(2026, 11, 2 + index))
            deferred += 1200.00 - 1200.00 / months
        self.assertEqual(self._figures(NOV)["deferred"], round(deferred, 2), "precondition: the accruals are deferred")
        self.assertEqual(measure(), plain, "the reading does not grow with the accrued lines")
