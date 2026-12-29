"""DL-077 «la guardia di DL-070 sparisce»: a line of a closed control month posts again with other numbers, and the
difference lands in the first open month (ronin RN-017, redesign DL-076).

CONTRACT (docs/decisioni.md DL-076/077, with DL-028, DL-066, DL-069, DL-074)
- At posting, a cost or revenue journal item whose ``cmc_month`` is closed may change balance or account: no refusal.
  DL-080 (supersedes DL-069 §2): its home month becomes the first open month from its date; the closed month reads its photograph (``cmc.gl.month.balance``) and
  does not move; the difference (live - baseline) is read by the first open month, mirrored by the DL-021 analytic
  reversal; DL-090: the queue is photographed too, so its difference reaches the first open month through the photograph
  (no queue reversal item; the stale item of the closed month is archived), and both months are in balance.
- The same line with the same numbers posts again (DL-066), also with a moved date (DL-069).
- Reopening a month stays the Controller's (DL-028).

Numbers (ronin probe 5, P4, 21/12): R-030 on 63.10 to AMM, bill of 15/11 for 1,000.00, October and November closed; the
accountant resets it, sets 1,200.00 and posts: November stays gl 1,000.00, difference 0; December gl 200.00, classified
200.00, difference 0.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, OCT_END, F201bCommon

DEC_DAY = date(2026, 12, 10)
DEC_END = date(2026, 12, 31)
VOLUME = 2  # invoice lines of the small bill of the query budget; the large one has 5x as many

def _rounded(totals):
    """The totals of the classification rounded to the cent."""
    return {
        key: ({k: round(v, 2) for k, v in value.items()} if isinstance(value, dict) else round(value or 0.0, 2))
        for key, value in totals.items()
    }


@tagged("post_install", "-at_install")
class TestF201bClosedRepost(F201bCommon):
    """DL-077: a line of a closed control month posts again with any numbers; the difference lands in the first open month."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _totals(self, month_from, month_to):
        return _rounded(
            self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, month_from, month_to)
        )

    def _items(self, bill):
        return sorted((item.date.replace(day=1), round(item.amount, 2)) for item in self._queue(bill))

    def _rule_bill_closed(self, lines=1):
        """RN-017: R-030 on 63.10 to AMM, bill of 15/11 for 1,000.00 (per line) classified by the rule; October and
        November closed (threshold 0)."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY, lines=lines)
        self.assertFalse(self._queue(bill), "precondition: the rule classifies the whole line")
        self._close(OCT, threshold=0)
        november = self._close(NOV, threshold=0)
        return bill, november

    def _late_bill_closed(self):
        """RN-017 (queue): October closed, bill of 28/10 on 63.10 (mapped, no rule): late line, its item waits on 01/11;
        November closed with a high threshold, so the item is frozen in November."""
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV, "precondition: late line")
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: the item waits in November")
        self._close(NOV, threshold=10 ** 9)
        return bill

    def _draft(self, bill, **vals):
        """The accountant resets the bill and edits the draft: ``price``/``account`` on the invoice line, ``day`` moves
        the date (the sequence number is cleared, as the accountant does to move a draft to another month)."""
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        self.assertEqual(bill.state, "draft", "precondition: the accountant can reset the bill")
        line_vals = {}
        if "price" in vals:
            line_vals["price_unit"] = vals["price"]
        if "account" in vals:
            line_vals["account_id"] = vals["account"].id
        write = {}
        if line_vals:
            write["invoice_line_ids"] = [Command.update(line.id, line_vals) for line in bill.invoice_line_ids]
        if "day" in vals:
            write.update({"name": "/", "invoice_date": vals["day"], "date": vals["day"]})
        if write:
            accountant_bill.write(write)
        return accountant_bill

    def _assert_post_lands_in_december(self, bill, december_gl):
        """DL-077: the accountant posts; closed November is its photograph, December reads the difference, in balance."""
        november = self._totals(NOV, NOV_END)
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted", "DL-077: no guard on the numbers of a closed month")
        # DL-080: the reposted line takes the first open month from its date (December), not closed November
        self.assertEqual(self._gl_lines(bill).filtered("cmc_month").mapped("cmc_month"), [DEC], "DL-080: the first open month")
        self.assertEqual(self._totals(NOV, NOV_END), november, "closed November is a photograph")
        december = self._totals(DEC, DEC_END)
        self.assertEqual((december["gl_total"], december["difference"]), (december_gl, 0.00), "December: the difference, in balance")

    # ---- DL-077: different numbers post, the difference lands in the first open month ----------------------------

    def test_dl077_repost_with_different_amount_posts(self):
        # DL-077 / RN-017 (P4): the accountant resets the bill of 15/11 (closed November), raises 1,000.00 to 1,200.00
        # and posts: accepted; November stays gl 1,000.00 difference 0, December gl 200.00 difference 0 (today:
        # refused by the DL-070 guard)
        bill, _november = self._rule_bill_closed()
        november_before = self._totals(NOV, NOV_END)
        self.assertEqual((november_before["gl_total"], november_before["difference"]), (1000.00, 0.00), "precondition")
        self._draft(bill, price=1200.00)
        self._assert_post_lands_in_december(bill, 200.00)
        self.assertEqual(self._totals(DEC, DEC_END)["classified"], 200.00, "reversal -1,000 + new 1,200")

    def test_dl077_repost_redated_with_different_amount_posts(self):
        # DL-077 / RN-017 (Q2): the same bill moved to 10/12 and raised to 1,500.00: its home month becomes December
        # (DL-080), the photograph does not move and December reads +500 in balance
        bill, _november = self._rule_bill_closed()
        self._draft(bill, price=1500.00, day=DEC_DAY)
        self._assert_post_lands_in_december(bill, 500.00)

    def test_dl077_repost_with_different_account_posts(self):
        # DL-077 / RN-017: the same amount moved from 63.10 to 63.11 (another mapped cost account): posted; December
        # reads -1,000 on 63.10 and +1,000 on 63.11, total 0, in balance
        self._map(self.acc_consulting_tax, self.n_con)
        bill, _november = self._rule_bill_closed()
        self._draft(bill, account=self.acc_consulting_tax)
        self._assert_post_lands_in_december(bill, 0.00)

    def test_dl077_repost_late_line_with_different_amount_posts(self):
        # DL-077 / RN-017: the late line of 28/10 whose item is frozen in closed November is reset and raised to
        # 1,200.00: posted; DL-090: the item of November is archived (the photograph remembers it), the line waits in
        # December for 1,200.00, and December reads gl +200 and queue +200 (1,200 - 1,000), in balance
        bill = self._late_bill_closed()
        self._draft(bill, price=1200.00)
        self._assert_post_lands_in_december(bill, 200.00)
        self.assertEqual(self._items(bill), [(DEC, 1200.00)], "DL-090: the active item lives in December")  # DL-090
        self.assertEqual(self._archived(bill), [(NOV, 1000.00)], "DL-090: the item of November is archived")  # DL-090
        self.assertEqual(self._totals(DEC, DEC_END)["queue"], 200.00, "DL-090: live 1,200 - photograph 1,000")  # DL-090

    # ---- DL-070 + DL-066/069: the same numbers post again ----------------------------------------------------

    def test_dl070_repost_redated_same_numbers_posts(self):
        # DL-070 + DL-066/069 (regression): the same bill, same amount and account, moved to 10/12: posted; November is
        # its photograph and December is in balance
        bill, _november = self._rule_bill_closed()
        november_before = self._totals(NOV, NOV_END)
        self._draft(bill, day=DEC_DAY)
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        line = self._gl_lines(bill, self.acc_consulting)
        # DL-080: the home month is the first open month from the new date
        self.assertEqual((line.date, line.cmc_month, line.balance), (DEC_DAY, DEC, 1000.00), "DL-080: the first open month")
        self.assertEqual(self._totals(NOV, NOV_END), november_before, "closed November is a photograph")
        self.assertEqual(self._totals(DEC, DEC_END)["difference"], 0.00, "December in balance")

    def test_dl070_repost_late_line_same_numbers_posts(self):
        # DL-070 + DL-066: the late line of 28/10 (item frozen in closed November) reset and posted again with the same
        # numbers: posted, closed November does not move
        bill = self._late_bill_closed()
        november_before = self._totals(NOV, NOV_END)
        self._draft(bill)
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        # DL-080: reposted, the late line takes the first open month (December)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC, "DL-080: the first open month")
        self.assertEqual(self._totals(NOV, NOV_END), november_before, "closed November is a photograph")

    # ---- DL-028: reopened, November reads the live -------------------------------------------------------

    def test_dl070_repost_with_different_amount_after_reopen_posts(self):
        # DL-070 + DL-028: the Controller reopens November, then the accountant's 1,200.00 posts; November reads the new
        # balance and is in balance
        bill, november = self._rule_bill_closed()
        november.with_user(self.controller).action_reopen("F2B correzione della fattura di novembre")
        self.assertEqual(november.state, "open", "precondition: November reopened")
        self._draft(bill, price=1200.00)
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).balance, 1200.00)
        totals = self._totals(NOV, NOV_END)
        self.assertEqual((totals["gl_total"], totals["difference"]), (1200.00, 0.00), "reopened November in balance")

    def test_dl077_accountant_cannot_reopen_but_posts(self):
        # DL-028 + DL-077: the accountant still cannot reopen November; he does not need to: the different amount posts
        # and lands in December
        bill, november = self._rule_bill_closed()
        with self.assertRaises(AccessError):
            november.with_user(self.accountant).action_reopen("F2B tentativo del contabile")
        self.assertEqual(november.state, "closed", "precondition: still closed")
        self._draft(bill, price=1200.00)
        self._assert_post_lands_in_december(bill, 200.00)

    # ---- DL-077 cost of access: reposting in a closed month loops on the lines of the document ----------------

    def test_dl077_repost_queries_do_not_grow_with_lines(self):
        # DL-077 cost of access (ex DL-070 guard): the closed-month reading at posting runs on every line of a reposted document (a loop on lines whose number the
        # data decides). Reposting with the same numbers already grows with the lines in core (taxes, analytic
        # distribution), so the budget is relative: going from 2 to 10 lines costs the same number of extra queries
        # with November closed as with November open (the reading of the photograph is set-based, no per-line query)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

        def bills():
            warm = self._bill(self.acc_consulting, 100.00, day=NOV_DAY, lines=VOLUME)
            small = self._bill(self.acc_consulting, 100.00, day=NOV_DAY, lines=VOLUME)
            large = self._bill(self.acc_consulting, 100.00, day=NOV_DAY, lines=VOLUME * 5)
            return warm, small, large

        def measure(bill):
            bill.with_user(self.accountant).button_draft()
            self.env.flush_all()
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                bill.with_user(self.accountant).action_post()
            self.assertEqual(bill.state, "posted", "same numbers post again")
            return len(queries)

        def growth(warm, small, large):
            measure(warm)  # warm-up: ormcache of groups, rules and fields
            return measure(large) - measure(small)

        open_growth = growth(*bills())
        closed_bills = bills()
        self._close(OCT, threshold=0)
        self._close(NOV, threshold=0)
        closed_growth = growth(*closed_bills)
        self.assertEqual(closed_growth, open_growth, "the closed-month check adds no query per line")

    # ---- DL-074 / RN-019: a bill in draft across the close takes the first open month ----------------------------
    # ``button_draft`` clears ``cmc_month`` of the lines whose month is still open (written only under CMC_HOME_MONTH),
    # so the posting stamps it again from the date (DL-062/065) and skips the months closed in the meantime; a line of
    # a closed month keeps it (DL-069/070). Ronin probe 6 (21/12), today: S1 posts in closed October (October gl and
    # difference 1,500.00, November difference -1,500.00); S1b posts in closed November (November gl and difference
    # 1,000.00, December difference -1,000.00).

    def _gl_diff(self, month_from, month_to):
        totals = self._totals(month_from, month_to)
        return (totals["gl_total"], totals["difference"])

    def _rule_bill(self, day):
        """R-030 on 63.10 to AMM and a bill of ``day`` for 1,000.00 classified by the rule."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 1000.00, day=day)
        self.assertFalse(self._queue(bill), "precondition: the rule classifies the whole line")
        return bill

    def test_dl074_reset_clears_home_month_of_open_month(self):
        # DL-074 / RN-019: the reset of a bill whose month is still open forgets its home month (it is stamped again at
        # posting); the reset of a bill of a closed month keeps it (DL-069)
        self._close(OCT, threshold=0)
        bill = self._rule_bill(NOV_DAY)
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual(line.cmc_month, NOV, "precondition: posted in November")
        bill.with_user(self.accountant).button_draft()
        self.assertFalse(line.cmc_month, "November is open: the reset clears the home month")
        bill.with_user(self.accountant).action_post()
        self.assertEqual(line.cmc_month, NOV, "posted again in open November")
        self._close(NOV, threshold=0)
        bill.with_user(self.accountant).button_draft()
        self.assertEqual(line.cmc_month, NOV, "November is closed: the reset keeps the home month (DL-069)")

    def test_dl074_draft_across_first_close_with_new_amount(self):
        # DL-074 / RN-019 (S1): first close of the company. The bill of 15/10 for 1,000.00 is reset while October is
        # open; the Controller closes October (photograph: gl 0, difference 0); the accountant raises it to 1,500.00 and
        # posts: it lives in November, closed October does not move and November is in balance
        bill = self._rule_bill(OCT_DAY)
        self.assertEqual(self.company.cmc_closed_period_count, 0, "precondition: nothing closed yet")
        accountant_bill = self._draft(bill)
        self._close(OCT, threshold=0)
        october = self._gl_diff(OCT, OCT_END)
        self.assertEqual(october, (0.00, 0.00), "precondition: the photograph of October has no bill")
        accountant_bill.write({
            "invoice_line_ids": [Command.update(bill.invoice_line_ids.id, {"price_unit": 1500.00})],
        })
        accountant_bill.action_post()
        self.assertEqual(bill.state, "posted")
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual((line.date, line.cmc_month, line.balance), (OCT_DAY, NOV, 1500.00), "first open month")
        self.assertEqual(self._gl_diff(OCT, OCT_END), october, "closed October is a photograph")
        self.assertEqual(self._gl_diff(NOV, NOV_END), (1500.00, 0.00), "November in balance")

    def test_dl074_draft_across_close_same_numbers(self):
        # DL-074 / RN-019 (S1b): October already closed; the bill of 15/11 for 1,000.00 is reset while November is
        # open; the Controller closes November (photograph: gl 0, difference 0); the accountant posts it unchanged: it
        # lives in December, closed November does not move and December is in balance
        self._close(OCT, threshold=0)
        bill = self._rule_bill(NOV_DAY)
        accountant_bill = self._draft(bill)
        self._close(NOV, threshold=0)
        november = self._gl_diff(NOV, NOV_END)
        self.assertEqual(november, (0.00, 0.00), "precondition: the photograph of November has no bill")
        accountant_bill.action_post()
        self.assertEqual(bill.state, "posted")
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual((line.date, line.cmc_month, line.balance), (NOV_DAY, DEC, 1000.00), "first open month")
        self.assertEqual(self._gl_diff(NOV, NOV_END), november, "closed November is a photograph")
        self.assertEqual(self._gl_diff(DEC, DEC_END), (1000.00, 0.00), "December in balance")

    def test_dl074_repost_in_open_month_keeps_month_of_date(self):
        # DL-074 (regression): reset and posted again while its month is still open, the bill stays in the month of
        # its date, also with a new amount; November is in balance
        self._close(OCT, threshold=0)
        bill = self._rule_bill(NOV_DAY)
        self._draft(bill, price=1200.00).action_post()
        self.assertEqual(bill.state, "posted")
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual((line.cmc_month, line.balance), (NOV, 1200.00), "the month of the date")
        self.assertEqual(self._gl_diff(NOV, NOV_END), (1200.00, 0.00), "November in balance")

    def test_dl074_repost_redated_in_open_months_takes_new_month(self):
        # DL-074 (regression): reset while November is open and moved to 10/12 (December open): the bill lives in
        # December, November is empty
        self._close(OCT, threshold=0)
        bill = self._rule_bill(NOV_DAY)
        self._draft(bill, day=DEC_DAY).action_post()
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual((line.date, line.cmc_month), (DEC_DAY, DEC), "the month of the new date")
        self.assertEqual(self._gl_diff(NOV, NOV_END), (0.00, 0.00), "November without the bill")
        self.assertEqual(self._gl_diff(DEC, DEC_END), (1000.00, 0.00), "December in balance")
