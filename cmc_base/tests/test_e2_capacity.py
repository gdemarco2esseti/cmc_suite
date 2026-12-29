"""Lot E2 - FS-0104 §5.3, AC-08..AC-11: capacity in five measures, practical proposed by method, actual read from the
measure registry, warning when the actual exceeds the practical.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §7. Figures: MON theoretical 1,500 h, practical 80% = 1,200 h,
actual 1,150 h (utilisation 95.8%, unused 50 h); VER practical 480 h, actual 520 h.
"""

from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import AUG, SEP, E2Mixin
from .f2_01_common import OCT

OCT_END = date(2026, 10, 31)


@tagged("post_install", "-at_install")
class TestE2Capacity(E2Mixin, TransactionCase):
    """FS-0104 US-05/US-06: an explicit denominator for the coefficients downstream."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Cap")

    def _capacity(self, center=None, user=None, **vals):
        return self.env["cmc.capacity.analysis"].with_user(user or self.manager).with_context(lang="en_US").create({
            "company_id": self.company.id, "center_id": (center or self.mon).id, "date_from": OCT, "date_to": OCT_END,
            "driver_id": self.hours.id, **vals,
        })

    # ---- AC-08: proposed practical capacity ---------------------------------------------------------------------------

    def test_ac08_practical_proposed_at_80_percent(self):
        """AC-08: theoretical 1,500 h, method «80% of theoretical» -> practical proposed 1,200 h."""
        capacity = self._capacity(capacity_theoretical=1500.0)
        self.assertRecordValues(capacity, [{"practical_method": "percent", "practical_percent": 80.0, "capacity_practical": 1200.0}])

    def test_ac08_percent_is_a_company_parameter(self):
        """FS-0104 §6: the default percentage is a parameter (Turney uses 75%)."""
        self.company.cmc_practical_capacity_percent = 75.0
        self.assertEqual(self._capacity(capacity_theoretical=1500.0).capacity_practical, 1125.0)

    def test_rn103_settings_change_leaves_existing_analyses_alone(self):
        """RN-103: the company percentage and peak months are read when an analysis is made, not afterwards: a typed 70 stays."""
        capacity = self._capacity(capacity_theoretical=1500.0, practical_percent=70.0)
        self.assertEqual(capacity.capacity_practical, 1050.0)
        self.company.cmc_practical_capacity_percent = 75.0
        self.company.cmc_peak_months = 6
        capacity.invalidate_recordset()
        self.assertRecordValues(capacity, [{"practical_percent": 70.0, "capacity_practical": 1050.0}])
        later = self._capacity(center=self.ver, capacity_theoretical=1500.0)
        self.assertRecordValues(later, [{"practical_percent": 75.0, "capacity_practical": 1125.0}])

    def test_ac08_practical_follows_theoretical_and_percent(self):
        """AC-08: with the percent method the practical follows the theoretical and the percentage of the record."""
        capacity = self._capacity(capacity_theoretical=1500.0)
        capacity.capacity_theoretical = 1600.0
        self.assertEqual(capacity.capacity_practical, 1280.0)
        capacity.practical_percent = 75.0
        self.assertEqual(capacity.capacity_practical, 1200.0)

    def test_ac08_manual_method_keeps_the_typed_value(self):
        """FS-0104 §5.3: method Manual -> the Controller's figure stays whatever the theoretical."""
        capacity = self._capacity(capacity_theoretical=1500.0, practical_method="manual", capacity_practical=1300.0)
        capacity.capacity_theoretical = 1450.0
        self.assertEqual(capacity.capacity_practical, 1300.0)

    def test_ac08_peak_month_of_the_last_12_months(self):
        """FS-0104 §7.2 «Mese di picco»: the highest monthly actual of the 12 months before (Aug 2026 1,230 h); a month
        older than 12 months (Sep 2025 1,500 h) does not count; the Controller is asked to confirm the month."""
        self._engine_measure(self.hours, self.mon, 1500.0, month=date(2025, 9, 1))
        self._engine_measure(self.hours, self.mon, 1100.0, month=date(2026, 7, 1))
        self._engine_measure(self.hours, self.mon, 1230.0, month=AUG)
        self._engine_measure(self.hours, self.mon, 1180.0, month=SEP)
        capacity = self._capacity(capacity_theoretical=1500.0, practical_method="peak")
        self.assertEqual(capacity.capacity_practical, 1230.0)
        self.assertEqual(capacity.practical_peak_month, AUG)
        self.assertEqual(
            capacity.practical_peak_warning, "Peak month August 2026: confirm it had no overtime nor abnormal delays.",
        )

    def test_ac08_reference_level_default_practical(self):
        """FS-0104 §5.3: the default reference capacity of the coefficients is the practical one."""
        capacity = self._capacity(capacity_theoretical=1500.0)
        self.assertEqual(capacity.reference_level, "practical")
        capacity.reference_level = "normal"
        self.assertEqual(capacity.reference_level, "normal")

    # ---- AC-09: bounds ----------------------------------------------------------------------------------------------

    def test_ac09_practical_above_theoretical_blocked_on_create(self):
        """AC-09: theoretical 1,500 h, practical 1,600 h -> «The practical capacity (1,600) cannot exceed the theoretical
        one (1,500).»"""
        with self.assertRaises(ValidationError) as caught:
            self._capacity(capacity_theoretical=1500.0, practical_method="manual", capacity_practical=1600.0)
        self.assertEqual(str(caught.exception), "The practical capacity (1,600) cannot exceed the theoretical one (1,500).")

    def test_ac09_practical_above_theoretical_blocked_on_write(self):
        """AC-09: same rule when the Controller edits the practical."""
        capacity = self._capacity(capacity_theoretical=1500.0, practical_method="manual", capacity_practical=1200.0)
        with self.assertRaises(ValidationError) as caught:
            capacity.with_user(self.manager).with_context(lang="en_US").write({"capacity_practical": 1600.0})
        self.assertEqual(str(caught.exception), "The practical capacity (1,600) cannot exceed the theoretical one (1,500).")

    def test_ac09_normal_and_budget_above_theoretical_blocked(self):
        """FS-0104 §11: normal and budget <= theoretical, with their own wording."""
        for level, label in (("normal", "normal"), ("budget", "budget")):
            with self.subTest(level=level), self.assertRaises(ValidationError) as caught:
                self._capacity(capacity_theoretical=1500.0, **{"capacity_%s" % level: 1600.0})
            self.assertEqual(str(caught.exception), "The %s capacity (1,600) cannot exceed the theoretical one (1,500)." % label)

    # ---- AC-10: actual read from the registry -------------------------------------------------------------------------

    def test_ac10_actual_read_from_the_measures(self):
        """AC-10: practical 1,200 h and Ore MOD of MON October = 1,150 h -> actual 1,150, utilisation 95.8%, unused
        practical capacity 50 h, no warning."""
        self._measure(self.hours, self.mon, 1150.0)
        capacity = self._capacity(capacity_theoretical=1500.0)
        self.assertEqual(capacity.capacity_actual, 1150.0)
        self.assertAlmostEqual(capacity.utilization_rate, 95.83, places=2)
        self.assertEqual(capacity.capacity_unused_practical, 50.0)
        self.assertFalse(capacity.capacity_warning)

    def test_ac10_collect_rereads_a_changed_measure(self):
        """AC-10 / §8.3: a measure corrected after the first reading is taken by «Collect actual capacity»; the Analyst
        can run it."""
        measure = self._measure(self.hours, self.mon, 1150.0)
        capacity = self._capacity(capacity_theoretical=1500.0)
        measure.with_user(self.analyst).quantity = 1180.0
        capacity.with_user(self.analyst).action_cmc_collect_actual()
        self.assertEqual(capacity.capacity_actual, 1180.0)
        self.assertEqual(capacity.capacity_unused_practical, 20.0)

    def test_ac10_typed_actual_kept(self):
        """Regression (FS-0207 tests): an actual typed at creation is kept, the registry is not read over it."""
        self._measure(self.hours, self.mon, 1150.0)
        self.assertEqual(self._capacity(capacity_theoretical=1500.0, capacity_actual=1000.0).capacity_actual, 1000.0)

    def test_ac10_outsider_cannot_collect(self):
        """FS-0104 §3: an internal user without CdG group cannot read nor collect capacities."""
        capacity = self._capacity(capacity_theoretical=1500.0)
        with self.assertRaises(AccessError):
            capacity.with_user(self.outsider).action_cmc_collect_actual()

    # ---- AC-11: actual above practical -----------------------------------------------------------------------------

    def test_ac11_actual_above_practical_warns(self):
        """AC-11: VER practical 480 h, 520 h in October -> «Verniciatura: the actual capacity (520) exceeds the practical
        one (480): review the practical capacity estimate.», also in the quality checks of the period (QC-11)."""
        capacity = self._capacity(center=self.ver, practical_method="manual", capacity_practical=480.0)
        self._measure(self.hours, self.ver, 520.0)
        action = capacity.with_user(self.analyst).with_context(lang="en_US").action_cmc_collect_actual()
        message = "Verniciatura: the actual capacity (520) exceeds the practical one (480): review the practical capacity estimate."
        self.assertEqual(capacity.with_context(lang="en_US").capacity_warning, message)
        self.assertIn(message, action["params"]["message"])
        self.assertTrue(capacity.is_over_practical)
        period = self._f201_period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-11")
        self.assertRecordValues(result, [{"state": "warning", "count": 1}])

    def test_ac11_collect_query_count_independent_of_analyses(self):
        """NFR / cost of access: the collection runs over every centre of the month: 3 or 30 analyses, same queries."""
        Center = self.env["account.analytic.account"]
        centers = Center.create([
            {"name": "E2 Cap %s" % i, "plan_id": self.plan.id, "company_id": self.company.id, "cmc_center_type": "intermediate"}
            for i in range(33)
        ])
        self.env["cmc.measure.quantity"].create([
            {"driver_id": self.hours.id, "center_id": center.id, "company_id": self.company.id, "date": OCT, "quantity": 100.0}
            for center in centers
        ])
        analyses = self.env["cmc.capacity.analysis"].create([
            {"company_id": self.company.id, "center_id": center.id, "date_from": OCT, "date_to": OCT_END, "driver_id": self.hours.id,
             "practical_method": "manual", "capacity_practical": 200.0, "capacity_actual": 0.0}
            for center in centers
        ])
        few = self._count_queries(lambda: analyses[:3].with_user(self.analyst).action_cmc_collect_actual())
        many = self._count_queries(lambda: analyses[3:].with_user(self.analyst).action_cmc_collect_actual())
        self.assertEqual(set(analyses.mapped("capacity_actual")), {100.0})
        self.assertLessEqual(many, few + 5, "30 analyses must cost the queries of 3")
