"""Acceptance FS-0310 AC-01..06 + AC-08 (E11) - special order judged at differential margin, not at full cost.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0310 §7 (Alfa Srl, P1, «illustrativo e
ricalcolato», [02 §1, §3, §4, §14], schema [INTEGRAZIONE]: the manuals have no worked special order) and §11;
gap_03 RF-DEC-030 (DIFFORME: ``_cmc_compute_quote`` ``cmc_decision.py:214-226`` prices a full-cost ABC quote
with a target margin and rejects profitable orders when there is spare capacity).

CONTRACT (new, for the developer)
- ``decision_type`` ``special_order`` («Special Order») is the differential analysis below; the former
  full-cost ABC quote becomes its own type ``quote`` (test_wp10_quote.py), existing ``special_order`` records
  migrate to ``quote``.
- special_order inputs (header, in ``_cmc_input_fields``): ``volume`` = order quantity Q, ``quote_price`` =
  offered unit price, ``variable_unit`` Monetary (v), ``incremental_cost`` Monetary (fixed costs dedicated
  to the order: setup, moulds, dedicated transport), ``capacity_qty`` Float (practical capacity),
  ``committed_qty`` Float (volume already committed), ``displaced_mc_unit`` Monetary (MC per unit of the
  list sales the order displaces), ``full_cost_unit`` Monetary (0 = not available), ``markup_pct`` Float.
- outputs (readonly, written by Compute, in ``_cmc_output_fields``):
  ``displaced_qty`` = max(0, committed + Q - capacity); ``displaced_cost`` = displaced_qty x displaced_mc_unit;
  ``differential`` = Q x (price - v) - incremental_cost - displaced_cost (``alternative_total`` = that,
  ``current_total`` = 0); ``min_price`` = v + (incremental_cost + displaced_cost) / Q rounded UP to the
  currency step; ``target_price`` = full_cost_unit x (1 + markup_pct / 100), 0 when the full cost is not
  available, ``has_target_price`` Boolean; ``price_warning`` Char: price <= v -> «The offered price (X)
  does not cover the variable cost (Y)…» (X, Y with 2 decimals); min <= price < full cost -> the «covers the
  relevant costs but not the full cost» warning; else False.
- verdict: ``alternative`` «Accept order» when differential > 0 at the currency step and price > v, else
  ``current`` «Reject order».
- Rights (FS-0307 §3): a CMC user (Analista CdG) computes; a plain internal user cannot create one.
Oracle P1: v 30, capacity 12.000, committed 10.000, order 1.500 @36, setup 3.000 -> +6.000, min 32,00;
order 3.000 with list MC 20 -> displaced 1.000, opportunity 20.000, -5.000, min 37,67; full cost 42,
mark-up 15% -> target 48,30; price 29 < v 30 -> reject.
"""

from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from .wp10_common import Wp10Case


@tagged("post_install", "-at_install")
class TestAccFs0310SpecialOrder(Wp10Case):
    def _order(self, user=None, **kw):
        vals = {
            "volume": 1500.0, "quote_price": 36.0, "variable_unit": 30.0, "incremental_cost": 3000.0,
            "capacity_qty": 12000.0, "committed_qty": 10000.0, "displaced_mc_unit": 20.0,
            "full_cost_unit": 42.0, "markup_pct": 15.0,
        }
        vals.update(kw)
        return self._decision("special_order", user=user, **vals)

    def test_ac01_spare_capacity_accepts_at_differential_margin(self):
        # FS-0310 AC-01: 1.500 x (36 - 30) - 3.000 = +6.000 -> accept, computed by the Analista (CMC user)
        order = self._order(user=self.user)
        order.action_compute()
        self.assertRecordValues(order, [{
            "state": "done", "displaced_qty": 0.0, "displaced_cost": 0.0, "current_total": 0.0,
            "alternative_total": 6000.0, "differential": 6000.0, "verdict": "alternative", "verdict_label": "Accept order",
        }])

    def test_ac02_minimum_price_with_spare_capacity(self):
        # FS-0310 AC-02: min = 30 + 3.000 / 1.500 = 32,00
        order = self._order()
        order.action_compute()
        self.assertAlmostEqual(order.min_price, 32.0, places=2)

    def test_ac03_saturated_capacity_counts_displaced_sales(self):
        # FS-0310 AC-03: 3.000 u -> 10.000 + 3.000 - 12.000 = 1.000 displaced x MC 20 = 20.000;
        # 3.000 x 6 - 3.000 - 20.000 = -5.000 -> reject; min = 30 + 23.000 / 3.000 = 37,67
        order = self._order(volume=3000.0)
        order.action_compute()
        self.assertRecordValues(order, [{
            "displaced_qty": 1000.0, "displaced_cost": 20000.0, "differential": -5000.0,
            "verdict": "current", "verdict_label": "Reject order",
        }])
        self.assertAlmostEqual(order.min_price, 37.67, places=2)

    def test_minimum_price_rounded_up_to_the_cent(self):
        # FS-0310 §11 «arrotondato al centesimo per eccesso»: 30 + 1.000 / 3.000 = 30,3333 -> 30,34 (not 30,33)
        order = self._order(volume=1500.0, incremental_cost=500.0)
        order.action_compute()
        self.assertAlmostEqual(order.min_price, 30.34, places=2)

    def test_ac04_three_price_levels(self):
        # FS-0310 AC-04: minimum 32,00 / full cost 42,00 / target 42 x 1,15 = 48,30
        order = self._order()
        order.action_compute()
        self.assertRecordValues(order, [{"full_cost_unit": 42.0, "target_price": 48.3, "has_target_price": True}])
        self.assertAlmostEqual(order.min_price, 32.0, places=2)

    def test_ac05_price_between_minimum_and_full_cost_warns(self):
        # FS-0310 AC-05: 36,00 is between 32,00 and 42,00 -> accepted as incremental order, with the warning
        order = self._order()
        order.action_compute()
        self.assertEqual(order.verdict, "alternative")
        self.assertTrue(order.price_warning, "a price under the full cost must carry the 'incremental order only' warning")
        self.assertNotIn("29.00", order.price_warning)

    def test_ac06_price_below_variable_cost_rejects(self):
        # FS-0310 AC-06: 29 < v 30 -> «Il prezzo offerto (29,00) non copre il costo variabile (30,00)…», reject
        order = self._order(quote_price=29.0, incremental_cost=0.0)
        order.action_compute()
        self.assertRecordValues(order, [{"differential": -1500.0, "verdict": "current", "verdict_label": "Reject order"}])
        self.assertTrue(order.price_warning)
        self.assertIn("29.00", order.price_warning)
        self.assertIn("30.00", order.price_warning)

    def test_ac08_full_cost_not_available(self):
        # FS-0310 AC-08: without a full cost the target price is «non disponibile», the minimum 32,00 stays
        order = self._order(full_cost_unit=0.0)
        order.action_compute()
        self.assertRecordValues(order, [{"target_price": 0.0, "has_target_price": False, "differential": 6000.0}])
        self.assertAlmostEqual(order.min_price, 32.0, places=2)

    def test_special_order_ignores_activity_full_cost(self):
        # gap_03 R2: a full-cost line on the decision must not turn a profitable order into a rejection
        order = self._order(activity_ids=[self._act(self.c_machining, self.mh, 1000)])
        order.action_compute()
        self.assertRecordValues(order, [{"differential": 6000.0, "verdict": "alternative"}])

    def test_reset_clears_special_order_outputs(self):
        # FS-0307 / AD-113: the new outputs are run outputs, cleared by Reset like the others
        order = self._order()
        order.action_compute()
        order.action_reset_to_draft()
        self.assertRecordValues(order, [{"differential": 0.0, "displaced_qty": 0.0, "min_price": 0.0, "target_price": 0.0}])
        self.assertFalse(order.price_warning)

    def test_plain_user_cannot_create_a_special_order(self):
        # FS-0307 §3: only CMC users decide; a plain internal user has no access
        with self.assertRaises(AccessError):
            self._order(user=self.outsider)
