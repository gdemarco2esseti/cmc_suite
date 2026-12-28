"""Lot C1 «prospetto di riconciliazione CoGe / CoAn» (FS-0110 §5.1, §8.1, §8.2, AC-01, 02, 04, 09, 10, 13; DL-102, DL-104,
DL-106, DL-107).

CONTRACT (docs/decisioni.md DL-102..DL-107; names proposed by the lot C1 brief, the dev implements them)
- ``cmc.coge.statement`` (TransientModel, cmc_account): ``company_id``, ``date_from``, ``date_to``, ``line_ids``;
  ``_cmc_compute_lines()`` (re)builds the lines; ``_cmc_statement_contributions(company, date_from, date_to)`` is the hook
  the bridges extend (H from cmc_mrp, L from cmc_hr_timesheet) and returns a list of line dicts; ``action_export_xlsx()``
  writes an xlsx with company, period and extraction date in the header (AC-13).
- ``cmc.coge.statement.line`` (transient): ``section`` ('cost' / 'revenue'), ``code`` ('A'..'L', 'CTRL', 'OTHER' = «Other
  analytic lines without accounting»), ``reason`` (the exclusion reason of a B row: financial / extraordinary / tax), ``name``,
  ``amount``, ``sequence``, ``res_model``, ``domain``; ``action_open_lines()`` returns an act_window on ``res_model`` with
  ``domain``.
- Rows (cost sign: a cost is positive): A = ledger of the cost accounts by date; B = approved exclusions per reason; C =
  exclusions «replaced»; D = queue; E = deferred (B2 accrual); F = A - gl_total of the window reader (positive in a closed
  month that received a late posting, AC-09; negative in the first open month that receives it, DL-090); G = classified;
  CTRL = A - (B + C + D + E + F + G) = 0; J = analytic lines of figurative nature; K = G + H + J; I = C - H. The revenue section
  reads REVENUE_TYPES through the same window reader.
- A closed month reads B..G from its photograph (I1); its drill-down includes the archived queue items (DL-106).
- Numbers: the query count does not grow with months and lines (DL-104, only `_read_group`).

What C1 can build of FS-0110 §8.1 in cmc_account alone: A 288,500.00; B 3,000.00 financial + 2,000.00 neutral; C 112,000.00
(purchases 120,000.00, stock change -8,000.00); D 1,500.00; E 0.00; F 0.00; G 170,000.00; J 10,166.67; CTRL 0.00. H is 0.00 here
(no production in this company: H is tested in cmc_mrp), so I = 112,000.00 and K = 180,166.67.
"""

import base64
import io
import re
from datetime import date

import openpyxl

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_utils import month_end

from . import test_f2_01g_accrual as accrual
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, F201bCommon

NO_LIMIT = 1e9
DEC_END = date(2026, 12, 31)
FIGURATIVE = 10166.67


@tagged("post_install", "-at_install")
class TestF201hStatement(F201bCommon):
    """FS-0110 §5.1: the statement that leads from the general ledger to the analytic total, row by row, openable."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.acc_sales = Account.create({"code": "70.01", "name": "Ricavi vendite", "account_type": "income"})
        cls.acc_gain = Account.create({"code": "79.01", "name": "Plusvalenze", "account_type": "income_other"})
        cls.outsider = new_test_user(
            cls.env, login="f2h_outsider", name="F2H Senza CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        # contract F10 point 1: journal items open only for who has the accounting rights
        cls.keeper = new_test_user(
            cls.env, login="f2h_keeper", name="F2H Analista contabile", groups="base.group_user,cmc_base.group_cmc_user,account.group_account_invoice",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    _accrued_bill = accrual.TestF201gAccrual._accrued_bill

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _statement(self, date_from=OCT, date_to=None, user=None, company=None):
        statement = self.env["cmc.coge.statement"].with_user(user or self.analyst).create({
            "company_id": (company or self.company).id, "date_from": date_from, "date_to": date_to or month_end(date_from),
        })
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _lines(statement, code, section="cost", reason=None):
        return statement.line_ids.filtered(
            lambda line: line.section == section and line.code == code and (reason is None or line.reason == reason)
        )

    def _row(self, statement, code, section="cost", reason=None):
        """The amount of a row (rows of the same code summed; 0.00 when the row is absent)."""
        return round(sum(self._lines(statement, code, section, reason).mapped("amount")), 2)

    def _rows(self, statement, codes, section="cost"):
        return {code: self._row(statement, code, section) for code in codes}

    def _open(self, line):
        """The records the row opens: the act_window of `action_open_lines`, searched as it is (domain and context)."""
        self.assertEqual(len(line), 1, "precondition: one row")
        action = line.action_open_lines()
        self.assertEqual(action.get("type"), "ir.actions.act_window", "the row opens a list")
        self.assertEqual(action.get("res_model"), line.res_model, "on the model of the row")
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: the drill-down is checked on what the domain selects, whoever reads it (the rights are tested apart)
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    def _october(self):
        """FS-0110 §8.1 October before the queue is worked (what C1 builds in cmc_account): bills by the accountant."""
        self._map(self.acc_salaries, self.n_per)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._map(self.acc_interest, reason="financial")
        self._map(self.acc_loss, reason="extraordinary")
        self._map(self.acc_materials, reason="replaced")
        self._map(self.acc_stock_change, reason="replaced")
        docs = {
            "salaries": self._bill(self.acc_salaries, 100000.00, distribution=[(self.mon, 100.0)]),
            "consulting": self._bill(self.acc_consulting, 70000.00),
            "interest": self._bill(self.acc_interest, 3000.00),
            "loss": self._bill(self.acc_loss, 2000.00),
            "materials": self._bill(self.acc_materials, 120000.00),
            "stock_change": self._entry([(self.acc_stock_change, -8000.00, None)]),
            "queue": self._bill(self.acc_other, 1500.00, day=date(2026, 10, 23)),
        }
        # J: a figurative cost of the analytic only (FS-0109 is lot E: the line is written as the generator would)
        # TODO: replace with the figurative generator of FS-0109 (lot E) when implemented
        docs["figurative"] = self.env["account.analytic.line"].create({
            "name": "F2H affitto figurativo", "account_id": self.sg.id, "amount": -FIGURATIVE, "date": OCT_DAY,
            "company_id": self.company.id, "cmc_cost_element_id": self.n_fig.id,
        })
        return docs

    # ---- 1. AC-01 / AC-02: the rows of October ----------------------------------------------------------------------

    def test_ac01_october_rows(self):
        # FS-0110 AC-01 / §8.1 (as far as C1 builds it): A 288,500; B 3,000 financial + 2,000 neutral; C 112,000; D 1,500;
        # E 0; F 0; G 170,000; J 10,166.67; I = C - H; K = G + H + J; control row 0.00
        self._october()
        statement = self._statement(OCT)
        self.assertEqual(
            self._rows(statement, ("A", "C", "D", "E", "F", "G", "J", "CTRL")),
            {"A": 288500.00, "C": 112000.00, "D": 1500.00, "E": 0.00, "F": 0.00, "G": 170000.00, "J": FIGURATIVE, "CTRL": 0.00},
            "FS-0110 §8.1 costs",
        )
        self.assertEqual(self._row(statement, "B", reason="financial"), 3000.00, "B financial management")
        self.assertEqual(self._row(statement, "B", reason="extraordinary"), 2000.00, "B extraordinary / neutral")
        self.assertEqual(self._row(statement, "B"), 5000.00, "B in total")
        self.assertNotIn("replaced", self._lines(statement, "B").mapped("reason"), "«replaced» is row C, never a B")
        h = self._row(statement, "H")
        self.assertEqual(self._row(statement, "I"), round(112000.00 - h, 2), "I = C - H")
        self.assertEqual(self._row(statement, "K"), round(170000.00 + h + FIGURATIVE, 2), "K = G + H + J")
        self.assertEqual(len(self._lines(statement, "A")), 1, "one row A: the computation does not duplicate rows")

    def test_ac01_compute_again_does_not_duplicate(self):
        # DL-104: the statement is computed at every opening; computing it twice gives the same rows, not twice the rows
        self._october()
        statement = self._statement(OCT)
        first = self._rows(statement, ("A", "B", "C", "D", "G", "K", "CTRL"))
        statement._cmc_compute_lines()
        self.assertEqual(self._rows(statement, ("A", "B", "C", "D", "G", "K", "CTRL")), first, "same rows")
        self.assertEqual(len(self._lines(statement, "A")), 1, "still one row A")

    def test_ac02_queue_forced_moves_d_into_g(self):
        # FS-0110 AC-02 / §8.2: the 1,500.00 in the queue forced on SG by the Analyst: D 0, G 171,500, K + 1,500, control 0
        docs = self._october()
        before = self._statement(OCT)
        k_before = self._row(before, "K")
        item = self._queue(docs["queue"])
        self.assertEqual(len(item), 1, "precondition: one item in the queue")
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "item_id": item.id, "destination_id": self.sg.id, "reason": "Quota associativa di categoria",
        }).action_apply()
        after = self._statement(OCT)
        self.assertEqual(self._rows(after, ("D", "G", "CTRL")), {"D": 0.00, "G": 171500.00, "CTRL": 0.00}, "FS-0110 §8.2")
        self.assertEqual(self._row(after, "K"), round(k_before + 1500.00, 2), "K grows by 1,500.00")

    def test_figurative_neither_in_a_nor_in_g(self):
        # FS-0110 §11 «I figurativi non entrano in A né in G»: the figurative line is only in J, never in OTHER
        self._october()
        statement = self._statement(OCT)
        figurative = self.env["account.analytic.line"].sudo().search([("cmc_cost_element_id", "=", self.n_fig.id)])
        self.assertEqual(self._open(self._lines(statement, "J")), figurative, "J opens the figurative line")
        self.assertEqual(self._row(statement, "OTHER"), 0.00, "the figurative line is not an «other analytic line»")

    def test_other_analytic_lines_without_accounting(self):
        # DL-104: an analytic cost without general account that no module claims goes in the explicit row OTHER (nothing
        # hidden, nothing counted twice): not in G, not in J, and the row opens it
        self._october()
        manual = self.env["account.analytic.line"].create({
            "name": "F2H costo manuale", "account_id": self.mon.id, "amount": -400.00, "date": OCT_DAY, "company_id": self.company.id,
        })
        statement = self._statement(OCT)
        self.assertEqual(self._row(statement, "OTHER"), 400.00, "the unclaimed line is in OTHER")
        self.assertEqual(self._row(statement, "G"), 170000.00, "not in G")
        self.assertEqual(self._row(statement, "J"), FIGURATIVE, "not in J")
        self.assertIn(manual, self._open(self._lines(statement, "OTHER")), "OTHER opens the line")

    def test_other_counts_in_k(self):
        # DL-104 «niente resta nascosto»: K is the total of the analytic cost, so it holds OTHER too: K = G + H + J + OTHER
        # (contract choice of the C1 tests, to be recorded as a DL: FS-0110 §5.1 writes K = G + H + J, with OTHER = 0)
        self._october()
        self.env["account.analytic.line"].create({
            "name": "F2H costo manuale", "account_id": self.mon.id, "amount": -400.00, "date": OCT_DAY, "company_id": self.company.id,
        })
        statement = self._statement(OCT)
        rows = self._rows(statement, ("G", "H", "J", "OTHER", "K"))
        self.assertEqual(rows["K"], round(rows["G"] + rows["H"] + rows["J"] + rows["OTHER"], 2), "K = G + H + J + OTHER")

    # ---- 2. AC-04 / DL-106: «vai alle righe» ----------------------------------------------------------------------------

    def test_ac04_b_financial_opens_the_journal_items(self):
        # FS-0110 AC-04: the row B «financial management» 3,000.00 opens the journal items of 71.01 of October (3,000.00);
        # from each the entry opens (move_id). Contract F10 point 1: with the accounting rights; without them, the message
        docs = self._october()
        statement = self._statement(OCT, user=self.keeper)
        line = self._lines(statement, "B", reason="financial")
        self.assertEqual(line.res_model, "account.move.line", "B opens journal items")
        items = self._open(line)
        self.assertEqual(items, self._gl_lines(docs["interest"], self.acc_interest), "the items of 71.01 of October")
        self.assertEqual(round(sum(items.mapped("balance")), 2), 3000.00, "for 3,000.00")
        self.assertEqual(items.move_id, docs["interest"], "each opens its entry")
        refused = self._lines(self._statement(OCT), "B", reason="financial")
        with self.assertRaisesRegex(UserError, "need the accounting rights"):
            refused.action_open_lines()

    def test_drilldown_a_c_d_g(self):
        # FS-0110 §8.3 / RF-INT-021: every amount opens the lines it is made of, and they add up to the row
        # (contract F10 point 1: A and C are journal items, opened by who has the accounting rights)
        docs = self._october()
        statement = self._statement(OCT, user=self.keeper)
        a = self._open(self._lines(statement, "A"))
        self.assertEqual(round(sum(a.mapped("balance")), 2), 288500.00, "A opens the cost journal items of October")
        c = self._open(self._lines(statement, "C"))
        self.assertEqual(
            c, self._gl_lines(docs["materials"], self.acc_materials) | self._gl_lines(docs["stock_change"], self.acc_stock_change),
            "C opens purchases and stock change",
        )
        d = self._open(self._lines(statement, "D"))
        self.assertEqual(d, self._queue(docs["queue"]), "D opens the queue item")
        g_line = self._lines(statement, "G")
        g = self._open(g_line)
        self.assertEqual(g_line.res_model, "account.analytic.line", "G opens analytic lines")
        self.assertEqual(round(-sum(g.mapped("amount")), 2), 170000.00, "G opens the classified analytic lines")

    def test_dl106_closed_month_d_opens_archived_items(self):
        # DL-106: October closed with 1,500.00 in the queue; the bill reset to draft archives the item of the closed month.
        # D still reads 1,500.00 (photograph) and its drill-down still finds the archived item
        bill = self._bill(self.acc_other, 1500.00, day=date(2026, 10, 23))
        item = self._queue(bill)
        self._close(OCT, threshold=NO_LIMIT)
        bill.with_user(self.accountant).button_draft()
        self.assertFalse(item.active, "precondition: the item of closed October is archived")
        statement = self._statement(OCT)
        self.assertEqual(self._row(statement, "D"), 1500.00, "D of closed October from the photograph")
        self.assertIn(item, self._open(self._lines(statement, "D")), "the drill-down includes the archived item")

    # ---- 3. AC-09 / DL-090: F and the closed month -------------------------------------------------------------------

    def test_ac09_late_posting_f_positive_in_closed_month(self):
        # FS-0110 AC-09: October closed; on 20/11 a bill of 28/10 for 1,200.00: in October F = 1,200.00, A grows by 1,200.00,
        # G does not move (I1), control row 0.00
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._bill(self.acc_consulting, 1000.00)
        self._close(OCT, threshold=NO_LIMIT)
        before = self._statement(OCT)
        self._bill(self.acc_consulting, 1200.00, day=OCT_28)
        after = self._statement(OCT)
        self.assertEqual(
            self._rows(after, ("A", "F", "G", "CTRL")),
            {"A": round(self._row(before, "A") + 1200.00, 2), "F": 1200.00, "G": self._row(before, "G"), "CTRL": 0.00},
            "AC-09",
        )

    def test_dl090_late_posting_f_negative_in_first_open_month(self):
        # DL-104 / DL-090: the late bill lives in November (first open month): November reads F = -1,200.00, G holds its
        # 1,200.00 classified there, control row 0.00
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._bill(self.acc_consulting, 1000.00)
        self._close(OCT, threshold=NO_LIMIT)
        self._bill(self.acc_consulting, 300.00, day=NOV_DAY)
        self._bill(self.acc_consulting, 1200.00, day=OCT_28)
        november = self._statement(NOV)
        self.assertEqual(
            self._rows(november, ("A", "F", "G", "CTRL")), {"A": 300.00, "F": -1200.00, "G": 1500.00, "CTRL": 0.00},
            "November receives the late bill",
        )

    def test_i1_closed_month_b_to_g_do_not_move(self):
        # DL-104 / I1: after the close, a cancelled bill and a late bill do not move B..G of October; F alone explains A
        docs = self._october()
        self._close(OCT, threshold=NO_LIMIT)
        codes = ("B", "C", "D", "E", "G")
        before = self._rows(self._statement(OCT), codes)
        self._cancel(docs["interest"])
        self._bill(self.acc_consulting, 1200.00, day=OCT_28)
        after = self._statement(OCT)
        self.assertEqual(self._rows(after, codes), before, "I1: B..G of closed October")
        self.assertEqual(self._row(after, "F"), round(1200.00 - 3000.00, 2), "F = the late bill less the cancelled one")
        self.assertEqual(self._row(after, "CTRL"), 0.00, "control row 0.00")

    def _cancel(self, bill):
        accountant_bill = bill.with_user(self.accountant)
        accountant_bill.button_draft()
        accountant_bill.button_cancel()

    # ---- 4. AC-10: E from the accrual (lot B2) -----------------------------------------------------------------------

    def test_ac10_deferred_row_e(self):
        # FS-0110 AC-10: a policy of 6,000.00 with accrual 01/11/2026-31/10/2027 posted in November: E = 5,500.00 and G
        # holds 500.00 of the policy; December: E = -500.00, G 500.00; control 0.00 in both
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._accrued_bill(6000.00)
        self.assertEqual(
            self._rows(self._statement(NOV), ("A", "E", "G", "CTRL")), {"A": 6000.00, "E": 5500.00, "G": 500.00, "CTRL": 0.00},
            "November",
        )
        self.assertEqual(
            self._rows(self._statement(DEC), ("A", "E", "G", "CTRL")), {"A": 0.00, "E": -500.00, "G": 500.00, "CTRL": 0.00},
            "December",
        )

    # ---- 5. revenue section / DL-107 -------------------------------------------------------------------------------

    def _sale(self, account, amount, distribution=None, day=OCT_DAY, product=None):
        line = {"name": "F2H %s" % account.code, "quantity": 1.0, "price_unit": amount, "account_id": account.id,
                "tax_ids": [Command.clear()]}
        if product:
            line["product_id"] = product.id
        if distribution:
            line["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
        move = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": self.company_data["default_journal_sale"].id, "invoice_line_ids": [Command.create(line)],
        })
        move.action_post()
        return move

    def test_ac03_revenue_section(self):
        # FS-0110 §5.1 «Ricavi: stessa logica» / §8.1 revenue column: sales 400,000.00 on COM, a gain of 1,000.00 excluded as
        # extraordinary: A 401,000.00, B 1,000.00, G 400,000.00, control 0.00; the cost section does not see the revenue
        self._map(self.acc_gain, reason="extraordinary")
        self._sale(self.acc_sales, 400000.00, distribution=[(self.com, 100.0)])
        self._sale(self.acc_gain, 1000.00)
        statement = self._statement(OCT)
        self.assertEqual(
            self._rows(statement, ("A", "B", "G", "CTRL"), section="revenue"),
            {"A": 401000.00, "B": 1000.00, "G": 400000.00, "CTRL": 0.00},
            "revenue section",
        )
        self.assertEqual(self._row(statement, "B", section="revenue", reason="extraordinary"), 1000.00, "B per reason")
        self.assertEqual(self._row(statement, "A"), 0.00, "no revenue in the cost section")

    def test_dl107_excluded_revenue_with_distribution_counted_once(self):
        # DL-107: the gain account is excluded AND its line carries an analytic distribution: the 1,000.00 counts in B only,
        # never also in G; the control row stays 0.00
        self._map(self.acc_gain, reason="extraordinary")
        self._sale(self.acc_sales, 400000.00, distribution=[(self.com, 100.0)])
        self._sale(self.acc_gain, 1000.00, distribution=[(self.com, 100.0)])
        statement = self._statement(OCT)
        self.assertEqual(
            self._rows(statement, ("A", "B", "G", "CTRL"), section="revenue"),
            {"A": 401000.00, "B": 1000.00, "G": 400000.00, "CTRL": 0.00},
            "the excluded revenue counts once",
        )

    # ---- 6. AC-13: xlsx -------------------------------------------------------------------------------------------

    def _xlsx(self, statement):
        """(rows of cell values, attachment) of the export: the attachment of the act_url, or the one linked to the statement."""
        action = statement.action_export_xlsx()
        Attachment = self.env["ir.attachment"].sudo()
        match = re.search(r"/web/content/(\d+)", (action or {}).get("url") or "")
        attachment = Attachment.browse(int(match.group(1))) if match else Attachment.search(
            [("res_model", "=", statement._name), ("res_id", "=", statement.id)], order="id desc", limit=1,
        )
        self.assertTrue(attachment.exists(), "the export writes a file")
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas)), data_only=True)
        sheet = book.worksheets[0]
        return [list(row) for row in sheet.iter_rows(values_only=True)]

    def test_ac13_xlsx_header_and_rows(self):
        # FS-0110 AC-13 / DL-106: the file holds company, period and extraction date in the header, and the same rows and
        # amounts as on screen. Contract F10 point 5: the dates are in the format of the user (here en_US)
        self._october()
        statement = self._statement(OCT)
        rows = self._xlsx(statement)
        header = " ".join(str(value) for row in rows[:6] for value in row if value is not None)
        self.assertIn(self.company.name, header, "the company in the header")
        self.assertIn("Period: 10/01/2026 - 10/31/2026", header, "the period in the header")
        today = date.today()
        today_forms = {today.isoformat(), today.strftime("%d/%m/%Y"), today.strftime("%m/%d/%Y")}
        dated = any(form in header for form in today_forms) or any(
            getattr(value, "date", lambda: None)() == today for row in rows[:6] for value in row if hasattr(value, "date")
        )
        self.assertTrue(dated, "the extraction date in the header")
        numbers = {round(value, 2) for row in rows for value in row if isinstance(value, (int, float))}
        screen = {round(amount, 2) for amount in statement.line_ids.mapped("amount") if round(amount, 2)}
        self.assertLessEqual(screen, numbers, "every amount on screen is in the file")

    # ---- 7. costs: query count, multi-company, rights, menu ----------------------------------------------------------

    def _count(self, date_from, date_to):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": date_from, "date_to": date_to}
        )
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        statement._cmc_compute_lines()
        self.env.flush_all()
        return self.cr.sql_log_count - before

    def test_query_count_constant_over_months_and_lines(self):
        # DL-104: only `_read_group`: the statement of one month with two bills and the statement of three months (one closed)
        # with 45 bills of every kind cost the same number of queries (budget: +2 for noise)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._map(self.acc_interest, reason="financial")
        self._close(OCT, threshold=NO_LIMIT)
        self._bill(self.acc_consulting, 100.00, day=NOV_DAY)
        self._bill(self.acc_other, 50.00, day=NOV_DAY)
        small = self._count(NOV, NOV_END)
        for month in (NOV, DEC):
            for day in range(1, 16):
                self._bill(self.acc_consulting, 100.00 + day, day=month.replace(day=day))
                self._bill(self.acc_other, 10.00 + day, day=month.replace(day=day))
                self._bill(self.acc_interest, 5.00 + day, day=month.replace(day=day))
        self._bill(self.acc_consulting, 700.00, day=OCT_28)
        large = self._count(OCT, DEC_END)
        self.assertLessEqual(large, small + 2, "the query count grows with months and lines: %s -> %s" % (small, large))

    def test_multi_company_isolation(self):
        # FS-0111 / DL-104: a bill of another company never reaches the statement; the Analyst of this company cannot open
        # the statement of the other one
        self._october()
        a_before = self._row(self._statement(OCT), "A")
        other = self.setup_other_company(name="F2H other")["company"]
        other_account = self.env["account.account"].with_company(other).create(
            {"code": "63.10", "name": "Consulenze altra", "account_type": "expense"}
        )
        other_counterpart = self.env["account.account"].with_company(other).create(
            {"code": "29.98", "name": "Contropartita altra", "account_type": "liability_current"}
        )
        self.env["account.move"].with_company(other).create({
            "move_type": "entry", "date": OCT_DAY, "company_id": other.id, "line_ids": [
                Command.create({"name": "x", "account_id": other_account.id, "debit": 999.00}),
                Command.create({"name": "x", "account_id": other_counterpart.id, "credit": 999.00}),
            ],
        }).action_post()
        self.assertEqual(self._row(self._statement(OCT), "A"), a_before, "the other company does not move this statement")
        with self.assertRaises(AccessError):
            self._statement(OCT, company=other)

    def test_rights_analyst_reads_outsider_refused(self):
        # FS-0110 §3 / DL-047: the Analyst opens the statement and its rows; a user without any CdG group does not
        self._october()
        statement = self._statement(OCT, user=self.analyst)
        self.assertTrue(statement.line_ids, "the Analyst reads the rows")
        self.assertEqual(self._row(statement, "A"), 288500.00, "with their amounts")
        with self.assertRaises(AccessError):
            self._statement(OCT, user=self.outsider)

    def test_menu_statement_replaces_old_reconciliation(self):
        # DL-106: the menu «Riconciliazione contabilità generale / analitica» opens the statement; the old
        # cmc.coge.reconciliation stays (the cockpit uses it) but no menu opens it any more
        menus = self.env["ir.ui.menu"].sudo().search([("action", "!=", False)])
        targets = {menu.action.res_model for menu in menus if menu.action._name == "ir.actions.act_window"}
        self.assertIn("cmc.coge.statement", targets, "a menu opens the statement")
        self.assertNotIn("cmc.coge.reconciliation", targets, "no menu opens the old reconciliation")
        self.assertIn("cmc.coge.reconciliation", self.env, "the old model stays")
