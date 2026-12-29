"""Lot E7: QC-06 and the revenue section of the statement (FS-0110 §5.1, §5.2 QC-06, AC-03; FS-0108 AC-13; DL-102, DL-107; AD-205).

Contract: docs/plans/2026-12-21-lotto-E7-contract.md §4-§5.
- ``account.move.line._cmc_revenue_totals(company, date_from, date_to)`` -> ``{"gl_total", "excluded", "analytic", "difference"}``
  (revenue positive): ledger of the window, approved exclusions, analytic revenue lines not excluded that belong to the ledger,
  difference = gl_total - excluded - analytic. Same figures as the statement revenue rows A, B, G.
- QC-06 «Analytic revenues match the general ledger»: blocking, not locked, sequence 60. Routing off -> result state
  ``not_applicable`` (new value of ``cmc.quality.check.result.state``, never blocks); on -> failed when the difference is not nil,
  amount = difference, the link opens the revenue journal items of the month that the analytic lines do not cover.
"""

from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from .e7_common import E7Common
from .f2_01b_common import NOV_DAY, OCT, OCT_END

NO_LIMIT = 1e9


@tagged("post_install", "-at_install")
class TestE7Qc06Statement(E7Common):
    def _open(self, record):
        action = record.action_open_lines()
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: what the domain selects is checked, whoever reads it
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    def _october_sales(self):
        """FS-0110 AC-03 / FS-0108 AC-13 at scale: 400,000.00 of sales (one invoice distributed, one 60 % distributed, one not
        distributed) and a gain of 1,000.00 excluded as extraordinary."""
        self._map(self.acc_gain, reason="extraordinary")
        moves = self._invoice([(self.p1, 1000.0, 100.0, [(self.com, 100.0)], None)])
        moves |= self._invoice([(self.p1, 1000.0, 200.0, [(self.com, 60.0)], None)], partner=self.bianchi)
        moves |= self._invoice([(self.p2, 2000.0, 50.0, None, None)])
        moves |= self._invoice([(None, 1.0, 1000.0, None, self.acc_gain)])
        return moves

    # ---- 1. catalog --------------------------------------------------------------------------------------------------

    def test_qc06_in_the_catalog_blocking_not_locked(self):
        """FS-0110 §5.2 / DL-102: QC-06 enters with the routing, blocking by default; the Controller may change it."""
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        check = Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-06")])
        self.assertRecordValues(check, [{"severity": "blocking", "locked": False, "sequence": 60}])

    # ---- 2. routing off: not applicable --------------------------------------------------------------------------------

    def test_dl102_qc06_not_applicable_when_routing_off(self):
        """DL-102 / AD-205: a company that does not route its revenues: QC-06 «not applicable», the close goes through."""
        self._fv0412()
        period = self._checks(self._period(OCT))
        self.assertEqual(self._qc06(period).state, "not_applicable")
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed", "a not applicable check never blocks")

    # ---- 3. routing on ------------------------------------------------------------------------------------------------

    def test_ac13_revenue_totals_and_qc06_passed(self):
        """FS-0108 AC-13 / FS-0110 AC-03: GL 401,000.00, excluded 1,000.00, analytic 400,000.00, difference 0.00, QC-06 passed."""
        self._routing()
        self._october_sales()
        totals = self.env["account.move.line"].with_user(self.analyst)._cmc_revenue_totals(self.company, OCT, OCT_END)
        self.assertEqual(
            {key: round(totals[key], 2) for key in ("gl_total", "excluded", "analytic", "difference")},
            {"gl_total": 401000.00, "excluded": 1000.00, "analytic": 400000.00, "difference": 0.00},
        )
        result = self._qc06(self._checks(self._period(OCT)))
        self.assertEqual((result.state, round(result.amount, 2)), ("passed", 0.00))

    def test_ac03_statement_revenue_section_with_routing(self):
        """FS-0110 AC-03: A 401,000.00, B 1,000.00, G 400,000.00 (routed lines included), control row 0.00."""
        self._routing()
        self._october_sales()
        statement = self._statement(OCT, OCT_END)
        self.assertEqual(self._revenue_rows(statement), {"A": 401000.00, "B": 1000.00, "G": 400000.00, "CTRL": 0.00})

    def test_statement_g_opens_the_routed_lines(self):
        """FS-0110 §8.3: row G of the revenues opens the routed lines next to the distributed ones."""
        self._routing()
        move = self._fv0412(distribution=[(self.com, 60.0)])
        statement = self._statement(OCT, OCT_END)
        g_row = statement.line_ids.filtered(lambda line: line.section == "revenue" and line.code == "G")
        opened = self._open(g_row)
        self.assertLessEqual(self._routed(move) | self._distributed(move), opened)

    def test_qc06_blocking_on_a_gap_and_close_refused(self):
        """FS-0110 QC-06: an invoice of 500.00 posted before the routing was switched on leaves a gap of 500.00: blocking,
        the close is refused naming QC-06, the link opens that invoice line and not the covered one."""
        gap = self._invoice([(self.p2, 10.0, 50.0, None, None)])
        self._routing()
        covered = self._fv0412()
        period = self._checks(self._period(OCT))
        result = self._qc06(period)
        self.assertEqual((result.state, round(result.amount, 2)), ("blocking", 500.00))
        self.assertTrue(result.message, "the result says why")
        opened = self._open(result)
        self.assertIn(self._gl_lines(gap, self.acc_sales), opened, "the gap opens the uncovered invoice line")
        self.assertNotIn(self._gl_lines(covered, self.acc_sales), opened, "a routed line is not part of the gap")
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        with self.assertRaisesRegex(UserError, "QC-06"):
            period.with_user(self.controller).action_close()

    def test_qc06_as_warning_does_not_block(self):
        """FS-0110 §5.2: QC-06 is not locked: as a warning the same gap does not block the close."""
        self._invoice([(self.p2, 10.0, 50.0, None, None)])
        self._routing()
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-06")]).with_user(self.controller).write({"severity": "warning"})
        period = self._checks(self._period(OCT))
        self.assertEqual(self._qc06(period).state, "warning")
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed")

    def test_dl107_excluded_revenue_with_distribution_counted_once(self):
        """DL-107: the gain excluded AND distributed counts in B only; with routing on QC-06 passes and G = sales."""
        self._routing()
        self._map(self.acc_gain, reason="extraordinary")
        self._fv0412()
        self._invoice([(None, 1.0, 1000.0, [(self.com, 100.0)], self.acc_gain)])
        statement = self._statement(OCT, OCT_END)
        self.assertEqual(self._revenue_rows(statement), {"A": 13000.00, "B": 1000.00, "G": 12000.00, "CTRL": 0.00})
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")

    def test_qc06_credit_note_nets_out(self):
        """FS-0108 AC-10 / QC-06: a credit note routed like its invoice keeps the difference at 0.00."""
        self._routing()
        self._fv0412()
        self._invoice([(self.p1, 5.0, 120.0, None, None)], move_type="out_refund")
        result = self._qc06(self._checks(self._period(OCT)))
        self.assertEqual((result.state, round(result.amount, 2)), ("passed", 0.00))

    # ---- 4. menu «Ricavi e quantità» ------------------------------------------------------------------------------------

    def test_ac13_menu_revenues_and_quantities_as_analyst(self):
        """FS-0108 §6 / AC-13: Controlling -> Collection -> Revenues and quantities opens the analytic revenue lines (routed and
        distributed, not the costs); the Analyst without accounting rights opens it (its domain does not go through the entries)."""
        self._routing()
        move = self._fv0412(distribution=[(self.com, 60.0)])
        cost = self._bill(self.acc_consulting, 100.00, distribution=[(self.amm, 100.0)])
        action = self.env["ir.actions.act_window"].sudo()._for_xml_id("cmc_account.action_cmc_revenue_lines")
        self.assertEqual(action["res_model"], "account.analytic.line")
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        found = self.env["account.analytic.line"].with_user(self.analyst).search(Domain(domain) & Domain("company_id", "=", self.company.id))
        expected = (self._routed(move) | self._distributed(move)).with_user(self.analyst)
        self.assertEqual(found & expected, expected, "routed and distributed revenue")
        self.assertFalse(found & self._analytic(cost).with_user(self.analyst), "no cost line")
        self.assertEqual(round(sum(found.mapped("amount")), 2), 12000.00, "the total of October is the revenue of the ledger")
        menu = self.env.ref("cmc_account.menu_cmc_revenue_lines", raise_if_not_found=False)
        self.assertTrue(menu, "the menu exists")

    def test_qc06_month_window(self):
        """QC-06 reads its month only: a November invoice not routed does not open a gap in October."""
        self._routing()
        self._fv0412()
        self._routing(on=False)
        self._invoice([(self.p2, 1.0, 50.0, None, None)], day=NOV_DAY)
        self._routing()
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")
