"""Acceptance FS-0301 / FS-0312 AC-03 (E13) - off-invoice amounts on their own «Revenue adjustments» line.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0301 RF-DC-008 (Σ dei risultati per oggetto =
risultato aziendale) and FS-0312 AC-03 (Σ margine cliente 185.000 - canali 55.000 - sostegno 50.000 = utile
operativo 80.000 «uguale al risultato dell'elaborazione DC dello stesso perimetro»); gap_03 R1 / RN-001:
``cmc_profit_engine.py:538-541`` adds the negative off-invoice total into the ``revenue`` of the «Unassigned»
product line, so when that line has less revenue than the off-invoice total the generation dies on
``CHECK(revenue >= 0 AND variable_cost >= 0)`` (``cmc_direct_costing.py:114-117``).

The manuals have no worked off-invoice case: the oracle below is CONSTRUCTED on the WP-09 fixture
(common.py): off-invoice freight C1 -60, rebate C3 -40, plus here a rebate to C2 of -300 -> -400 against the
200 of product-less revenue (MISC1). Run: contribution 3.500 - 400 - 1.360 = 1.740; operating profit
295 - 300 = -5. The FS-0312 figures (185.000 / 80.000) need the ABC case of FS-0312 and are not rebuilt here:
the invariant they state (statement result = run operating profit) is what is pinned.

CONTRACT (new, for the developer; see cmc_direct_costing/tests/test_acc_fs0301.py)
- By product, the off-invoice total goes on ONE line ``line_kind = "revenue_adjustment"`` named
  «Revenue adjustments», ``revenue`` 0, ``variable_cost`` 0, ``specific_fixed_cost`` 0,
  ``revenue_adjustment`` = the off-invoice total (negative); the «Unassigned» line keeps only the revenue of
  the product-less facts. No adjustment line when the off-invoice total is 0.
- Σ line ``mc_gross`` = run ``contribution_total``; statement ``operating_result`` = run ``operating_profit``.
"""

from datetime import date

from odoo.tests.common import tagged

from .common import ProfitCase


@tagged("post_install", "-at_install")
class TestAccFs0312RevenueAdjustments(ProfitCase):
    def _big_rebate(self):
        # constructed: a 300 rebate to C2 on the price-element account, posted in the span
        self._entry(date(2027, 3, 29), [(self.rebate_account, 300.0, self.c2), (self.bank_account, -300.0, False)])

    def test_e13_product_statement_with_off_invoice_above_unassigned_revenue(self):
        # E13 / RN-001: off-invoice -400 > product-less revenue 200 -> no CheckViolation, adjustment line of its own
        self._big_rebate()
        run = self._run()
        self.assertRecordValues(run, [{"revenue_total": 3500.0, "contribution_total": 1740.0, "operating_profit": -5.0}])
        dc = run.action_cmc_generate_direct_costing(dimension="product")
        adjustment = dc.line_ids.filtered(lambda ln: ln.line_kind == "revenue_adjustment")
        self.assertRecordValues(adjustment, [{
            "name": "Revenue adjustments", "revenue": 0.0, "variable_cost": 0.0, "specific_fixed_cost": 0.0,
            "revenue_adjustment": -400.0, "mc_gross": -400.0,
        }])
        unassigned = dc.line_ids.filtered(lambda ln: ln.name == "Unassigned")
        self.assertRecordValues(unassigned, [{"revenue": 200.0, "variable_cost": 0.0, "revenue_adjustment": 0.0}])
        self.assertTrue(all(revenue >= 0 for revenue in dc.line_ids.mapped("revenue")))

    def test_e13_statement_result_equals_run_operating_profit(self):
        # FS-0312 AC-03 / RF-DC-008: Σ margins of the statement = run contribution, result = run operating profit (-5)
        self._big_rebate()
        run = self._run()
        dc = run.action_cmc_generate_direct_costing(dimension="product")
        self.assertRecordValues(dc, [{"total_mc_gross": 1740.0, "common_fixed_cost": 1405.0, "operating_result": -5.0}])
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)
        self.assertAlmostEqual(dc.total_mc_gross, run.contribution_total)

    def test_e13_customer_statement_still_balances(self):
        # FS-0312 AC-03: the same perimeter by customer gives the same result (pocket revenue per customer)
        self._big_rebate()
        run = self._run()
        dc = run.action_cmc_generate_direct_costing(dimension="customer")
        self.assertTrue(all(revenue >= 0 for revenue in dc.line_ids.mapped("revenue")))
        self.assertAlmostEqual(dc.operating_result, -5.0)
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)

    def test_e13_no_adjustment_line_without_off_invoice(self):
        # E13: without price elements there is no off-invoice amount, hence no empty adjustment line
        run = self._run(elements=False)
        dc = run.action_cmc_generate_direct_costing(dimension="product")
        self.assertFalse(dc.line_ids.filtered(lambda ln: ln.line_kind == "revenue_adjustment"))
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)

    def test_e13_cmc_user_generates_the_statement(self):
        # FS-0301 §3: the Analista (CMC user) generates the statement from the run, not only the administrator
        self._big_rebate()
        run = self._run()
        dc = run.with_user(self.cmc_user).action_cmc_generate_direct_costing(dimension="product")
        self.assertAlmostEqual(dc.operating_result, -5.0)

    def test_no_group_shows_the_mean_of_percentages(self):
        # the mean of 32.5%, 21.7%, -25%... reads as the margin of the group and is not
        run = self._run()
        groups = self.env["cmc.profit.customer"].formatted_read_group([("run_id", "=", run.id)], ["run_id"], ["revenue:sum"])
        self.assertAlmostEqual(groups[0]["revenue:sum"], run.revenue_total)
        fields = self.env["cmc.profit.customer"].fields_get(["customer_margin_pct", "net_margin_pct", "cost_to_serve_pct"], ["aggregator"])
        self.assertFalse(any(field.get("aggregator") for field in fields.values()))
