"""RN-001 L5 (ronin, E9 / FS-0803 §6): a negative target must not turn the score upside down.

The E9 score is value / target x 100 (higher is better) and target / value x 100 (lower is better). With a target
below 0 those ratios run the wrong way: a loss of -20,000 against a budgeted loss of -50,000 is BETTER than plan
(the traffic light says green) but v / t gives 40. Rule fixed with the user (17/12/2026, "tutte e tre"):

- target < 0 -> score = 100 + gap %, gap % = (value - target) / |target| x 100 (higher is better) or
  (target - value) / |target| x 100 (lower is better); then the same cap (120 by default / scorecard cap) and
  floor 0 as every other score. The direction of the score agrees with the traffic light.
- target > 0 -> unchanged (v / t, t / v); target 0 -> unchanged (100 + difference).

Hand numbers, target -50,000:
  higher: -20,000 -> gap +60 % green, 100 + 60 = 160 -> cap 120; -80,000 -> gap -60 % red, score 40;
          -50,000 -> gap 0 green, score 100; -150,000 -> gap -200 % -> 100 - 200 = -100 -> floor 0.
  lower:  -80,000 -> gap +60 % green, score 120 (cap); -20,000 -> gap -60 % red, score 40.
Non regression (target > 0): 1.3 vs 1.0 higher -> 120 (cap of 130); 8 vs 10 lower -> 10 / 8 x 100 = 125 -> 120;
  12 vs 10 lower -> 10 / 12 x 100 = 83.3333 (100 + gap would give 80: the E9 ratio stays).

Contract for the model developer: ``_measure`` in ``cmc_kpi/models/cmc_kpi_run.py`` (or whatever replaces it);
``cmc.kpi.value`` fields ``score`` / ``gap_pct`` / ``status`` unchanged.
"""

from odoo.tests import tagged

from .common import JAN, KpiCase


@tagged("post_install", "-at_install")
class TestRnL5NegativeTarget(KpiCase):
    def _score(self, value, target, direction="higher", code="rn_neg"):
        kpi = self._kpi(code, "formula", formula=repr(float(value)), target_value=target, direction=direction, unit="amount")
        run = self._run(JAN, kpi_ids=[(6, 0, kpi.ids)])
        return self._val(run, kpi, JAN)

    def test_rn001_negative_target_higher_better_beats_plan_capped(self):
        # RN-001 L5 / E9: -20,000 vs target -50,000 (higher better) is better than plan: green AND a high score
        row = self._score(-20000.0, -50000.0)
        self.assertEqual(row.status, "green")
        self.assertAlmostEqual(row.gap_pct, 60.0, places=4)
        self.assertAlmostEqual(row.score, 120.0, places=4, msg="100 + 60 % capped at 120, never v / t = 40")

    def test_rn001_negative_target_higher_better_misses_plan(self):
        # RN-001 L5 / E9: -80,000 vs -50,000 is worse than plan: red, score 100 - 60 = 40 (v / t would give 160 -> 120)
        row = self._score(-80000.0, -50000.0)
        self.assertEqual(row.status, "red")
        self.assertAlmostEqual(row.score, 40.0, places=4)

    def test_rn001_negative_target_on_plan_is_100(self):
        # RN-001 L5 / E9: on target -> 100
        row = self._score(-50000.0, -50000.0)
        self.assertEqual(row.status, "green")
        self.assertAlmostEqual(row.score, 100.0, places=4)

    def test_rn001_negative_target_floor_zero(self):
        # RN-001 L5 / E9: the same floor 0 applies: -150,000 vs -50,000 -> 100 - 200 = -100 -> 0
        row = self._score(-150000.0, -50000.0)
        self.assertEqual(row.status, "red")
        self.assertAlmostEqual(row.score, 0.0, places=4)

    def test_rn001_negative_target_lower_better_beats_plan(self):
        # RN-001 L5 / E9: lower is better, -80,000 vs -50,000 is better: green, 100 + 60 -> 120
        row = self._score(-80000.0, -50000.0, direction="lower")
        self.assertEqual(row.status, "green")
        self.assertAlmostEqual(row.score, 120.0, places=4)

    def test_rn001_negative_target_lower_better_misses_plan(self):
        # RN-001 L5 / E9: lower is better, -20,000 vs -50,000 is worse: red, score 40 (never the 'inf' of t / v)
        row = self._score(-20000.0, -50000.0, direction="lower")
        self.assertEqual(row.status, "red")
        self.assertAlmostEqual(row.score, 40.0, places=4)

    def test_rn001_score_direction_agrees_with_traffic_light(self):
        # RN-001 L5: with a negative target, a greener value never scores lower than a redder one
        better = self._score(-30000.0, -50000.0, code="rn_better")
        worse = self._score(-70000.0, -50000.0, code="rn_worse")
        self.assertEqual((better.status, worse.status), ("green", "red"))
        self.assertGreater(better.score, worse.score)

    def test_rn001_positive_target_unchanged(self):
        # RN-001 L5 non regression: a positive target keeps the E9 ratios v / t and t / v
        self.assertAlmostEqual(self._score(1.3, 1.0, code="rn_pos_hi").score, 120.0, places=4)
        self.assertAlmostEqual(self._score(8.0, 10.0, direction="lower", code="rn_pos_lo_cap").score, 120.0, places=4)
        self.assertAlmostEqual(self._score(12.0, 10.0, direction="lower", code="rn_pos_lo").score, 83.333333, places=4)
