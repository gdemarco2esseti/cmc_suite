"""Fix pre-corso, corsia B2 - pure helpers of cmc_utils (K5 / AD-127, K11: M23, M96, T10).

CONTRACT (DISPATCH_fix.md par. 1, K5 and K11)
- ``prorate(amount, source, target, base="days") -> float``: source/target = (date_from, date_to), bounds included;
  "days": amount * days(source & target) / days(source); "months": amount * months(source & target) / months(source)
  with months = len(month_range(...)); empty intersection -> 0.0; inverted source -> ValueError; no rounding.
- ``is_whole_months(date_from, date_to) -> bool``: date_from first of a month and date_to end of a month.
- ``simple_payback(one_time_cost, annual_saving)`` -> None when annual_saving <= 0 (M23).
- ``equivalent_units`` / ``process_cost_report``: negative FIFO equivalent units -> explicit ValueError (M96).
- T10: the ValueError messages of cmc_utils are translatable (``LazyTranslate``): ``err.args[0]`` is a lazy term.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged
from odoo.tools.translate import LazyGettext

from odoo.addons.cmc_base.models import cmc_utils


def _helper(name):
    # why getattr: the helper is written by the model-dev of the lane; the module must load before it exists
    return getattr(cmc_utils, name, None)


@tagged("post_install", "-at_install")
class TestFixCourseB2Prorate(TransactionCase):
    """K5 / AD-127: a figure defined on one period is used on another only pro rata temporis."""

    def setUp(self):
        super().setUp()
        self.prorate = _helper("prorate")
        self.is_whole_months = _helper("is_whole_months")
        self.assertTrue(self.prorate, "cmc_utils.prorate is missing (K5)")
        self.assertTrue(self.is_whole_months, "cmc_utils.is_whole_months is missing (K5)")

    def test_k5_prorate_days_across_year_end(self):
        # K5 / F34: a yearly figure on a span crossing the year end keeps only the overlapping days
        year_2025 = (date(2025, 1, 1), date(2025, 12, 31))
        self.assertAlmostEqual(self.prorate(365.0, year_2025, (date(2025, 12, 1), date(2026, 1, 31))), 31.0)
        winter = (date(2025, 12, 1), date(2026, 1, 31))  # 62 days
        self.assertAlmostEqual(self.prorate(620.0, winter, (date(2026, 1, 1), date(2026, 1, 31))), 310.0)

    def test_k5_prorate_days_is_the_default_and_not_rounded(self):
        # K5: base="days" by default; the caller rounds
        source = (date(2026, 1, 1), date(2026, 1, 3))
        self.assertAlmostEqual(self.prorate(100.0, source, (date(2026, 1, 1), date(2026, 1, 1))), 100.0 / 3, places=9)

    def test_k5_prorate_months(self):
        # K5 / M34: a yearly capacity on a quarterly run = 3/12
        year = (date(2026, 1, 1), date(2026, 12, 31))
        self.assertAlmostEqual(self.prorate(1200.0, year, (date(2026, 1, 1), date(2026, 3, 31)), base="months"), 300.0)
        self.assertAlmostEqual(self.prorate(1200.0, year, (date(2026, 11, 1), date(2027, 2, 28)), base="months"), 200.0)

    def test_k5_prorate_empty_intersection_is_zero(self):
        # K5: no overlap, no share
        year = (date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(self.prorate(1200.0, year, (date(2027, 1, 1), date(2027, 1, 31))), 0.0)
        self.assertEqual(self.prorate(1200.0, year, (date(2027, 1, 1), date(2027, 1, 31)), base="months"), 0.0)

    def test_k5_prorate_inverted_source_raises(self):
        # K5: an inverted source period is a programming error, never a silent 0
        with self.assertRaises(ValueError):
            self.prorate(100.0, (date(2026, 12, 31), date(2026, 1, 1)), (date(2026, 1, 1), date(2026, 1, 31)))

    def test_k5_is_whole_months(self):
        # K5 / M22: ABC runs cover whole months (facts are monthly, AD-105)
        self.assertTrue(self.is_whole_months(date(2026, 3, 1), date(2026, 5, 31)))
        self.assertTrue(self.is_whole_months(date(2028, 2, 1), date(2028, 2, 29)))
        self.assertFalse(self.is_whole_months(date(2026, 3, 15), date(2026, 5, 31)))
        self.assertFalse(self.is_whole_months(date(2026, 3, 1), date(2026, 5, 30)))
        self.assertFalse(self.is_whole_months(date(2028, 2, 1), date(2028, 2, 28)))


@tagged("post_install", "-at_install")
class TestFixCourseB2PureHelpers(TransactionCase):
    """K11: helpers answer "not computable" or fail loud instead of returning a misleading number."""

    def test_m23_simple_payback_without_saving_is_none(self):
        # M23 / K11: no saving, no payback (0.0 read as "immediate" was the bug)
        self.assertIsNone(cmc_utils.simple_payback(1000.0, 0.0))
        self.assertIsNone(cmc_utils.simple_payback(1000.0, -10.0))
        self.assertAlmostEqual(cmc_utils.simple_payback(1000.0, 250.0), 4.0)

    def test_m96_fifo_negative_equivalent_units_raise(self):
        # M96 / K11: FIFO with more work in the beginning WIP than in the period is inconsistent data
        with self.assertRaises(ValueError):
            cmc_utils.equivalent_units("fifo", 0.0, 0.0, 0.0, beginning_units=100.0, beginning_pct=50.0)

    def test_m96_process_cost_report_fifo_negative_raises(self):
        # M96: the report surfaces the same error instead of a negative cost per unit
        # units balance (100 + 10 = 20 + 90) but FIFO EU = 20 + 90*0% - 100*80% = -60
        units = {"beginning": 100.0, "started": 10.0, "completed": 20.0, "ending": 90.0,
                 "normal_spoiled": 0.0, "abnormal_spoiled": 0.0}
        elements = {"conversion": {"ending_pct": 0.0, "beginning_pct": 80.0, "beginning_cost": 50.0, "period_cost": 10.0}}
        with self.assertRaises(ValueError):
            cmc_utils.process_cost_report("fifo", units, elements)

    def test_m96_weighted_average_unaffected(self):
        # M96: the weighted average never subtracts the beginning work
        self.assertAlmostEqual(
            cmc_utils.equivalent_units("weighted_average", 0.0, 0.0, 0.0, beginning_units=100.0, beginning_pct=50.0), 0.0
        )

    def _lazy_message(self, func, *args, **kwargs):
        with self.assertRaises(ValueError) as caught:
            func(*args, **kwargs)
        return caught.exception.args[0]

    def test_t10_value_errors_are_translatable(self):
        # T10 / K11: the messages reach the user (process costing, scenarios): they are lazy translated terms
        cases = [
            (cmc_utils.month_range, (date(2026, 2, 1), date(2026, 1, 1)), {}),
            (cmc_utils.equivalent_units, ("lifo", 1.0, 0.0, 0.0), {}),
            (cmc_utils.equivalent_units, ("fifo", 0.0, 0.0, 0.0), {"beginning_units": 100.0, "beginning_pct": 50.0}),
            (cmc_utils.high_low, ([(1.0, 1.0)],), {}),
            (cmc_utils.process_cost_report, (
                "weighted_average",
                {"beginning": 0.0, "started": 10.0, "completed": 5.0, "ending": 0.0, "normal_spoiled": 0.0, "abnormal_spoiled": 0.0},
                {},
            ), {}),
        ]
        for func, args, kwargs in cases:
            message = self._lazy_message(func, *args, **kwargs)
            self.assertIsInstance(message, LazyGettext, "%s: ValueError message is not translatable" % func.__name__)

    def test_t10_prorate_error_is_translatable(self):
        # T10: the new K5 helper follows the same rule
        prorate = _helper("prorate")
        self.assertTrue(prorate, "cmc_utils.prorate is missing (K5)")
        message = self._lazy_message(prorate, 1.0, (date(2026, 2, 1), date(2026, 1, 1)), (date(2026, 1, 1), date(2026, 1, 31)))
        self.assertIsInstance(message, LazyGettext)
