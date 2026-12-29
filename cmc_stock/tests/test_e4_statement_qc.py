"""Lot E4: the complete row H of the statement and the checks QC-04 / QC-10 on real stock consumptions (FS-0108 AC-06,
AC-11; FS-0110 §5.1 row H, §5.2 QC-04 / QC-10, §7.2, AC-05, AC-06; AD-201, AD-202).

- Row H (cmc_stock contribution, code H): the consumption lines of the window (``cmc_stock_move_id`` set). With cmc_mrp
  installed the statement shows ONE row H, MO materials + stock consumptions, domains OR-ed (AD-201); I = C - H.
- QC-04 (cmc_account, warning, tolerance 1 % ``percent`` of H): amount = I of the statement of the month; within the
  tolerance it passes and keeps its message; over it, the severity of the check.
- QC-10 (cmc_account, warning): count and amount of the operational anomalies of the month.

Figures: FS-0108 §8.2 scaled to the stock (no production): MAN 3,000.00, MON 5,000.00, C-101 4,000.00 = 12,000.00; general
ledger purchases 20,000.00 and stock change -8,000.00 (both «replaced», row C 12,000.00): I 0.00. The month is the current
one (stock moves are done today).
"""

from odoo import Command
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from .e4_common import NO_LIMIT, ZERO_COST, E4Common


@tagged("post_install", "-at_install")
class TestE4StatementQc(E4Common):
    def setUp(self):
        super().setUp()
        # the engine is on (DL-035) and the purchase accounts are replaced by the operational sources (row C)
        self._map(self.acc_consulting, self.n_con)
        self._map(self.acc_materials, reason="replaced")
        self._map(self.acc_stock_change, reason="replaced")

    # ---- helpers ------------------------------------------------------------------------------------------------------

    def _october_like(self, stock_change=-8000.00):
        """FS-0108 §8.1 scaled: three picks validated by the Warehouse user, purchases and stock change in the ledger."""
        pickings = (
            self._transfer([(self.r1, 100)], center=self.man)
            | self._transfer([(self.k1, 100)], center=self.mon)
            | self._transfer([(self.mr, 100)], job=self.c101)
        )
        self._bill(self.acc_materials, 20000.00, day=self.today)
        if stock_change:
            self._entry([(self.acc_stock_change, stock_change, None)], day=self.today)
        return pickings

    def _statement(self, user=None):
        statement = self.env["cmc.coge.statement"].with_user(user or self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _rows(statement, code):
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def _row(self, statement, code):
        return round(sum(self._rows(statement, code).mapped("amount")), 2)

    def _open(self, record):
        action = record.action_open_lines()
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: what the domain selects is checked, whoever reads it
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    def _checks(self, user=None):
        period = self._period(self.month)
        period.with_user(user or self.analyst).action_cmc_run_quality_checks()
        return period

    @staticmethod
    def _result(period, code):
        return period.quality_result_ids.filtered(lambda result: result.code == code)

    # ---- 1. row H (FS-0108 AC-06, FS-0110 §5.1) -----------------------------------------------------------------------

    def test_ac06_consumptions_total_and_difference_zero(self):
        """FS-0108 AC-06 / §8.3: consumptions 12,000.00 (MAN 3,000, MON 5,000, C-101 4,000) against purchases + stock change
        12,000.00: H 12,000.00, C 12,000.00, I 0.00; H opens exactly the three consumption lines."""
        pickings = self._october_like()
        statement = self._statement()
        self.assertEqual((self._row(statement, "C"), self._row(statement, "H"), self._row(statement, "I")), (12000.00, 12000.00, 0.00))
        self.assertEqual(len(self._rows(statement, "H")), 1, "one row H")
        self.assertEqual(self._open(self._rows(statement, "H")), self._lines(pickings.move_ids), "H opens the consumptions")

    def test_row_h_holds_scrap_inventory_and_goods(self):
        """FS-0110 §5.1 row H «picks, deliveries of goods, inventory differences»: scrap 150.00, inventory 800.00 and goods
        delivered 1,000.00 are in H; the finished goods delivered are not."""
        moves = self._scrap(self.r1, 5).move_ids | self._inventory(self.m1, 960.0) | self._deliver(self.m1, 50, self.bianchi).move_ids
        self._deliver(self.p1, 10, self.rossi)
        statement = self._statement()
        self.assertEqual(self._row(statement, "H"), 1950.00)
        self.assertEqual(self._open(self._rows(statement, "H")), self._lines(moves))

    def test_row_h_lines_not_in_other_and_k_counts_them(self):
        """FS-0110 §5.1: the consumptions are claimed by H, never by OTHER; K = G + H + J (+ OTHER)."""
        pickings = self._october_like()
        statement = self._statement()
        self.assertFalse(self._open(self._rows(statement, "OTHER")) & self._lines(pickings.move_ids))
        self.assertEqual(
            self._row(statement, "K"),
            round(self._row(statement, "G") + self._row(statement, "H") + self._row(statement, "J") + self._row(statement, "OTHER"), 2),
        )

    def test_row_h_returns_net_the_picks(self):
        """Invariant contract (returns): 10 R1 picked (300.00) and 4 returned (120.00): H is 180.00."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        self._return(picking, 4)
        self.assertEqual(self._row(self._statement(), "H"), 180.00)

    def test_ad201_one_row_h_with_production(self):
        """AD-201: with cmc_mrp, a manufacturing order consuming 21.00 and a pick of 300.00 give ONE row H of 321.00 that
        opens both kinds of lines; the component move of the MO gets no stock consumption line (no double count)."""
        # why a skip: cmc_stock does not depend on cmc_mrp (AD-200); the merge is proved where both bridges are installed
        if "mrp.production" not in self.env or "cmc_center_id" not in self.env["mrp.production"]._fields:
            self.skipTest("cmc_mrp is not installed")
        component = self.env["product.product"].sudo().create({"name": "E4 Comp", "is_storable": True, "categ_id": self.categ_raw.id})
        component.with_company(self.company).standard_price = 7.0
        self._e4_stock(component, 10.0)
        finished = self.env["product.product"].sudo().create({"name": "E4 Fin", "is_storable": True, "categ_id": self.categ_finished.id})
        bom = self.env["mrp.bom"].sudo().create({
            "product_tmpl_id": finished.product_tmpl_id.id, "product_qty": 1.0, "type": "normal", "company_id": self.company.id,
            "bom_line_ids": [Command.create({"product_id": component.id, "product_qty": 3.0})],
        })
        production = self.env["mrp.production"].sudo().with_company(self.company).create({
            "product_id": finished.id, "product_qty": 1.0, "bom_id": bom.id, "cmc_center_id": self.mon.id, "company_id": self.company.id,
        })
        production.action_confirm()
        production.qty_producing = 1.0
        for move in production.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        production.with_context(skip_consumption=True).button_mark_done()
        mo_lines = production.move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertAlmostEqual(sum(mo_lines.mapped("amount")), -21.00, 2, msg="precondition: the MO consumed 21.00")
        self.assertFalse(self._lines(production.move_raw_ids), "the MO components are cmc_mrp's, not stock consumptions")
        picking = self._transfer([(self.r1, 10)], center=self.man)
        statement = self._statement()
        self.assertEqual(len(self._rows(statement, "H")), 1, "the contributions of cmc_mrp and cmc_stock are merged")
        self.assertEqual(self._row(statement, "H"), 321.00)
        self.assertEqual(self._open(self._rows(statement, "H")), (mo_lines | self._lines(picking.move_ids)).sudo())

    def _statement_queries(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        statement._cmc_compute_lines()
        self.env.flush_all()
        return self.cr.sql_log_count - before

    def test_row_h_query_count_independent_of_lines(self):
        """ADR NFR / DL-104: the statement with 1 consumption and with 31 costs the same queries (+2 noise)."""
        self._transfer([(self.r1, 1)], center=self.man)
        small = self._statement_queries()
        self._transfer([(self.k1, 1)] * 30, center=self.mon)
        large = self._statement_queries()
        self.assertLessEqual(large, small + 2, "the statement grows with the consumptions: %s -> %s" % (small, large))

    # ---- 2. QC-04 (FS-0110 AC-05, AC-06, §7.2) -------------------------------------------------------------------------

    def test_qc04_zero_difference_passes(self):
        """FS-0108 AC-06 / FS-0110 QC-04: I 0.00: passed, amount 0.00."""
        self._october_like()
        result = self._result(self._checks(), "QC-04")
        self.assertRecordValues(result, [{"state": "passed", "amount": 0.00}])

    def test_fs0110_ac05_qc04_within_tolerance_keeps_message(self):
        """FS-0110 AC-05 (scaled): consumptions 12,000.00, purchases 20,000.00, stock change -8,080.00: C 11,920.00, I -80.00
        within the 1 % tolerance (120.00): QC-04 does not fail and says «Stock consumptions higher than purchases + inventory
        change by 80.00»."""
        self._october_like(stock_change=-8080.00)
        result = self._result(self._checks(), "QC-04")
        self.assertRecordValues(result, [{"state": "passed", "amount": -80.00}])
        self.assertRegex(result.message, r"Stock consumptions higher than purchases \+ inventory change by .*80\.00")

    def test_fs0110_ac06_qc04_over_tolerance_warns(self):
        """FS-0110 AC-06 (scaled): no stock change: C 20,000.00, I +8,000.00 over the tolerance: QC-04 warning «Difference of
        8,000.00 between purchases + inventory change and consumptions: is the inventory change of the month posted?»."""
        self._october_like(stock_change=0.0)
        result = self._result(self._checks(), "QC-04")
        self.assertRecordValues(result, [{"state": "warning", "amount": 8000.00}])
        self.assertRegex(
            result.message,
            r"Difference of .*8,000\.00.* between purchases \+ inventory change and consumptions: is the inventory change of the month posted\?",
        )

    def test_qc04_amount_is_the_statement_difference(self):
        """AD-202: QC-04 and the statement read the same C and H: the amount of QC-04 is the row I."""
        self._october_like(stock_change=-7500.00)
        self.assertEqual(round(self._result(self._checks(), "QC-04").amount, 2), self._row(self._statement(), "I"))

    def test_fs0110_qc04_made_blocking_stops_the_close(self):
        """FS-0110 §7.2 «QC-04 -> blocking»: over the tolerance the close is refused naming QC-04."""
        self._october_like(stock_change=0.0)
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-04")]).with_user(self.controller).severity = "blocking"
        with self.assertRaisesRegex(UserError, r"The period cannot be closed.*QC-04"):
            self._close(self.month, threshold=NO_LIMIT)

    # ---- 3. QC-10 (FS-0108 AC-11, FS-0110 §5.2) -------------------------------------------------------------------------

    def test_ac11_qc10_reports_the_zero_cost_pick(self):
        """FS-0108 AC-11 / FS-0110 QC-10: the zero-cost pick of R7 makes QC-10 a warning with count 1, opening the anomaly."""
        move = self._transfer([(self.r7, 10)], center=self.mon).move_ids
        result = self._result(self._checks(), "QC-10")
        self.assertRecordValues(result, [{"state": "warning", "count": 1}])
        opened = self._open(result)
        self.assertEqual(opened, self._anomalies(move))
        self.assertRegex(opened.name, ZERO_COST)

    def test_qc10_passes_without_anomalies(self):
        """FS-0110 QC-10: priced consumptions only: passed, count 0."""
        self._transfer([(self.r1, 10)], center=self.man)
        self.assertRecordValues(self._result(self._checks(), "QC-10"), [{"state": "passed", "count": 0}])
