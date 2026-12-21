"""Lot E3 - FS-0102 US-02 / US-03: estimate K and v from history, both methods side by side, observation months.

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §3. Numbers: FS-0102 §8 (see e3_common).
"""

import re
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e3_common import (
    HOURS,
    JUN26,
    M_EXCLUDED,
    M_NOT_SEPARABLE,
    MONTHS,
    NUMBER,
    E3Mixin,
)

R2_MONTHS = [date(2025, m, 1) for m in range(1, 7)]
# R2 = 0.4496 (rounded 45 %): C = 1,000 + 2 Q + noise
R2_HOURS = [100, 200, 300, 400, 500, 600]
R2_COSTS = [1100, 1700, 1900, 1600, 1700, 1900]


@tagged("post_install", "-at_install")
class TestE3Estimate(E3Mixin, TransactionCase):
    """FS-0102 §7.1: the Analyst estimates the function from the Actual months, the result is a proposal."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e3_setup("Est")
        # AC-05: a second driver of SG measured 800 h in every month of the first half of the history
        cls.flat = cls.env["cmc.cost.driver"].create({"name": "flat hours", "code": "E3ESTFLAT", "company_id": cls.company.id})
        cls.env["cmc.measure.quantity"].create([
            {"driver_id": cls.flat.id, "center_id": cls.sg.id, "company_id": cls.company.id, "date": month, "quantity": 800.0}
            for month in MONTHS[:6]
        ])
        # AC-07: a weak relation on another nature and driver of SG
        cls.cleaning = cls.env["cmc.cost.element"].create({"name": "Pulizie", "code": "E3ESTPUL", "company_id": cls.company.id})
        cls.visits = cls.env["cmc.cost.driver"].create({"name": "visits", "code": "E3ESTVIS", "company_id": cls.company.id})
        cls._e3_history(cls.sg, cls.cleaning, cls.visits, zip(R2_MONTHS, R2_HOURS, R2_COSTS, strict=True))

    # ---- AC-02 / AC-03 ---------------------------------------------------------------------------------------------

    def test_ac02_high_low(self):
        """FS-0102 AC-02: high-low on Jun-26 (560 h; 9,600) and Sep-26 (1,100 h; 14,700): v 9.4444, K 4,311.11."""
        fn = self._function(method="high_low")
        fn.with_user(self.analyst).action_estimate()
        self.assertAlmostEqual(fn.variable_rate, 9.4444, places=4)
        self.assertAlmostEqual(fn.fixed_amount, 4311.11, places=2)

    def test_ac03_least_squares_with_points_and_range(self):
        """FS-0102 AC-03: OLS v 9.6433, K 4,111.21, R2 0.9982, 12 points, range 560-1,100 filled from the data."""
        fn = self._function(method="ols")
        fn.with_user(self.analyst).action_estimate()
        self.assertAlmostEqual(fn.variable_rate, 9.6433, places=4)
        self.assertAlmostEqual(fn.fixed_amount, 4111.21, places=2)
        self.assertAlmostEqual(fn.r2, 0.9982, places=4)
        self.assertRecordValues(fn, [{
            "point_count": 12, "range_min": 560.0, "range_max": 1100.0, "data_range_min": 560.0, "data_range_max": 1100.0,
            "state": "draft", "origin": "estimated",
        }])

    def test_ac02_ac03_other_method_side_by_side(self):
        """FS-0102 §7.1 step 2 / §5.2: the result of the other method is kept for comparison."""
        ols = self._function(method="ols")
        ols.with_user(self.analyst).action_estimate()
        self.assertAlmostEqual(ols.alt_variable_rate, 9.4444, places=4)
        self.assertAlmostEqual(ols.alt_fixed_amount, 4311.11, places=2)
        high_low = self._function(name="Energia SG hl", method="high_low")
        high_low.with_user(self.analyst).action_estimate()
        self.assertAlmostEqual(high_low.alt_variable_rate, 9.6433, places=4)
        self.assertAlmostEqual(high_low.alt_fixed_amount, 4111.21, places=2)
        self.assertAlmostEqual(high_low.r2, 0.9982, places=4, msg="R2 of the regression, shown beside high-low too")

    def test_number_and_proposed_state(self):
        """FS-0102 §5.2 / §7.1 step 3: a progressive number FC-yyyy-nnn, born Proposed."""
        fn = self._function()
        self.assertRegex(fn.number, NUMBER)
        self.assertEqual(fn.state, "draft")
        self.assertNotEqual(self._function(name="second").number, fn.number)

    # ---- AC-04 / AC-05 ---------------------------------------------------------------------------------------------

    def test_ac04_fewer_months_than_minimum(self):
        """FS-0102 AC-04: 4 months with cost and measure, minimum 6 -> refused with both numbers."""
        fn = self._function(date_to=date(2026, 2, 28))
        msg = "At least 6 months with cost and measure are needed to estimate a cost function (available: 4)."
        with self.assertRaisesRegex(UserError, re.escape(msg)), self.env.cr.savepoint():
            fn.with_user(self.analyst).action_estimate()

    def test_ac04_minimum_is_a_company_parameter(self):
        """FS-0102 §6: the minimum is a parameter, default 6; lowered to 4 the same 4 months estimate."""
        self.assertEqual(self.company.cmc_cost_function_min_months, 6)
        self.assertAlmostEqual(self.company.cmc_cost_function_r2_threshold, 0.70)
        self.company.cmc_cost_function_min_months = 4
        fn = self._function(date_to=date(2026, 2, 28))
        fn.with_user(self.analyst).action_estimate()
        self.assertEqual(fn.point_count, 4)

    def test_ac05_driver_does_not_vary(self):
        """FS-0102 AC-05: 6 months all at 800 h and different costs -> cost and volume not separable."""
        fn = self._function(driver_id=self.flat.id, date_to=date(2026, 4, 30))
        with self.assertRaisesRegex(UserError, re.escape(M_NOT_SEPARABLE)), self.env.cr.savepoint():
            fn.with_user(self.analyst).action_estimate()

    # ---- AC-06 / US-03 ---------------------------------------------------------------------------------------------

    def test_ac06_observation_months_loaded(self):
        """FS-0102 §5.2: one row per month with cost and measure, all included."""
        fn = self._function()
        fn.with_user(self.analyst).action_load_observations()
        rows = fn.observation_ids.sorted("month")
        self.assertEqual(rows.mapped("month"), MONTHS)
        self.assertEqual(rows.mapped("quantity"), [float(q) for q in HOURS])
        self.assertEqual(rows[7].cost, 9600.0)
        self.assertTrue(all(rows.mapped("included")))

    def test_ac06_exclusion_needs_a_note(self):
        """FS-0102 AC-06: excluding Jun-26 without a note is refused."""
        fn = self._function()
        fn.with_user(self.analyst).action_load_observations()
        june = fn.observation_ids.filtered(lambda row: row.month == JUN26)
        with self.assertRaisesRegex(ValidationError, re.escape(M_EXCLUDED)), self.env.cr.savepoint():
            june.with_user(self.analyst).write({"included": False})

    def test_ac06_excluded_month_leaves_points_and_range(self):
        """FS-0102 AC-06: with the note «fermo impianto 2 settimane» the estimate uses 11 points, range min 640."""
        fn = self._function()
        fn.with_user(self.analyst).action_load_observations()
        june = fn.observation_ids.filtered(lambda row: row.month == JUN26)
        june.with_user(self.analyst).write({"included": False, "note": "fermo impianto 2 settimane"})
        fn.with_user(self.analyst).action_estimate()
        self.assertRecordValues(fn, [{"point_count": 11, "range_min": 640.0, "range_max": 1100.0, "data_range_min": 640.0}])
        self.assertAlmostEqual(fn.variable_rate, 9.7746, places=4)

    def test_ac06_reload_keeps_the_choice(self):
        """FS-0102 US-03: reloading the months does not bring an excluded month back."""
        fn = self._function()
        fn.with_user(self.analyst).action_load_observations()
        fn.observation_ids.filtered(lambda row: row.month == JUN26).with_user(self.analyst).write(
            {"included": False, "note": "fermo impianto 2 settimane"}
        )
        fn.with_user(self.analyst).action_load_observations()
        june = fn.observation_ids.filtered(lambda row: row.month == JUN26)
        self.assertRecordValues(june, [{"included": False, "note": "fermo impianto 2 settimane"}])
        self.assertEqual(len(fn.observation_ids), 12)

    # ---- AC-07 -----------------------------------------------------------------------------------------------------

    def test_ac07_weak_r2_saved_proposed_with_warning(self):
        """FS-0102 AC-07: R2 0.45 under 0.70 -> still Proposed, warning visible to the Controller too."""
        fn = self._function(element_id=self.cleaning.id, driver_id=self.visits.id, date_from=R2_MONTHS[0], date_to=date(2025, 6, 30))
        fn.with_user(self.analyst).action_estimate()
        msg = "The driver explains only 45% of the cost variation: check the driver or the abnormal months before approving."
        self.assertEqual(fn.state, "draft")
        self.assertEqual(fn.with_user(self.manager).r2_warning, msg)

    def test_ac07_good_r2_no_warning(self):
        """FS-0102 §11: R2 0.9982 above the threshold: no warning."""
        fn = self._function()
        fn.with_user(self.analyst).action_estimate()
        self.assertFalse(fn.r2_warning)

    # ---- §11 range only narrowed -----------------------------------------------------------------------------------

    def test_range_can_only_be_narrowed(self):
        """FS-0102 §11: the range may shrink by hand, never grow beyond the observed volumes."""
        fn = self._function()
        fn.with_user(self.analyst).action_estimate()
        fn.with_user(self.analyst).write({"range_min": 600.0, "range_max": 1000.0})
        msg = "The relevant range cannot exceed the observed volumes (560-1,100)."
        with self.assertRaisesRegex(ValidationError, re.escape(msg)), self.env.cr.savepoint():
            fn.with_user(self.analyst).write({"range_min": 500.0})
        with self.assertRaisesRegex(ValidationError, re.escape(msg)), self.env.cr.savepoint():
            fn.with_user(self.analyst).write({"range_max": 1200.0})

    # ---- rights (spec §3) ------------------------------------------------------------------------------------------

    def test_rights_analyst_estimates_outsider_cannot(self):
        """FS-0102 §3: the Analyst launches estimates and proposes; a user outside CdG neither reads nor estimates."""
        fn = self._function()
        fn.with_user(self.analyst).action_estimate()
        self.assertEqual(fn.create_uid, self.analyst)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            fn.with_user(self.outsider).read(["number"])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            fn.with_user(self.outsider).action_estimate()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            fn.with_user(self.analyst).unlink()

    # ---- cost of the estimate --------------------------------------------------------------------------------------

    def test_estimate_query_count_independent_of_months(self):
        """AD-208 NFR: 12 observation months cost the queries of 6 (grouped reads, one batched create)."""
        small = self._function(name="six", date_to=date(2026, 4, 30))
        big = self._function(name="twelve")
        budget = self._count_queries(lambda: small.with_user(self.analyst).action_estimate())
        big_count = self._count_queries(lambda: big.with_user(self.analyst).action_estimate())
        self.assertLessEqual(big_count, budget + 2, "the estimate must not cost one query per month")
        self.assertEqual(small.point_count, 6)
