"""RN-001 / RN-002 ronin L4, 17/12/2026 - off-invoice amounts in the customer/segment statement and CM % on net revenue.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0301 RF-DC-007 («MC% sul ricavo»), RF-DC-008
(Σ dei risultati per oggetto = risultato aziendale), FS-0312 AC-03 (risultato del prospetto = utile operativo
dell'elaborazione dello stesso perimetro). Fixture: WP-09 (common.py), oracles CONSTRUCTED (no worked case in the
manuals).

RN-001: ``action_cmc_generate_direct_costing`` by customer/segment puts ``pocket_amount`` (invoiced + off-invoice)
into the line ``revenue``: a rebate larger than the customer's invoiced revenue dies on ``CHECK(revenue >= 0)``;
and a rebate to a partner with no fact of the span is dropped by ``_cmc_customer_rows`` (partner_ids come only
from the facts and the ABC customer costs), so it vanishes from contribution_total / operating_profit.
RN-002: ``cmc.direct.costing._cmc_reclass`` divides the CM % total by Σ ``revenue`` only: the product statement
(adjustment on its own line) prints 49,71% where the customer statement prints 56,13% for the same run.

CONTRACT (new, for the developer)
- By customer / segment, every line keeps ``revenue`` = the INVOICED revenue of the customer (>= 0) and carries
  its own off-invoice amount in ``revenue_adjustment`` (signed, negative for rebates/freight): the customer owns
  the adjustment, so no separate «Revenue adjustments» line (that one exists only by product, test_acc_fs0312).
- A partner with off-invoice items in the span and no sale gets its ``cmc.profit.customer`` row (revenue 0,
  ``off_invoice_amount`` / ``pocket_amount`` = the amount, ``contribution_margin`` = the amount) and its line in the
  customer statement: contribution_total and operating_profit include it.
- Statement CM % total = total_mc_gross / (Σ revenue + Σ revenue_adjustment) x 100 (net revenue).
"""

from datetime import date

from odoo.tests.common import tagged

from .common import ProfitCase


@tagged("post_install", "-at_install")
class TestRnL4CustomerAdjustments(ProfitCase):
    def _rebate(self, partner, amount):
        # constructed: a year-end rebate to the partner on the price-element account, posted in the span
        self._entry(date(2027, 3, 29), [(self.rebate_account, amount, partner), (self.bank_account, -amount, False)])

    @staticmethod
    def _cm_pct(dc):
        return next(r for r in dc._cmc_reclass()["rows"] if r["kind"] == "percent")["total"]

    # ---- RN-001 (a): rebate larger than the customer's invoiced revenue

    def test_rn001_customer_statement_rebate_above_invoiced_no_check_violation(self):
        """RN-001 ronin L4, 17/12/2026: C2 invoiced 1.000, rebate -5.000 -> no CheckViolation, adjustment on C2's line."""
        self._rebate(self.c2, 5000.0)
        run = self._run()
        # contribution 3.500 - 100 - 5.000 - 1.360 = -2.960; operating 295 - 5.000 = -4.705
        self.assertRecordValues(run, [{"revenue_total": 3500.0, "contribution_total": -2960.0, "operating_profit": -4705.0}])
        dc = run.action_cmc_generate_direct_costing(dimension="customer")
        self.assertTrue(all(revenue >= 0 for revenue in dc.line_ids.mapped("revenue")))
        c2_line = dc.line_ids.filtered(lambda ln: ln.name == self.c2.display_name)
        self.assertRecordValues(c2_line, [{"revenue": 1000.0, "revenue_adjustment": -5000.0, "variable_cost": 400.0, "mc_gross": -4400.0}])
        self.assertAlmostEqual(sum(dc.line_ids.mapped("revenue")), run.revenue_total)
        self.assertAlmostEqual(sum(dc.line_ids.mapped("revenue_adjustment")), -5100.0)

    def test_rn001_customer_statement_result_equals_run_operating_profit(self):
        """RN-001 ronin L4, 17/12/2026 / FS-0312 AC-03: Σ customer statement = run operating profit (-4.705)."""
        self._rebate(self.c2, 5000.0)
        run = self._run()
        dc = run.with_user(self.cmc_user).action_cmc_generate_direct_costing(dimension="customer")
        self.assertAlmostEqual(dc.total_mc_gross, run.contribution_total)
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)
        self.assertAlmostEqual(dc.operating_result, -4705.0)

    def test_rn001_segment_statement_rebate_above_invoiced(self):
        """RN-001 ronin L4, 17/12/2026: same rule by segment (C2+C3 SME invoiced 1.500, rebates -5.040)."""
        self._rebate(self.c2, 5000.0)
        run = self._run()
        dc = run.action_cmc_generate_direct_costing(dimension="segment")
        self.assertTrue(all(revenue >= 0 for revenue in dc.line_ids.mapped("revenue")))
        self.assertAlmostEqual(dc.total_mc_gross, run.contribution_total)
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)

    # ---- RN-001 (b): rebate to a partner without sales in the span

    def test_rn001_rebate_to_customer_without_sales_has_its_row(self):
        """RN-001 ronin L4, 17/12/2026: C4 has no invoice, rebate -500 -> its own customer row, not dropped."""
        c4 = self.env["res.partner"].create({"name": "WP09 C4", "is_company": True})
        self._rebate(c4, 500.0)
        run = self._run()
        row = self._customer(run, c4)
        self.assertRecordValues(row, [{
            "revenue": 0.0, "off_invoice_amount": -500.0, "pocket_amount": -500.0, "contribution_margin": -500.0,
        }])
        # contribution 3.500 - 100 - 500 - 1.360 = 1.540; operating 295 - 500 = -205
        self.assertRecordValues(run, [{"contribution_total": 1540.0, "operating_profit": -205.0}])

    def test_rn001_rebate_to_customer_without_sales_in_statements(self):
        """RN-001 ronin L4, 17/12/2026: Σ customer statement and Σ product statement both = operating profit -205."""
        c4 = self.env["res.partner"].create({"name": "WP09 C4", "is_company": True})
        self._rebate(c4, 500.0)
        run = self._run()
        by_customer = run.action_cmc_generate_direct_costing(dimension="customer")
        c4_line = by_customer.line_ids.filtered(lambda ln: ln.name == c4.display_name)
        self.assertRecordValues(c4_line, [{"revenue": 0.0, "revenue_adjustment": -500.0, "mc_gross": -500.0}])
        self.assertAlmostEqual(by_customer.operating_result, -205.0)
        by_product = run.action_cmc_generate_direct_costing(dimension="product")
        adjustment = by_product.line_ids.filtered(lambda ln: ln.line_kind == "revenue_adjustment")
        self.assertRecordValues(adjustment, [{"revenue_adjustment": -600.0}])
        self.assertAlmostEqual(by_product.operating_result, -205.0)

    # ---- RN-002: CM % on net revenue, same in every dimension

    def test_rn002_cm_pct_on_net_revenue_same_by_product_and_customer(self):
        """RN-002 ronin L4, 17/12/2026 / RF-DC-007: 1.740 / (3.500 - 400) = 56,13% in both statements of the run."""
        self._entry(date(2027, 3, 29), [(self.rebate_account, 300.0, self.c2), (self.bank_account, -300.0, False)])
        run = self._run()
        self.assertRecordValues(run, [{"revenue_total": 3500.0, "contribution_total": 1740.0}])
        by_product = run.action_cmc_generate_direct_costing(dimension="product")
        by_customer = run.action_cmc_generate_direct_costing(dimension="customer")
        self.assertAlmostEqual(self._cm_pct(by_product), 1740.0 / 3100.0 * 100, places=2)
        self.assertAlmostEqual(self._cm_pct(by_customer), 1740.0 / 3100.0 * 100, places=2)

