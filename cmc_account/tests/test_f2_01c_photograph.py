"""DL-076/077 «fotografia salvata alla chiusura»: the general ledger balance of a closed month is stored at the close.

CONTRACT (docs/decisioni.md DL-076, DL-077, with DL-021, DL-058, DL-062, DL-069, DL-074, DL-075)
- New model ``cmc.gl.month.balance`` (system rows, no UI): company_id, month (first day of the closed month), account_id,
  day (reference date, the key of ``_cmc_window_balances``), photo, baseline, carried. CMC users read; nobody writes
  from the client (the engine writes with sudo).
- ``_cmc_take_photo(periods)`` at ``action_close`` (Actual only), ``_cmc_release(periods)`` at ``action_reopen``,
  ``_cmc_photograph_closed_months()`` at install/upgrade (closed Actual months without rows, from the live reading).
- ``account.move.line._cmc_window_balances`` keeps its signature: a closed month reads its photo; an open month reads
  live + its carried + for every closed month C whose first open month it is: live(C) + carried(C) - baseline(C) per
  account, at day = first day of C (DL-079: the mapping of the closed month; also the ``carried`` rows of a reopen).
- DL-080: at posting ``cmc_month`` is always the first open month from the month of the date (supersedes DL-069 §2).
- DL-081: the closed months feeding the open one are read by month and account, without the day.
- A difference without a journal item is not queued again: it mirrors the DL-021 analytic reversals and the DL-058 queue
  reversals already born in the first open month.
- DL-077: the DL-070 guard is gone; a line of a closed month posts again with other numbers and the difference lands in
  the first open month.

Invariants: (I1) a closed month never moves; (I2) every month is in balance (FS-0106 AC-15 difference 0); (I3) the sum of
all months is the live general ledger.

Numbers (ronin, DL-074/075/076): R-030 on 63.10 to AMM, bill of 15/11 for 1,000.00, October and November closed (threshold
0). Cancelled in December: today November (0, -1,000) and December (0, +1,000); with the photograph November (1,000, 0)
and December (-1,000, 0).
"""

from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.api import Environment
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tests.common import tagged

from odoo.addons.cmc_account.models.account_move_line import EXPENSE_TYPES
from odoo.addons.cmc_base.models.cmc_utils import month_end

from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END, F201bCommon

AUG = date(2026, 8, 1)
AUG_DAY = date(2026, 8, 14)
SEP = date(2026, 9, 1)
SEP_DAY = date(2026, 9, 15)
DEC_END = date(2026, 12, 31)
JAN_27 = date(2027, 1, 1)
JAN_27_END = date(2027, 1, 31)
# every month the tests can touch, for the sum of invariant I3
MONTHS = [date(2026, m, 1) for m in range(1, 13)] + [date(2027, 1, 1), date(2027, 2, 1)]


@tagged("post_install", "-at_install")
class TestF201cPhotograph(F201bCommon):
    """DL-076: a closed month reads the photograph saved at its close; the first open month the live plus the differences."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _totals(self, month_from, month_to, user=None, company=None):
        totals = self.env["account.move.line"].with_user(user or self.controller)._cmc_classification_totals(
            company or self.company, month_from, month_to
        )
        return {key: round(value, 2) if isinstance(value, float) else value for key, value in totals.items()}

    def _gl_diff(self, month_from, month_to=None):
        totals = self._totals(month_from, month_to or month_end(month_from))
        return (totals["gl_total"], totals["difference"])

    def _balances(self, month, account=None):
        """{(account id, reference date): balance} read by the reader of the month, zeros dropped."""
        domain = Domain("account_id.account_type", "in", EXPENSE_TYPES)
        if account:
            domain &= Domain("account_id", "=", account.id)
        sums = self.env["account.move.line"].with_user(self.controller)._cmc_window_balances(
            self.company, month, month_end(month), domain
        )
        return {(acc.id, day): round(value, 2) for (acc, day), value in sums.items() if round(value, 2)}

    def _photo(self, month, company=None, account=None):
        """The rows of the photograph of `month` (model access inside the test: the module imports without it)."""
        domain = Domain("company_id", "=", (company or self.company).id) & Domain("month", "=", month)
        if account:
            domain &= Domain("account_id", "=", account.id)
        # why sudo: the rows are checked as they are stored
        return self.env["cmc.gl.month.balance"].sudo().search(domain)

    def _photo_total(self, month, account=None):
        return round(sum(self._photo(month, account=account).mapped("photo")), 2)

    def _live_total(self):
        """I3: the live general ledger of the posted cost lines of the company."""
        # why sudo: the journal items are summed as they are
        lines = self.env["account.move.line"].sudo().search([
            ("company_id", "=", self.company.id), ("parent_state", "=", "posted"),
            ("account_id.account_type", "in", EXPENSE_TYPES),
        ])
        return round(sum(lines.mapped("balance")), 2)

    def _assert_i3(self):
        months_total = round(sum(self._totals(month, month_end(month))["gl_total"] for month in MONTHS), 2)
        self.assertEqual(months_total, self._live_total(), "I3: the sum of every month is the live general ledger")

    def _rule_bill(self, day=NOV_DAY, amount=1000.00):
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, amount, day=day)
        self.assertFalse(self._queue(bill), "precondition: the rule classifies the whole line")
        return bill

    def _november_closed(self):
        """R-030, bill of 15/11 for 1,000.00, October and November closed (threshold 0)."""
        bill = self._rule_bill()
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=0)
        return bill, november

    def _cancel(self, bill):
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        accountant_bill.button_cancel()
        self.assertEqual(bill.state, "cancel", "precondition: the accountant cancels the bill")

    def _draft(self, bill, **vals):
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        line_vals = {}
        if "price" in vals:
            line_vals["price_unit"] = vals["price"]
        if "account" in vals:
            line_vals["account_id"] = vals["account"].id
        if line_vals:
            accountant_bill.write({"invoice_line_ids": [Command.update(line.id, line_vals) for line in bill.invoice_line_ids]})
        return accountant_bill

    # ---- case 1: the close takes the photograph -------------------------------------------------------------

    def test_close_takes_photo_rows(self):
        # DL-076 case 1: closing November with the bill of 1,000.00 classified by R-030 stores the photograph of
        # (company, November, 63.10) for 1,000.00; November reads gl 1,000.00 = classified 1,000.00
        self._november_closed()
        rows = self._photo(NOV, account=self.acc_consulting)
        self.assertTrue(rows, "the close stores the photograph rows")
        self.assertEqual(round(sum(rows.mapped("photo")), 2), 1000.00)
        self.assertEqual(round(sum(rows.mapped("baseline")), 2), 1000.00, "baseline = photo at the close")
        self.assertEqual(set(rows.mapped("day")), {NOV_DAY}, "keyed by the reference date of the reader")
        totals = self._totals(NOV, NOV_END)
        self.assertEqual((totals["gl_total"], totals["classified"], totals["difference"]), (1000.00, 1000.00, 0.00))

    # ---- case 2: RN-020 cancel ---------------------------------------------------------------------------------

    def test_rn020_cancel_lands_in_first_open_month(self):
        # DL-076 / RN-020: the bill of closed November cancelled in December: November stays (1,000, 0); December reads
        # the difference -1,000.00, mirrored by the DL-021 reversal (classified -1,000.00), in balance
        bill, _november = self._november_closed()
        self._cancel(bill)
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        december = self._totals(DEC, DEC_END)
        self.assertEqual((december["gl_total"], december["classified"], december["difference"]), (-1000.00, -1000.00, 0.00))
        # DL-079: the difference is keyed at the first day of the closed month it comes from (its mapping)
        self.assertEqual(self._balances(DEC), {(self.acc_consulting.id, NOV): -1000.00}, "at the first day of November")
        self.assertFalse(self._queue(bill).filtered(lambda item: item.date >= DEC), "a difference without a line is not queued")
        self._assert_i3()

    # ---- case 3: RN-020 line deleted and recreated ------------------------------------------------------------

    def test_rn020_recreated_line_nets_in_first_open_month(self):
        # DL-076 / RN-020: in draft the line is deleted and recreated at 1,500.00, then posted: November unchanged;
        # December gl +500 (-1,000 difference + 1,500 new line) and classified +500, in balance
        bill, _november = self._november_closed()
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        old = bill.invoice_line_ids
        accountant_bill.write({"invoice_line_ids": [
            Command.delete(old.id),
            Command.create({"name": "F2C recreated", "quantity": 1.0, "price_unit": 1500.00,
                            "account_id": self.acc_consulting.id, "tax_ids": [Command.clear()]}),
        ]})
        accountant_bill.action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        december = self._totals(DEC, DEC_END)
        self.assertEqual((december["gl_total"], december["classified"], december["difference"]), (500.00, 500.00, 0.00))
        self._assert_i3()

    # ---- case 4: ex DL-070, the different numbers post --------------------------------------------------------

    def test_dl077_repost_with_different_amount_lands_difference(self):
        # DL-077: 1,000.00 -> 1,500.00 on the line of closed November posts (no guard); November unchanged, December
        # gl +500 and in balance; DL-080: the reposted line lives in the first open month (December)
        bill, _november = self._november_closed()
        self._draft(bill, price=1500.00).action_post()
        self.assertEqual(bill.state, "posted", "DL-077: no guard")
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC, "DL-080: the first open month")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        self.assertEqual(self._gl_diff(DEC), (500.00, 0.00), "December: the difference, in balance")
        # DL-079/080: the difference of November (-1,000) at its first day, the line of 1,500 at the first of December
        self.assertEqual(self._balances(DEC), {(self.acc_consulting.id, NOV): -1000.00, (self.acc_consulting.id, DEC): 1500.00})
        self._assert_i3()

    def test_dl077_repost_with_different_account_lands_difference(self):
        # DL-077: the line of closed November moved from 63.10 to 63.11 posts; November unchanged; December reads
        # -1,000 on 63.10 and +1,000 on 63.11, in balance
        self._map(self.acc_consulting_tax, self.n_con)
        bill, _november = self._november_closed()
        self._draft(bill, account=self.acc_consulting_tax).action_post()
        self.assertEqual(bill.state, "posted", "DL-077: no guard")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        self.assertEqual(
            # DL-079/080: the difference of November on 63.10 at its first day, the moved line in December on 63.11
            self._balances(DEC), {(self.acc_consulting.id, NOV): -1000.00, (self.acc_consulting_tax.id, DEC): 1000.00},
        )
        self.assertEqual(self._gl_diff(DEC), (0.00, 0.00), "December in balance")
        self._assert_i3()

    # ---- case 5: draft across the close (DL-074) ---------------------------------------------------------------

    def test_draft_across_close_same_numbers_photo(self):
        # DL-074 + DL-076: October closed; the bill of 15/11 is in draft while November closes: the photograph of
        # November has no bill; posted unchanged it lives in December; November never moves, every month in balance
        self._close(OCT, threshold=0)
        bill = self._rule_bill()
        accountant_bill = self._draft(bill)
        self._close(NOV, threshold=0)
        self.assertEqual(self._photo_total(NOV, self.acc_consulting), 0.00, "the photograph of November has no bill")
        accountant_bill.action_post()
        self.assertEqual(self._gl_diff(NOV), (0.00, 0.00), "I1")
        self.assertEqual(self._gl_diff(DEC), (1000.00, 0.00), "December in balance")
        self._assert_i3()

    def test_draft_across_close_different_numbers_photo(self):
        # DL-074 + DL-076: first close of the company while the bill of 15/10 is in draft, raised to 1,500.00 and
        # posted: October photograph 0, November gl 1,500 in balance
        bill = self._rule_bill(day=OCT_DAY)
        accountant_bill = self._draft(bill, price=1500.00)
        self._close(OCT, threshold=0)
        self.assertEqual(self._photo_total(OCT, self.acc_consulting), 0.00, "the photograph of October has no bill")
        accountant_bill.action_post()
        self.assertEqual(self._gl_diff(OCT), (0.00, 0.00), "I1")
        self.assertEqual(self._gl_diff(NOV), (1500.00, 0.00), "November in balance")
        self._assert_i3()

    # ---- case 6: RN-021 (ronin round 7) ---------------------------------------------------------------------

    def test_rn021_line_of_closed_month_in_draft_across_next_close(self):
        # DL-075/076 / RN-021: threshold 0; bill of 15/10 for 1,000.00 classified, October closed; reset in November
        # (+ a 200.00 line), November closes while it is a draft, posted in December. Today: November (0, +1,000) and
        # December (200, -1,000). With the photograph every month is in balance and each closed month keeps its photo
        bill = self._rule_bill(day=OCT_DAY)
        self._close(OCT, threshold=0)
        october = self._gl_diff(OCT, OCT_END)
        self.assertEqual(october, (1000.00, 0.00), "precondition: October photographs the bill")
        accountant_bill = self._draft(bill)
        accountant_bill.write({"invoice_line_ids": [Command.create({
            "name": "F2C 200", "quantity": 1.0, "price_unit": 200.00, "account_id": self.acc_consulting.id,
            "tax_ids": [Command.clear()],
        })]})
        self.assertEqual(self._gl_diff(NOV), (-1000.00, 0.00), "the draft: the difference of October lands in November")
        self._close(NOV, threshold=0)
        november = self._gl_diff(NOV)
        self.assertEqual(november, (-1000.00, 0.00), "November photographs the difference")
        accountant_bill.action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(self._gl_diff(OCT), october, "I1: October")
        self.assertEqual(self._gl_diff(NOV), november, "I1: November")
        self.assertEqual(self._gl_diff(DEC), (1200.00, 0.00), "December: +1,000 difference of October and the 200 line")
        self._assert_i3()

    # ---- case 7: chain of closes --------------------------------------------------------------------------------

    def test_chain_difference_absorbed_by_next_close(self):
        # DL-076: November closed, bill cancelled in December (-1,000 in December), December closed: its photograph
        # holds -1,000; the November bill posted again in January lands in January, December does not move
        bill, _november = self._november_closed()
        self._cancel(bill)
        self._close(DEC, threshold=0)
        self.assertEqual(self._photo_total(DEC, self.acc_consulting), -1000.00, "December photographs the difference")
        december = self._gl_diff(DEC)
        self.assertEqual(december, (-1000.00, 0.00))
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        accountant_bill.action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: November")
        self.assertEqual(self._gl_diff(DEC), december, "I1: December")
        self.assertEqual(self._gl_diff(JAN_27, JAN_27_END), (1000.00, 0.00), "January: the new difference, in balance")
        self._assert_i3()

    # ---- case 8: reopen ---------------------------------------------------------------------------------------------

    def test_reopen_keeps_photo_then_reads_live(self):
        # DL-076 reopen: November closed, bill cancelled in December, November reopened: November still reads 1,000
        # (its detached analytic lines), December keeps -1,000 (carried); closed again, November photographs 1,000
        bill, november = self._november_closed()
        self._cancel(bill)
        november.with_user(self.controller).action_reopen("F2C riapertura di novembre")
        self.assertEqual(november.state, "open", "precondition")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "right after reopen November reads its photograph")
        self.assertEqual(self._gl_diff(DEC), (-1000.00, 0.00), "December keeps the difference")
        # DL-079: the carried difference keeps the first day of the month it comes from
        self.assertEqual(self._balances(DEC), {(self.acc_consulting.id, NOV): -1000.00}, "carried at the first day of November")
        self._assert_i3()
        november.with_user(self.controller).action_close()
        self.assertEqual(november.state, "closed")
        self.assertEqual(self._photo_total(NOV, self.acc_consulting), 1000.00, "the new photograph")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00))
        self.assertEqual(self._gl_diff(DEC), (-1000.00, 0.00))
        self._assert_i3()

    # ---- case 9: install / upgrade --------------------------------------------------------------------------------

    def test_install_photographs_closed_months(self):
        # DL-077 / RN-018: a closed month without rows is photographed from the live reading; a second call is a no-op
        self._november_closed()
        Balance = self.env["cmc.gl.month.balance"].sudo()

        def snapshot():
            return sorted(
                (row.account_id.id, row.day, round(row.photo, 2), round(row.baseline, 2), round(row.carried, 2))
                for row in self._photo(NOV)
            )

        before = snapshot()
        self.assertTrue(before, "precondition: the close photographed November")
        self._photo(NOV).unlink()
        Balance._cmc_photograph_closed_months()
        self.assertEqual(snapshot(), before, "rebuilt equal to the live reading")
        count = Balance.search_count([("company_id", "=", self.company.id)])
        Balance._cmc_photograph_closed_months()
        self.assertEqual(Balance.search_count([("company_id", "=", self.company.id)]), count, "idempotent")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00))

    # ---- case 10: cost of access ------------------------------------------------------------------------------------

    def test_open_month_reading_does_not_grow_with_closed_months(self):
        # DL-062/076 cost of access: the first open month sums the differences of every closed month that feeds it;
        # reading December costs the same queries with 1 or 4 closed months feeding it (set-based, no query per month)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bills = {month: self._bill(self.acc_consulting, 100.00, day=day)
                 for month, day in ((AUG, AUG_DAY), (SEP, SEP_DAY), (OCT, OCT_DAY), (NOV, NOV_DAY))}
        AML = self.env["account.move.line"].with_user(self.controller)

        def measure():
            AML._cmc_classification_totals(self.company, DEC, DEC_END)  # warm-up: ormcache of groups and rules
            self.env.flush_all()
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                AML._cmc_classification_totals(self.company, DEC, DEC_END)
            return len(queries)

        self._close(NOV, threshold=0)
        self._cancel(bills[NOV])
        one = measure()
        self.assertEqual(self._gl_diff(DEC), (-100.00, 0.00), "precondition: one difference in December")
        for month in (AUG, SEP, OCT):
            self._close(month, threshold=0)
        for month in (AUG, SEP, OCT):
            self._cancel(bills[month])
        four = measure()
        self.assertEqual(self._gl_diff(DEC), (-400.00, 0.00), "four differences land in December")
        self.assertEqual(four, one, "the reading of the open month does not grow with the closed months")

    # ---- case 11: multi-company ---------------------------------------------------------------------------------------

    def test_close_does_not_photograph_other_company(self):
        # DL-076 multi-company: closing November of the company does not store rows for another company; its reading
        # does not change
        data = self.setup_other_company(name="F2C other")
        other = data["company"]
        move = self.env["account.move"].with_company(other).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": NOV_DAY, "date": NOV_DAY,
            "journal_id": data["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create({"name": "F2C other", "quantity": 1, "price_unit": 700.00,
                                                 "tax_ids": [Command.clear()], "account_id": data["default_account_expense"].id})],
        })
        move.action_post()
        AML = self.env["account.move.line"].sudo()
        other_before = AML._cmc_classification_totals(other, NOV, NOV_END)
        self._november_closed()
        self.assertTrue(self._photo(NOV), "the company is photographed")
        self.assertFalse(self._photo(NOV, company=other), "no row for the other company")
        self.assertEqual(AML._cmc_classification_totals(other, NOV, NOV_END), other_before, "the other company reads live")

    # ---- case 12: security ----------------------------------------------------------------------------------------------

    def test_cmc_users_read_totals_of_closed_month(self):
        # DL-076 / DL-047: Analyst and Controller read the totals of a closed month and the photograph rows
        self._november_closed()
        for user in (self.analyst, self.controller):
            totals = self._totals(NOV, NOV_END, user=user)
            self.assertEqual((totals["gl_total"], totals["difference"]), (1000.00, 0.00), user.login)
            self.assertTrue(self.env["cmc.gl.month.balance"].with_user(user).search_count([]), user.login)

    def test_nobody_writes_photo_from_client(self):
        # DL-076: system rows: the Controller cannot create, write or unlink them; the accountant cannot read them
        self._november_closed()
        row = self._photo(NOV)[:1]
        self.assertTrue(row, "precondition")
        Balance = self.env["cmc.gl.month.balance"].with_user(self.controller)
        with self.assertRaises(AccessError):
            Balance.create({"company_id": self.company.id, "month": DEC, "account_id": self.acc_consulting.id,
                            "day": DEC, "photo": 1.0, "baseline": 1.0, "carried": 0.0})
        with self.assertRaises(AccessError):
            row.with_user(self.controller).write({"photo": 1.0})
        with self.assertRaises(AccessError):
            row.with_user(self.controller).unlink()
        with self.assertRaises(AccessError):
            self.env["cmc.gl.month.balance"].with_user(self.accountant).search_count([])
        self.assertEqual(self._photo_total(NOV), 1000.00, "the photograph is untouched")

    # ---- DL-079 / RN-022: a difference is classified with the mapping of its closed month ---------------------------

    def _exclude_from_december(self):
        """The mapping of 63.10 ends on 30/11; from 01/12 63.10 is excluded (extraordinary), approved by the Controller."""
        # why sudo: the mapping of setUp is looked up as it is stored
        old = self.env["cmc.account.mapping"].sudo().search([
            ("company_id", "=", self.company.id), ("account_id", "=", self.acc_consulting.id),
        ])
        self.assertEqual(len(old), 1, "precondition: one mapping of 63.10")
        old.with_user(self.controller).date_to = NOV_END
        self._map(self.acc_consulting, reason="extraordinary", date_from=DEC)

    def test_dl079_cancel_difference_uses_mapping_of_closed_month(self):
        # DL-079 / RN-022: bill of closed November cancelled in December, 63.10 excluded from 01/12 with the old mapping
        # ending 30/11: the -1,000 difference comes from November, so it is classified with November's mapping (mapped),
        # mirroring the DL-021 reversal: December gl -1,000 = classified -1,000, excluded 0, difference 0 (ronin: +1,000)
        bill, _november = self._november_closed()
        self._cancel(bill)
        self._exclude_from_december()
        december = self._totals(DEC, DEC_END)
        self.assertEqual(
            (december["gl_total"], december["classified"], round(sum(december["excluded"].values()), 2), december["difference"]),
            (-1000.00, -1000.00, 0.00, 0.00),
        )
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        self._assert_i3()

    # ---- DL-080 / RN-023: a reposted line takes the first open month from its date -----------------------------------

    def test_dl080_repost_lands_line_in_first_open_month_and_reclassifies(self):
        # DL-080 / RN-023 (a): the November bill reposted at 1,500 in December lives in December; a rule R-031 -> SG valid
        # from 01/12 finds it in the reclassification of December; applied, December stays in balance (I2)
        bill, _november = self._november_closed()
        self._draft(bill, price=1500.00).action_post()
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual(line.cmc_month, DEC, "DL-080: the first open month from November")
        self._rule("R-031", self.sg, sequence=10, account=self.acc_consulting, date_from=DEC)
        AML = self.env["account.move.line"].with_user(self.controller)
        proposed = [row["move_line_id"] for row in AML._cmc_reclassify_diff(self.company, DEC, DEC_END)]
        self.assertIn(line.id, proposed, "the reclassification of December proposes the reposted line")
        AML._cmc_reclassify_apply(self.company, DEC, DEC_END)
        reborn = self._suite(bill, self.acc_consulting).filtered(lambda row: row.amount < 0)
        self.assertEqual((reborn.account_id, round(sum(reborn.mapped("amount")), 2)), (self.sg, -1500.00), "R-031 routes it to SG")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        self.assertEqual(self._gl_diff(DEC), (500.00, 0.00), "I2: December in balance after the reclassification")
        self._assert_i3()

    def test_dl080_repost_with_exclusion_from_december_in_balance(self):
        # DL-080 + DL-079 / RN-023 (b): the November bill reposted at 1,500, then 63.10 excluded from 01/12: the line of
        # December is excluded by the approval, the -1,000 difference keeps November's mapping: December gl 500, in
        # balance (ronin: difference -500)
        bill, _november = self._november_closed()
        self._draft(bill, price=1500.00).action_post()
        self._exclude_from_december()
        self.assertEqual(self._gl_diff(DEC), (500.00, 0.00), "December in balance")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        self._assert_i3()

    def test_dl080_repost_same_numbers_takes_first_open_month(self):
        # DL-080 / RN-023 (c): the November bill reposted with the same numbers lives in December; the photograph of
        # November does not change; December reads gl 0 (live 1,000 - difference 1,000) and classified 0, in balance
        bill, _november = self._november_closed()

        def photo():
            return sorted((row.account_id.id, row.day, round(row.photo, 2)) for row in self._photo(NOV))

        before = photo()
        self._draft(bill).action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC, "DL-080: the first open month")
        self.assertEqual(photo(), before, "the photograph of November is unchanged")
        self.assertEqual(self._gl_diff(NOV), (1000.00, 0.00), "I1: closed November does not move")
        december = self._totals(DEC, DEC_END)
        self.assertEqual((december["gl_total"], december["classified"], december["difference"]), (0.00, 0.00, 0.00))
        self._assert_i3()

    # ---- DL-081 / RN-024: the cost of the reading does not grow with the days of the history --------------------------

    def _november_with_days(self, days):
        """R-030 and one bill per day of November (1..days), amounts all different; November closed (threshold 0)."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        for day in range(1, days + 1):
            self._bill(self.acc_consulting, 100.00 + day, day=date(2026, 11, day))
        return self._close(NOV, threshold=0)

    def _more_november_days(self, november, days, reopen=()):
        """Reopen (later months first), add the bills of the days 2..days of November, close November again."""
        for period in (*reopen, november):
            period.with_user(self.controller).action_reopen("F2C altre fatture di novembre")
        for day in range(2, days + 1):
            self._bill(self.acc_consulting, 100.00 + day, day=date(2026, 11, day))
        november.with_user(self.controller).action_close()
        self.assertEqual(november.state, "closed", "precondition")
        self.assertEqual(self._gl_diff(NOV), (round(sum(100.00 + day for day in range(1, days + 1)), 2), 0.00), "precondition")

    def _feeder_read(self):
        """(rows fetched, queries) of the reading of open December, fed by closed November."""
        AML = self.env["account.move.line"].with_user(self.controller)
        domain = Domain("account_id.account_type", "in", EXPENSE_TYPES)
        AML._cmc_window_balances(self.company, DEC, DEC_END, domain)  # warm-up: ormcache of groups and rules
        self.env.flush_all()
        self.env.invalidate_all()
        fetched = []
        execute_query = Environment.execute_query

        def counting(env, query):
            rows = execute_query(env, query)
            # only the reads of the ledger and of the photograph: the flush of _capture_queries may read users/partners
            # for the bus, depending on what is pending (orchestrator, measurement artefact)
            if any(table in query.code for table in ("account_move_line", "cmc_gl_month_balance")):
                fetched.append(len(rows))
            return rows

        # every ORM read (search, _read_group, raw execute_query) goes through Environment.execute_query
        with patch.object(Environment, "execute_query", counting), self._capture_queries() as queries:
            AML._cmc_window_balances(self.company, DEC, DEC_END, domain)
        return sum(fetched), len(queries)

    def test_dl081_feeder_read_does_not_grow_with_days(self):
        # DL-081 / RN-024 cost of access: the closed months that feed the open one are read grouped by month and account,
        # without the day: reading December fetches as many rows with 1 bill as with 10 bills on 10 different days of
        # closed November, same account (today: one live group and one photograph row per day)
        november = self._november_with_days(1)
        one = self._feeder_read()
        self._more_november_days(november, 10)
        ten = self._feeder_read()
        self.assertEqual(ten[1], one[1], "the queries are constant")
        self.assertEqual(ten[0], one[0], "the rows read do not grow with the days of the closed month")

    def test_dl081_second_close_writes_baseline_only_where_it_changes(self):
        # DL-081 / RN-024: closing December absorbs closed November (its baseline): unchanged rows are not written; the
        # UPDATE statements on the photograph do not grow with the days of November (1 vs 10 different amounts)
        november = self._november_with_days(1)
        december = self._period(DEC)

        def close_december():
            with self._capture_queries() as queries:
                december.with_user(self.controller).action_close()
            self.assertEqual(december.state, "closed", "precondition")
            return sum(1 for query in queries if 'UPDATE "cmc_gl_month_balance"' in query)

        one = close_december()
        self._more_november_days(november, 10, reopen=(december,))
        ten = close_december()
        self.assertEqual(ten, one, "no write on the rows of November whose baseline does not change")
