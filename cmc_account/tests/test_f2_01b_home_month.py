"""DL-062 «il mese di casa è memorizzato» (ronin RN-011) and DL-063 «cancello di chiusura con le differenze negative»
(ronin RN-012).

CONTRACT (docs/decisioni.md DL-062, DL-063)
- DL-062: ``account.move.line.cmc_month`` (Date, first day of the month, indexed) is written by the engine when the
  line is posted: the first month open for the Actual of the company from the month of its date. Profit and loss
  lines only (cost and revenue); a balance sheet line has no home month. It never changes while its month is closed;
  it is computed again only when the entry goes back to draft and is posted again. ``_cmc_reference_months`` reads
  it; completeness, totals and the reclassification diff are a ``_read_group`` on ``cmc_month``: no walk back over
  the closed months, one view of the month (DL-061 superseded).
- Scenarios that stay green: A (late line without traces: closing November does not move it to December); B
  (redistribution to 100% after the close: November unchanged, December in balance); the query budget of the readers
  does not grow with the closed months.
- DL-063: the unclassified amount of a month is ``Σ max(0, Σ items of the line)``, line by line: a negative item
  («differenza su chiusura», DL-058) neither blocks the close nor offsets the items of other lines. The forcing of a
  negative item is refused (UserError).

Numbers (ronin probe RN-011/012, 21/12): October closed (threshold 0), bill of 28/10 for 1,000.00 on 66.99.
A: 71.01 excluded «financial», no trace at all -> November gl 1,000.00 excluded 1,000.00 before and after its close;
today after the close November reads gl 0.00 and December 1,000.00.
B: 66.99 mapped on N.OND.01 + R-099 to AMM, 60% on C-101 -> 600.00 core + 400.00 rule in November; November closed at
threshold 0; distribution brought to 100%: today November reads difference -1,000.00 and December +1,000.00.
DL-058 case 9: residue 400.00 in November closed with a tolerance of 500.00, distribution to 100% -> -400.00 item in
December; today December cannot close («Unclassified: 400.00», absolute value) and the -400.00 item can be forced.
Scenario 2: plus a bill of 10/12 for 400.00 not classified -> today December closes (-400 + 400 = 0).
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, F201bCommon

SEP = date(2026, 9, 1)
DEC_DAY = date(2026, 12, 10)
DEC_END = date(2026, 12, 31)
VOLUME = 25  # lines per month in the query budget fixture


def _rounded(totals):
    """The totals of the classification rounded to the cent."""
    return {
        key: ({k: round(v, 2) for k, v in value.items()} if isinstance(value, dict) else round(value or 0.0, 2))
        for key, value in totals.items()
    }


@tagged("post_install", "-at_install")
class TestF201bHomeMonth(F201bCommon):
    """DL-062: the month a journal item lives in is a stored fact; DL-063: a negative difference is not unclassified."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _totals(self, month_from, month_to):
        return self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, month_from, month_to)

    def _items(self, bill):
        return sorted((item.date.replace(day=1), round(item.amount, 2)) for item in self._queue(bill))

    def _redistribute(self, bill, account, percentage):
        # the accountant changes the distribution of the posted line after the close
        self._gl_lines(bill, account).with_user(self.accountant).write({"analytic_distribution": {str(self.c101.id): percentage}})

    def _residue_in_closed_november(self):
        """DL-058 case 8/9: 400.00 residue of the late line on 01/11, November closed with a tolerance of 500.00."""
        self._map(self.acc_other, self.n_ond)
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1000.00, day=OCT_28, distribution=[(self.c101, 60)])
        self.assertEqual(self._items(bill), [(NOV, 400.00)], "precondition: the residue waits in November")
        self._close(NOV, threshold=500.00)
        return bill

    def _case9(self):
        """DL-058 case 9: distribution brought to 100% after the close of November. DL-090: no -400.00 item any more, the
        stale item of November is archived and December reads queue -400.00 from the photograph."""
        bill = self._residue_in_closed_november()
        self._redistribute(bill, self.acc_other, 100)
        self.assertEqual(self._items(bill), [], "precondition: DL-090, no mirror item")  # DL-090
        self.assertEqual(self._archived(bill), [(NOV, 400.00)], "precondition: DL-090, archived")  # DL-090
        self.assertEqual(round(self._totals(DEC, DEC_END)["queue"], 2), -400.00, "precondition: DL-090")  # DL-090
        return bill

    # ---- DL-062: the field is written at posting -------------------------------------------------------

    def test_dl062_november_line_home_month(self):
        # DL-062: a cost line of 15/11 (November open) lives in November
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV)

    def test_dl062_late_line_home_month_is_first_open(self):
        # DL-062: a cost line of 28/10 posted with October closed lives in November, the first open month
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV)

    def test_dl062_revenue_line_home_month(self):
        # DL-062: «righe di costo e ricavo»: the revenue line of an invoice of 15/11 lives in November too
        invoice = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": NOV_DAY, "date": NOV_DAY,
            "invoice_line_ids": [Command.create({
                "name": "F2B revenue", "quantity": 1.0, "price_unit": 700.00,
                "account_id": self.company_data["default_account_revenue"].id, "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        self.assertEqual(self._gl_lines(invoice, self.company_data["default_account_revenue"]).cmc_month, NOV)

    def test_dl062_balance_sheet_lines_have_no_home_month(self):
        # DL-062: only cost and revenue lines get a home month: the payable of the bill has none
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        others = self._gl_lines(bill) - self._gl_lines(bill, self.acc_consulting)
        self.assertTrue(others, "precondition: the bill has a counterpart line")
        self.assertEqual(set(others.mapped("cmc_month")), {False})

    def test_dl062_home_month_unchanged_after_its_close(self):
        # DL-062: the home month never changes while it is closed: October line classified, October closed -> October
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 2000.00, day=OCT_DAY, partner=self.partner_gamma)
        line = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual(line.cmc_month, OCT)
        self._close(OCT, threshold=0)
        line.invalidate_recordset()
        self.assertEqual(line.cmc_month, OCT)

    def test_dl062_late_line_home_month_unchanged_after_close_of_november(self):
        # DL-062: the late line lives in November; closing November does not move it
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self._close(NOV, threshold=10 ** 9)
        line = self._gl_lines(bill, self.acc_consulting)
        line.invalidate_recordset()
        self.assertEqual(line.cmc_month, NOV)

    def test_dl062_recomputed_on_repost_with_new_date(self):
        # DL-062: «si ricalcola solo quando la registrazione torna in bozza e viene registrata di nuovo»: the bill of
        # 15/11 is reset, dated 10/12 and posted again -> December
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        bill.with_user(self.accountant).button_draft()
        # the sequence number of November is cleared, as the accountant does to move a draft to another month
        bill.with_user(self.accountant).write({"name": "/", "invoice_date": DEC_DAY, "date": DEC_DAY})
        bill.with_user(self.accountant).action_post()
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, DEC)

    def test_dl062_recomputed_on_repost_after_reopen(self):
        # DL-062: the late line of 28/10 lives in November; October is reopened, the bill goes back to draft and is
        # posted again: its own month is open now -> October
        october = self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV, "precondition: late line")
        october.with_user(self.controller).action_reopen("F2B correzione di ottobre")
        bill.with_user(self.accountant).button_draft()
        bill.with_user(self.accountant).action_post()
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, OCT)

    # ---- DL-062 scenario A: late line without traces ---------------------------------------------------

    def test_dl062_scenario_a_traceless_late_line_stays_in_november(self):
        # DL-062 scenario A / RN-011: the late excluded line has no analytic line and no queue item; closing November
        # must not move it to December (today: November gl 0.00, December gl 1,000.00 after the close)
        self._map(self.acc_interest, reason="financial")
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_interest, 1000.00, day=OCT_28)
        self.assertFalse(self._analytic(bill, self.acc_interest), "precondition: no analytic trace")
        self.assertFalse(self._queue(bill), "precondition: no queue trace")
        november_before = _rounded(self._totals(NOV, NOV_END))
        self.assertEqual(november_before["gl_total"], 1000.00, "precondition: the late line counts in November")
        self.assertEqual(november_before["excluded"], {"financial": 1000.00})
        december_before = _rounded(self._totals(DEC, DEC_END))
        self._close(NOV, threshold=0)
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closing November moves nothing")
        self.assertEqual(_rounded(self._totals(DEC, DEC_END)), december_before, "December does not inherit the line")
        self.assertEqual(self._gl_lines(bill, self.acc_interest).cmc_month, NOV)

    # ---- DL-062 scenario B: redistribution to 100% after the close --------------------------------------

    def test_dl062_scenario_b_redistribution_after_close(self):
        # DL-062 scenario B / RN-011: 60% core + R-099 on the 40% in November; November closed at threshold 0; the
        # distribution brought to 100% leaves November as it was and in balance, December in balance (today November
        # reads difference -1,000.00 and December +1,000.00)
        self._map(self.acc_other, self.n_ond)
        self._rule("R-099", self.amm, sequence=30, account=self.acc_other)
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1000.00, day=OCT_28, distribution=[(self.c101, 60)])
        self.assertFalse(self._queue(bill), "precondition: 600 core + 400 rule, nothing in the queue")
        self._close(NOV, threshold=0)
        november_before = _rounded(self._totals(NOV, NOV_END))
        self.assertEqual(november_before["difference"], 0.00, "precondition: November in balance at its close")
        self._redistribute(bill, self.acc_other, 100)
        november_after = _rounded(self._totals(NOV, NOV_END))
        self.assertEqual(november_after, november_before, "closed November is a photograph")
        self.assertEqual(november_after["difference"], 0.00)
        self.assertEqual(_rounded(self._totals(DEC, DEC_END))["difference"], 0.00, "December in balance")
        self.assertEqual(self._gl_lines(bill, self.acc_other).cmc_month, NOV)

    # ---- DL-062: query budget of the readers -------------------------------------------------------------

    def _reader_queries(self):
        """{reader: number of queries} of the readers of December, each measured after a warm-up (DL-050)."""
        MoveLine = self.env["account.move.line"].with_user(self.controller)
        readers = {
            "totals": lambda: MoveLine._cmc_classification_totals(self.company, DEC, DEC_END),
            "completeness": lambda: MoveLine._cmc_completeness(self.company, DEC, DEC_END),
        }
        counts = {}
        for name, reader in readers.items():
            # warm-up: the first call of the user pays once its groups, access rights and record rules (ormcache);
            # the comparison is about the closed months, so both measures start from the same warm cache
            reader()
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                reader()
            counts[name] = len(queries)
        return counts

    def test_dl062_reader_queries_do_not_grow_with_closed_months(self):
        # DL-062 / RN-011 cost of access: December read with 0 closed months and with September, October and November
        # closed right before it costs the same queries (today: the readers walk back over the closed months and read
        # their lines; ronin measured 9 -> 34 queries, 0.07 -> 0.59 s on 24,000 lines)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self.company.sudo().cmc_unclassified_threshold = 10 ** 9
        for month in (SEP, OCT, NOV, DEC):
            self._entry([(self.acc_consulting, 10.00, None)] * VOLUME, day=month.replace(day=10))
        # a December line without traces and one unmapped, so completeness has rows to read
        self._entry([(self.acc_other, 50.00, None)] * VOLUME, day=DEC_DAY)
        totals_open = _rounded(self._totals(DEC, DEC_END))
        open_counts = self._reader_queries()
        for month in (SEP, OCT, NOV):
            self._close(month)
        self.assertEqual(self.company.sudo().cmc_closed_period_count, 3, "precondition: three closed months")
        self.assertEqual(_rounded(self._totals(DEC, DEC_END)), totals_open, "December reads the same figures")
        self.assertEqual(self._reader_queries(), open_counts, "the readers do not walk back over the closed months")

    # ---- DL-063: the gate of the close with negative differences ------------------------------------------

    def test_dl063_case9_december_closes_with_a_negative_item(self):
        # DL-063 / RN-012: the -400.00 item of December is a correction, not unclassified: December closes at threshold
        # 0 (today: refused with «Unclassified: 400.00», the absolute value)
        self._case9()
        self.assertEqual(self._close(DEC, threshold=0).state, "closed")

    def test_dl063_forcing_a_negative_item_refused(self):
        # DL-063 + DL-090: the negative difference of December is no item any more (it is read from the photograph):
        # nothing to force in the queue; December is in balance and the journal item has no forced line
        bill = self._case9()
        self.assertFalse(self._queue(bill).filtered(lambda i: i.date >= DEC), "DL-090: no negative item to force")  # DL-090
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual((december["queue"], december["difference"]), (-400.00, 0.00))  # DL-090
        self.assertEqual(self._archived(bill), [(NOV, 400.00)])  # DL-090
        self.assertFalse(self._suite(bill), "no forced line on the journal item")

    def test_dl063_scenario2_negative_item_does_not_offset_another_line(self):
        # DL-063 scenario 2 / RN-012: -400.00 on the late line and +400.00 on a bill of 10/12 not classified gave 0 and
        # closed December with 400.00 unclassified: now the close is refused with «Unclassified» and 400.00
        self._case9()
        other = self._bill(self.acc_other, 400.00, day=DEC_DAY)
        self.assertEqual(self._items(other), [(DEC, 400.00)], "precondition: the new bill waits in December")
        with self.assertRaisesRegex(UserError, r"Unclassified.*400\.00"):
            self._close(DEC, threshold=0)
