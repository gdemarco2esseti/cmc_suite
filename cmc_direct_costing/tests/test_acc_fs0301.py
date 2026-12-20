"""Acceptance FS-0301 (E13, statement side) - a revenue adjustment line, the non-negative check kept, Σ = result.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0301 §7 / §8.2 (Alfa Srl, P1-P3, ricavi
1.220.000, 1° MC 446.000, 2° MC 276.000, fissi di famiglia 80.000 + comuni 120.000, risultato 76.000; DC
semplice = DC evoluto = 76.000); gap_03 RF-DC-008 / R1 (RN-001: negative off-invoice amount pushed into
``revenue`` violates ``CHECK(revenue >= 0 AND variable_cost >= 0)``, ``cmc_direct_costing.py:114-117``).
The manual has no off-invoice example: the adjustment -20.000 below is a CONSTRUCTED oracle.

CONTRACT (new, for the developer)
- ``cmc.direct.costing.line.line_kind`` Selection ``object`` (default: a product / customer / segment row) /
  ``revenue_adjustment`` («Revenue adjustments»: off-invoice discounts, rebates, freight charged to customers).
- ``cmc.direct.costing.line.revenue_adjustment`` Monetary, signed (negative = lowers the revenue); it
  enters ``mc_gross`` (= revenue + revenue_adjustment - variable_cost) and so every total and the result.
- The CHECK(revenue >= 0 AND variable_cost >= 0) stays as it is.
"""

from psycopg2 import IntegrityError

from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestAccFs0301Statement(TransactionCase):
    @staticmethod
    def _alfa_lines():
        # FS-0301 §7: P1 500.000 / 300.000 / 60.000; P2 320.000 / 224.000 / 40.000; P3 400.000 / 250.000 / 70.000
        return [
            (0, 0, {"name": "P1", "revenue": 500000.0, "variable_cost": 300000.0, "specific_fixed_cost": 60000.0}),
            (0, 0, {"name": "P2", "revenue": 320000.0, "variable_cost": 224000.0, "specific_fixed_cost": 40000.0}),
            (0, 0, {"name": "P3", "revenue": 400000.0, "variable_cost": 250000.0, "specific_fixed_cost": 70000.0}),
        ]

    def _statement(self, mode="evoluto", common=200000.0, extra=()):
        return self.env["cmc.direct.costing"].create({
            "name": "FS-0301 Alfa Nov 2026", "mode": mode, "common_fixed_cost": common,
            "line_ids": self._alfa_lines() + list(extra),
        })

    def test_fs0301_alfa_evolved_result(self):
        # FS-0301 AC-01 / §8.2: 1° MC 446.000, 2° MC 276.000, family 80.000 + common 120.000 -> 76.000
        dc = self._statement()
        self.assertEqual(sum(dc.line_ids.mapped("revenue")), 1220000.0)
        self.assertRecordValues(dc, [{"total_mc_gross": 446000.0, "total_mc_semigross": 276000.0, "operating_result": 76000.0}])

    def test_fs0301_simple_equals_evolved(self):
        # FS-0301 §8.3: DC semplice 446.000 - 370.000 = 76.000 = DC evoluto
        dc = self._statement(mode="simple", common=370000.0)
        self.assertRecordValues(dc, [{"total_mc_gross": 446000.0, "operating_result": 76000.0}])

    def test_e13_revenue_adjustment_line_enters_the_result(self):
        # E13 / RF-DC-008 (constructed): off-invoice -20.000 on its own line -> 1° MC 426.000, result 56.000,
        # no line with a negative revenue
        adjustment = (0, 0, {"name": "Revenue adjustments", "line_kind": "revenue_adjustment", "revenue_adjustment": -20000.0})
        dc = self._statement(extra=[adjustment])
        line = dc.line_ids.filtered(lambda ln: ln.line_kind == "revenue_adjustment")
        self.assertRecordValues(line, [{"revenue": 0.0, "variable_cost": 0.0, "revenue_adjustment": -20000.0, "mc_gross": -20000.0}])
        self.assertRecordValues(dc, [{"total_mc_gross": 426000.0, "total_mc_semigross": 256000.0, "operating_result": 56000.0}])
        self.assertEqual(dc.line_ids.filtered(lambda ln: ln.line_kind == "object").mapped("name"), ["P1", "P2", "P3"])

    def test_e13_non_negative_check_is_kept(self):
        # E13: the fix must not drop the CHECK - a negative revenue on a line is still refused by the database
        dc = self._statement()
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            dc.write({"line_ids": [(0, 0, {"name": "bad", "revenue": -1.0})]})
            self.env.flush_all()
