"""RN-002 / RN-003 ronin L4, 17/12/2026 - CM % on net revenue; special order without capacity or volume.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0301 RF-DC-007 («MC% sul ricavo»: revenue net of
the revenue adjustments, the same figure the margin starts from) and FS-0310 (special order: displaced sales =
max(0, committed + Q - capacity), so the practical capacity and the order quantity are inputs, not defaults).

RN-002: ``_cmc_reclass`` CM % total = total_mc_gross / Σ revenue, ignoring ``revenue_adjustment``.
RN-003: ``_cmc_compute_special_order`` reads ``capacity_qty`` 0 (never filled) as zero capacity: the whole order
is displaced and rejected; volume 0 gives a min price of 0.

CONTRACT (new, for the developer)
- Statement CM % total = total_mc_gross / (Σ revenue + Σ revenue_adjustment) x 100; 0 when that base is 0.
- special_order Compute: ``volume`` <= 0 or ``capacity_qty`` <= 0 -> UserError naming the missing input by its
  field label («Volume», «Practical Capacity»), nothing written (state stays draft), like the Mix check.
"""

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .wp10_common import Wp10Case


@tagged("post_install", "-at_install")
class TestRnL4CmPct(TransactionCase):
    def test_rn002_cm_pct_total_on_net_revenue(self):
        """RN-002 ronin L4, 17/12/2026: revenue 1.000, adjustment -200, variable 400 -> CM 400 / 800 = 50%, not 40%."""
        dc = self.env["cmc.direct.costing"].create({
            "name": "RN-002 DC",
            "line_ids": [
                (0, 0, {"name": "A", "revenue": 1000.0, "variable_cost": 400.0}),
                (0, 0, {"name": "Revenue adjustments", "line_kind": "revenue_adjustment", "revenue_adjustment": -200.0}),
            ],
        })
        self.assertAlmostEqual(dc.total_mc_gross, 400.0)
        percent = next(r for r in dc._cmc_reclass()["rows"] if r["kind"] == "percent")
        self.assertAlmostEqual(percent["total"], 50.0, places=2)


@tagged("post_install", "-at_install")
class TestRnL4SpecialOrderInputs(Wp10Case):
    def _order(self, **kw):
        vals = {
            "volume": 500.0, "quote_price": 36.0, "variable_unit": 30.0, "incremental_cost": 0.0,
            "committed_qty": 0.0, "displaced_mc_unit": 20.0,
        }
        vals.update(kw)
        # the Analista (CMC user) computes the decision, FS-0307 §3
        return self._decision("special_order", user=self.user, **vals)

    def test_rn003_capacity_not_filled_raises(self):
        """RN-003 ronin L4, 17/12/2026: capacity left empty must not read as «all 500 displaced»."""
        order = self._order()
        with self.assertRaises(UserError) as cm:
            order.action_compute()
        self.assertIn(order._fields["capacity_qty"].string, str(cm.exception))
        self.assertRecordValues(order, [{"state": "draft", "displaced_qty": 0.0, "differential": 0.0}])

    def test_rn003_zero_volume_raises(self):
        """RN-003 ronin L4, 17/12/2026: an order of 0 units has no differential nor minimum price."""
        order = self._order(volume=0.0, capacity_qty=12000.0)
        with self.assertRaises(UserError) as cm:
            order.action_compute()
        self.assertIn(order._fields["volume"].string, str(cm.exception))
        self.assertRecordValues(order, [{"state": "draft", "min_price": 0.0}])

    def test_rn003_filled_inputs_still_compute(self):
        """RN-003 ronin L4, 17/12/2026: with capacity filled the same order computes (500 x 6 = +3.000, accept)."""
        order = self._order(capacity_qty=12000.0)
        order.action_confirm_zeros()  # nothing committed yet: said, not assumed (DL-362)
        order.action_compute()
        self.assertRecordValues(order, [{"state": "done", "displaced_qty": 0.0, "differential": 3000.0, "verdict": "alternative"}])
