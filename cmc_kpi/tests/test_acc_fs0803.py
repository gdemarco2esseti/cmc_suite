"""FS-0803 acceptance (E9, Fase 1 «numeri giusti»): normalised KPI score by polarity, configurable cap.

Source: docs/specifiche-2026-12/08_reporting_kpi_analisi_bilancio.md, FS-0803 §6 «Regola di normalizzazione»,
§8.1-8.2 (Beta, ottobre N) and AC-04 / AC-05 / AC-06 / AC-08; gap_08 «Scorecard che punisce troppo i KPI più basso
è meglio».

CONTRACT (binding for the developer; replaces common.py §4 "score = min(max(100 + gap_pct, 0), 150)")
- ``cmc.kpi.value.score`` (target != 0): higher is better = value / target x 100; lower is better = target / value
  x 100 (value 0 -> the cap); clamped to [0, cap]. ``gap_pct``, ``status`` and the target-0 rule (score = 100 +
  signed difference, test_kpi_run.test_zero_target_uses_the_difference) are unchanged.
- The cap is the «Limite punteggio KPI» of the scorecard: ``cmc.kpi.scorecard.score_cap`` Float, default 120.0.
  The KPI value rows (no scorecard) are capped at the default 120; a scorecard aggregates the KPI scores capped
  at ITS ``score_cap`` (so a scorecard with cap 150 sees the raw 125 of RESI).

Oracle (FS-0803 §8.1 values / targets, weights; KPI values typed as constant formulas, unit number):
  Financial 40: ROS 5.50 vs 6.00 higher (50) -> 91.6667; MdC 32.93 vs 32.00 higher (50) -> 102.9063 => 97.2865
  Customer 20:  OTD 94.00 vs 95.00 higher (60) -> 98.9474; RESI 0.80 vs 1.00 lower (40) -> raw 125 -> 120 => 107.3684
  Internal 25:  OEE 75.21 vs 80.00 higher (50) -> 94.0125; SCRAP 3.00 vs 2.00 lower (50) -> 66.6667 => 80.3396
  Learning 15:  training hours 14 vs 20 higher (100) -> 70.0 => 70.0
  Total 0.40 x 97.2865 + 0.20 x 107.3684 + 0.25 x 80.3396 + 0.15 x 70 = 90.9732 (manual: 90,97).
  Today (100 + gap, cap 150): SCRAP 50.0 -> Internal 72.0063, total 88.89.
  Cap 150 on the scorecard: RESI 125 -> Customer 0.6 x 98.9474 + 0.4 x 125 = 109.3684.
"""

from odoo.tests import tagged

from .common import JAN, KpiCase

# (code, value, target, direction, perspective, weight in the perspective)
BETA_KPIS = (
    ("acc_ros", 5.50, 6.00, "higher", "financial", 50.0),
    ("acc_mdc", 32.93, 32.00, "higher", "financial", 50.0),
    ("acc_otd", 94.00, 95.00, "higher", "customer", 60.0),
    ("acc_resi", 0.80, 1.00, "lower", "customer", 40.0),
    ("acc_oee", 75.21, 80.00, "higher", "internal", 50.0),
    ("acc_scrap", 3.00, 2.00, "lower", "internal", 50.0),
    ("acc_training", 14.0, 20.0, "higher", "learning", 100.0),
)
PERSPECTIVE_WEIGHTS = {"financial": 40.0, "customer": 20.0, "internal": 25.0, "learning": 15.0}


@tagged("post_install", "-at_install")
class TestAccFs0803Score(KpiCase):
    def _beta_kpis(self):
        return {
            code: self._kpi(code, "formula", formula=repr(value), target_value=target, direction=direction,
                            perspective=perspective, unit="number", red_tolerance_pct=50.0)
            for code, value, target, direction, perspective, _weight in BETA_KPIS
        }

    def _beta_scorecard(self, kpis, **vals):
        return self.env["cmc.kpi.scorecard"].create({
            "name": "Scorecard Beta N", **vals,
            "perspective_ids": [(0, 0, {"perspective": key, "weight": weight}) for key, weight in PERSPECTIVE_WEIGHTS.items()],
            "line_ids": [(0, 0, {"kpi_id": kpis[code].id, "weight": weight}) for code, *_rest, weight in BETA_KPIS],
        })

    def _beta_run(self, kpis, scorecard):
        # isolated from the demo KPIs and scorecards of the company
        return self._run(JAN, kpi_ids=[(6, 0, [kpi.id for kpi in kpis.values()])], scorecard_ids=[(6, 0, scorecard.ids)])

    def _result(self, run, scorecard, perspective=False):
        rows = run.scorecard_result_ids.filtered(lambda r: r.scorecard_id == scorecard and r.date == JAN and r.perspective == perspective)
        self.assertEqual(len(rows), 1, "expected one scorecard result for %s" % perspective)
        return rows

    def test_fs0803_ac04_higher_is_better_value_over_target(self):
        # FS-0803 AC-04: ROS 5,50 % vs target 6,00 % (higher is better) -> 5,50 / 6,00 x 100 = 91,67
        kpis = self._beta_kpis()
        run = self._beta_run(kpis, self._beta_scorecard(kpis))
        self.assertAlmostEqual(self._val(run, kpis["acc_ros"], JAN).score, 91.666667, places=4)

    def test_fs0803_ac05_lower_is_better_capped_at_120(self):
        # FS-0803 AC-05: RESI 0,80 % vs 1,00 % (lower is better), cap 120: raw 1,00 / 0,80 x 100 = 125 -> 120,00
        kpis = self._beta_kpis()
        run = self._beta_run(kpis, self._beta_scorecard(kpis))
        self.assertAlmostEqual(self._val(run, kpis["acc_resi"], JAN).score, 120.0, places=4)

    def test_fs0803_ac06_lower_is_better_target_over_value(self):
        # FS-0803 AC-06: SCARTI 3,00 % vs 2,00 % (lower is better) -> 2 / 3 x 100 = 66,67 (today 100 - 50 = 50)
        kpis = self._beta_kpis()
        run = self._beta_run(kpis, self._beta_scorecard(kpis))
        self.assertAlmostEqual(self._val(run, kpis["acc_scrap"], JAN).score, 66.666667, places=4)

    def test_fs0803_higher_is_better_over_cap(self):
        # FS-0803 §6: the score never exceeds the cap (120 by default): 1,30 vs 1,00 higher -> 130 -> 120 (today 130)
        kpi = self._kpi("acc_over", "formula", formula="1.3", target_value=1.0, unit="number")
        kpis = self._beta_kpis()
        run = self._run(JAN, kpi_ids=[(6, 0, [kpi.id, *(k.id for k in kpis.values())])], scorecard_ids=[(6, 0, self._beta_scorecard(kpis).ids)])
        self.assertAlmostEqual(self._val(run, kpi, JAN).score, 120.0, places=4)

    def test_fs0803_scorecard_default_cap_is_120(self):
        # FS-0803 §5.1: «Limite punteggio KPI», mandatory, example and default 120
        kpis = self._beta_kpis()
        self.assertEqual(self._beta_scorecard(kpis).score_cap, 120.0)

    def test_fs0803_ac08_perspectives_and_total(self):
        # FS-0803 AC-08 / §8.2: Financial 97,29, Customer 107,37, Internal 80,34, Learning 70,00, total 90,97
        kpis = self._beta_kpis()
        scorecard = self._beta_scorecard(kpis)
        run = self._beta_run(kpis, scorecard)
        for perspective, score in (("financial", 97.29), ("customer", 107.37), ("internal", 80.34), ("learning", 70.0)):
            with self.subTest(perspective=perspective):
                self.assertAlmostEqual(self._result(run, scorecard, perspective).score, score, places=2)
        self.assertAlmostEqual(self._result(run, scorecard).score, 90.97, places=2)

    def test_fs0803_scorecard_cap_is_configurable(self):
        # FS-0803 §5.1 / gap_08: the cap is a parameter of the scorecard: at 150 RESI counts 125 -> Customer 109,37
        kpis = self._beta_kpis()
        scorecard = self._beta_scorecard(kpis, score_cap=150.0)
        run = self._beta_run(kpis, scorecard)
        self.assertAlmostEqual(self._result(run, scorecard, "customer").score, 109.368421, places=3)
