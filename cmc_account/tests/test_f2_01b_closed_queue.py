"""DL-058 «il mese chiuso è una fotografia anche per la coda» (ronin RN-009/010) and DL-059 «un solo percorso».

CONTRACT (docs/decisioni.md DL-058, DL-059)
- A queue item dated in a closed month is never written nor deleted again: it is the photograph of that month.
- When the rebuild of a journal item changes its residue, the difference goes to the first open month as an item of
  its own, with its sign («differenza su chiusura di <mese>»); it is solved there (forcing, mapping, reclassification).
- The effective month of a line for a NEW write is the first open month from the month of its first trace (analytic
  lines or queue item) or, without traces, of its date. Readers of a closed month read the photograph; readers of an
  open month the photograph plus the differences.
- The approval of an exclusion rebuilds the lines through the single function (``_cmc_window_lines``), not by date.
- ``button_draft`` deletes the items of the open months only; for the closed months point 2 applies.
- DL-059: ``_cmc_completeness`` and ``_cmc_classification_totals`` give the same result with or without closed months
  (single path, or a shortcut proven equivalent by a test).
- DL-090 (supersedes points 1, 2 and 5 for the queue): the close photographs every component of AC-15; a queue item
  always lives in the reference month of its line; a stale item of a closed month is archived (``active = False``),
  never deleted nor mirrored: the difference of the queue reaches the first open month through the photograph. The
  tests assert the totals per component, I1/I2/I3, the active items and the archived ones, no more the mirror items.

Numbers (ronin RN-009/010 probe): October closed (threshold 0), bill of 28/10 for 1,000.00 on 66.99 (mapped on
N.OND.01, no rule) distributed 60% on C-101 -> 600.00 core line and a 400.00 queue item on 01/11; November closed with
a tolerance of 500.00. Then the accountant brings the distribution to 50% (difference +100.00) or 100% (-400.00), or
resets the bill to draft (-400.00). Case 7: the same bill of 1,000.00, unmapped, then an exclusion from 01/11.
"""

from datetime import date

from odoo.tests.common import tagged

from .f2_01b_common import DEC, JAN, NOV, NOV_DAY, NOV_END, OCT, OCT_28, F201bCommon

DEC_END = date(2026, 12, 31)


def _rounded(totals):
    """The totals of the classification rounded to the cent (the two paths may sum in another order)."""
    return {
        key: ({k: round(v, 2) for k, v in value.items()} if isinstance(value, dict) else round(value or 0.0, 2))
        for key, value in totals.items()
    }


@tagged("post_install", "-at_install")
class TestF201bClosedQueue(F201bCommon):
    """DL-058: a closed month keeps its queue; every later change lands, signed, in the first open month."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _totals(self, month_from, month_to):
        return self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, month_from, month_to)

    def _items(self, bill):
        """[(month, amount)] of the queue items of the bill, oldest first."""
        return sorted((item.date.replace(day=1), round(item.amount, 2)) for item in self._queue(bill))

    def _residue_in_closed_november(self):
        """RN-009/010: 400.00 residue of the late line on 01/11, November closed with a tolerance of 500.00."""
        self._map(self.acc_other, self.n_ond)
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1000.00, day=OCT_28, distribution=[(self.c101, 60)])
        self.assertEqual(self._items(bill), [(NOV, 400.00)], "precondition: the residue waits in November")
        self._close(NOV, threshold=500.00)
        return bill

    def _redistribute(self, bill, percentage):
        # the accountant changes the distribution of the posted line after the close of November
        line = self._gl_lines(bill, self.acc_other)
        line.with_user(self.accountant).write({"analytic_distribution": {str(self.c101.id): percentage}})

    # ---- case 7: exclusion approved on a late line -------------------------------------------------------

    def _late_unmapped_then_excluded(self):
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1000.00, day=OCT_28)
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: the late unmapped line waits in November")
        mapping = self._map(self.acc_other, reason="financial", date_from=NOV, approve=False)
        mapping.with_user(self.controller).action_approve()
        return bill

    def test_dl058_case7_exclusion_approval_empties_the_november_queue(self):
        # DL-058 case 7 / RN-010: the approval rebuilds the late line through the single function: its November item
        # goes away without a reclassification, and November is in balance (excluded 1,000.00, nothing in the queue)
        bill = self._late_unmapped_then_excluded()
        self.assertFalse(self._queue(bill), "the November item of the excluded late line is gone")
        november = _rounded(self._totals(NOV, NOV_END))
        self.assertEqual(november["gl_total"], 1000.00)
        self.assertEqual(november["excluded"], {"financial": 1000.00})
        self.assertEqual(november["queue"], 0.00)
        self.assertEqual(november["difference"], 0.00)

    def test_dl058_case7_completeness_of_november_clean(self):
        # DL-058 case 7: the account is covered by an approved exclusion in its effective month: no completeness row
        self._late_unmapped_then_excluded()
        rows = self.env["account.move.line"].with_user(self.controller)._cmc_completeness(self.company, NOV, NOV_END)
        self.assertFalse([row for row in rows if row["account_id"] == self.acc_other.id])

    def test_dl058_case7_november_closes(self):
        # DL-058 case 7: nothing unclassified is left in November: it closes with threshold 0
        self._late_unmapped_then_excluded()
        self.assertEqual(self._close(NOV, threshold=0).state, "closed")

    # ---- case 8: distribution brought to 50% after the close of November ----------------------------

    def test_dl058_case8_difference_goes_to_december(self):
        # DL-058 case 8 / RN-009: the 400.00 item of closed November stays; the residue now is 500.00, so a +100.00
        # item is born in December (first open month); November does not move, December is in balance
        bill = self._residue_in_closed_november()
        november_before = _rounded(self._totals(NOV, NOV_END))
        self._redistribute(bill, 50)
        # DL-090: the whole residue (500.00) lives in December, the stale 400.00 of closed November is archived
        self.assertEqual(self._items(bill), [(DEC, 500.00)])  # DL-090
        self.assertEqual(self._archived(bill), [(NOV, 400.00)])  # DL-090
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closed November is a photograph")
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual(december["queue"], 100.00)
        self.assertEqual(december["difference"], 0.00)

    def test_dl058_case8_forcing_the_difference_balances_december(self):
        # DL-058 case 8: the Analyst forces the +100.00 item of December: December has nothing left in the queue and is
        # in balance; the 400.00 item of November and the totals of November are untouched
        bill = self._residue_in_closed_november()
        november_before = _rounded(self._totals(NOV, NOV_END))
        self._redistribute(bill, 50)
        december_item = self._queue(bill).filtered(lambda item: item.date >= DEC)
        self.assertEqual(len(december_item), 1, "one difference item in December")
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "item_id": december_item.id, "destination_id": self.sg.id, "reason": "Differenza su chiusura di novembre",
        }).action_apply()
        self.assertEqual(self._items(bill), [])  # DL-090: nothing waits any more
        self.assertEqual(self._archived(bill), [(NOV, 400.00)])  # DL-090
        december = _rounded(self._totals(DEC, DEC_END))
        # DL-090: December classifies the 500.00 residue (core 600 -> 500 and forced 500: +400) and its queue reads the
        # difference of the November photograph (0 - 400.00)
        self.assertEqual((december["gl_total"], december["classified"], december["queue"]), (0.00, 400.00, -400.00))  # DL-090
        self.assertEqual(december["difference"], 0.00)
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before)

    # ---- case 9: distribution brought to 100% after the close of November ---------------------------

    def test_dl058_case9_full_distribution_reverses_in_december(self):
        # DL-058 case 9 / RN-009: no residue any more: the 400.00 item of November stays, a -400.00 item in December
        # evens it out; December is in balance, November does not move
        bill = self._residue_in_closed_november()
        november_before = _rounded(self._totals(NOV, NOV_END))
        self._redistribute(bill, 100)
        self.assertEqual(self._items(bill), [], "no residue left")  # DL-090: no mirror item
        self.assertEqual(self._archived(bill), [(NOV, 400.00)])  # DL-090
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closed November is a photograph")
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual(december["queue"], -400.00)
        self.assertEqual(december["difference"], 0.00)

    # ---- case 10: reset to draft after the close of November ----------------------------------------

    def test_dl058_case10_reset_to_draft_reverses_in_december(self):
        # DL-058 case 10 / RN-009: button_draft does not delete the item of closed November; the reversal of the item
        # (-400.00) goes to December; nothing is left in the queue overall
        bill = self._residue_in_closed_november()
        november_queue = _rounded(self._totals(NOV, NOV_END))["queue"]
        bill.with_user(self.accountant).button_draft()
        self.assertEqual(self._items(bill), [])  # DL-090: no reversal item
        self.assertEqual(self._archived(bill), [(NOV, 400.00)])  # DL-090
        self.assertEqual(_rounded(self._totals(NOV, NOV_END))["queue"], november_queue, "the November queue is a photograph")
        self.assertEqual(_rounded(self._totals(DEC, DEC_END))["queue"], -400.00, "DL-090: the difference of the photograph")  # DL-090

    def test_dl058_case10_november_items_not_writable(self):
        # DL-058 point 1: an item dated in a closed month is not modified nor deleted any more, even by the engine
        bill = self._residue_in_closed_november()
        item = self._queue(bill)
        before = (item.id, item.date, item.amount)
        self._redistribute(bill, 100)
        bill.with_user(self.accountant).button_draft()
        item = item.exists()
        self.assertTrue(item, "the November item still exists")
        self.assertEqual((item.id, item.date, item.amount), before)
        self.assertFalse(item.active, "DL-090: the stale item of closed November is archived, not deleted")  # DL-090

    # ---- DL-059: one path for completeness and totals -----------------------------------------------

    def _november_mix(self):
        """November with every outcome: rule, queue (unmapped and no rule), core distribution, approved exclusion,
        exclusion to approve, proposal."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._map(self.acc_energy, self.n_ene)
        self._map(self.acc_interest, reason="financial")
        self._map(self.acc_rent, reason="extraordinary", approve=False)
        self.env["cmc.account.mapping"].sudo().create({
            "company_id": self.company.id, "account_id": self.acc_stock_change.id, "date_from": JAN, "outcome": "mapped",
            "element_id": self.n_mat.id, "state": "proposed",
        })
        self._bill(self.acc_consulting, 2000.00, day=NOV_DAY, partner=self.partner_gamma)
        self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        self._bill(self.acc_energy, 800.00, day=NOV_DAY, distribution=[(self.c101, 60)])
        self._bill(self.acc_interest, 300.00, day=NOV_DAY)
        self._bill(self.acc_rent, 500.00, day=NOV_DAY)
        self._bill(self.acc_stock_change, 200.00, day=NOV_DAY)

    def _completeness(self):
        rows = self.env["account.move.line"].with_user(self.controller)._cmc_completeness(self.company, NOV, NOV_END)
        return sorted((row["account_id"], row["status"], round(row["amount"], 2)) for row in rows)

    def test_dl059_same_result_with_and_without_closed_months(self):
        # DL-059: closing an empty October (the company now has a closed month) changes neither the totals nor the
        # completeness of November: the two paths give the same answer
        self._november_mix()
        totals_before, completeness_before = _rounded(self._totals(NOV, NOV_END)), self._completeness()
        self.assertTrue(completeness_before, "precondition: the mix has completeness rows")
        self.assertTrue(totals_before["queue"], "precondition: the mix has a queue")
        self._close(OCT, threshold=0)
        self.assertTrue(self.company.sudo().cmc_closed_period_count, "precondition: a closed month exists")
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), totals_before)
        self.assertEqual(self._completeness(), completeness_before)
