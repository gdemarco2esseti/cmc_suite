"""Acceptance FS-0303 AC-05 / AC-06 (E10) - operating leverage at, below and above break-even.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md FS-0303 §7 (esempio Delta [01 §12, cinquini
r.2665-2758]) and §11 «LO non definita a risultato zero; negativa sotto il pareggio, mostrata con la nota
"sotto il pareggio" [01 §13]»; gap_03 RF-DEC-004 (DIFFORME: LO 0,00 al pareggio, ``cmc_cvr.py:272-274``).

CONTRACT (new, for the developer)
- ``cmc.cvr.analysis.leverage_status`` Selection, computed and stored by ``_compute_cvr`` with
  ``operating_leverage``: ``defined`` (operating income > 0), ``undefined`` (operating income zero at the
  currency step: LO -> infinity, ``operating_leverage`` = 0.0 and shown empty), ``below_breakeven``
  (operating income < 0: ``operating_leverage`` negative, = MC / UO, shown with the note).
- Multi-product analyses follow the same rule on the totals.
- ``_cmc_compare_structure()`` returns ``leverage_current`` / ``leverage_alternative`` = None (not 0.0)
  when the profit of that structure is zero (``cmc_cvr.py:337-338``).
Oracle Delta: p 20, v 10, CF 60.000 -> Q* 6.000; LO at 5.000 -5,00; 6.000 not defined; 7.000 7,00;
8.000 4,00; 10.000 2,50; 12.000 2,00. Rigid/flexible [01 §13 esempio (2)]: Q 100, p 20, A v 8 CF 200 -> LO 1,20.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccFs0303Leverage(TransactionCase):
    def _delta(self, volume, **kw):
        vals = {
            "name": "FS-0303 Delta %s" % volume, "mode": "simulazione",
            "date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31),
            "price_unit": 20.0, "variable_unit": 10.0, "fixed_cost": 60000.0, "volume": volume,
        }
        vals.update(kw)
        return self.env["cmc.cvr.analysis"].create(vals)

    def test_ac05_delta_leverage_at_planned_volume(self):
        # FS-0303 AC-05: Delta at 8.000 u -> result 20.000, LO 4,00, a defined leverage
        analysis = self._delta(8000.0)
        self.assertRecordValues(analysis, [{"bep_qty": 6000.0, "operating_leverage": 4.0, "leverage_status": "defined"}])

    def test_ac06_leverage_table_above_breakeven(self):
        # FS-0303 AC-06: LO falls as the volume moves away from break-even (7,00 / 2,50 / 2,00)
        for volume, leverage in ((7000.0, 7.0), (10000.0, 2.5), (12000.0, 2.0)):
            with self.subTest(volume=volume):
                analysis = self._delta(volume)
                self.assertRecordValues(analysis, [{"operating_leverage": leverage, "leverage_status": "defined"}])

    def test_ac06_leverage_undefined_at_breakeven(self):
        # FS-0303 AC-06 / §7.2 «LO mostrata come non definita (risultato = 0)»: never a fake 0,00 leverage
        analysis = self._delta(6000.0)
        self.assertRecordValues(analysis, [{"operating_leverage": 0.0, "leverage_status": "undefined"}])

    def test_ac06_leverage_negative_below_breakeven(self):
        # FS-0303 AC-06 / §11: at 5.000 u (result -10.000) LO = 50.000 / -10.000 = -5,00 with the «below break-even» note
        analysis = self._delta(5000.0)
        self.assertRecordValues(analysis, [{"operating_leverage": -5.0, "leverage_status": "below_breakeven"}])

    def test_leverage_status_follows_a_volume_change(self):
        # FS-0303 §11: the indicator is recomputed with the figures, not frozen at creation
        analysis = self._delta(8000.0)
        analysis.volume = 6000.0
        self.assertEqual(analysis.leverage_status, "undefined")
        analysis.volume = 5000.0
        self.assertRecordValues(analysis, [{"operating_leverage": -5.0, "leverage_status": "below_breakeven"}])

    def test_multiproduct_leverage_undefined_at_breakeven(self):
        # FS-0303 §11 on the totals: MC 1.200 + 400 = 1.600 = CF -> result 0 -> not defined
        analysis = self._delta(0.0, is_multiproduct=True, fixed_cost=1600.0, line_ids=[
            (0, 0, {"qty": 100, "price_unit": 20, "variable_unit": 8}),
            (0, 0, {"qty": 100, "price_unit": 10, "variable_unit": 6}),
        ])
        self.assertRecordValues(analysis, [{"operating_leverage": 0.0, "leverage_status": "undefined"}])

    def test_compare_structure_leverage_undefined_at_zero_profit(self):
        # FS-0303 AC (struttura rigida/flessibile) [01 §13 esempio (2)]: current Q 100 p 20 v 10 CF 1.000 -> profit 0,
        # its LO is not defined (None), never 0,00; alternative A v 8 CF 200 -> U 1.000, LO 1,20
        analysis = self._delta(100.0, variable_unit=10.0, fixed_cost=1000.0)
        cmp = analysis._cmc_compare_structure(8.0, 200.0)
        self.assertEqual(cmp["profit_current"], 0.0)
        self.assertIsNone(cmp["leverage_current"])
        self.assertAlmostEqual(cmp["profit_alternative"], 1000.0)
        self.assertAlmostEqual(cmp["leverage_alternative"], 1.2, places=2)

    def test_compare_structure_rigid_vs_flexible_oracle(self):
        # FS-0303 [01 §13 esempio (2)]: A v 8 CF 200 -> U 1.000 LO 1,20; B v 6 CF 500 -> U 900 LO 1,56
        analysis = self._delta(100.0, variable_unit=8.0, fixed_cost=200.0)
        cmp = analysis._cmc_compare_structure(6.0, 500.0)
        self.assertAlmostEqual(cmp["profit_current"], 1000.0)
        self.assertAlmostEqual(cmp["leverage_current"], 1.2, places=2)
        self.assertAlmostEqual(cmp["profit_alternative"], 900.0)
        self.assertAlmostEqual(cmp["leverage_alternative"], 1.56, places=2)
