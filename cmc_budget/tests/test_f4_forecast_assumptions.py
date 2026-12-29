"""Lot F, piece F4 - FS-0102 §8.3 / AC-09: a rolling forecast declares the cost functions that split its actuals.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F4: the texts of ``_cmc_split_semi_variable`` become ``assumption_ids`` of the
forecast version, one ``cmc.plan.version.assumption`` per text, the text in ``name``. The numbers do not change.

Fixture (cutoff 28 Feb 2033), center S, energy, function K 300 v 5, range 50-150:
  Jan 1,000 at 100 h -> variable 500, fixed 500; Feb 1,300 at 200 h (outside the range) -> variable 1,000, fixed 300.
"""

from odoo.tests.common import tagged

from .common import CmcBudgetCase, d


@tagged("post_install", "-at_install")
class TestF4ForecastAssumptions(CmcBudgetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.c_s = cls._center("BUD f4 S")
        cls.budget = cls._version(name="BUD f4 2033")
        cls.budget._cmc_budget_add({"center_id": cls.c_s.id, "element_id": cls.energy.id, "behavior": "fixed"}, 12000.0)
        cls.env["cmc.plan.version.assumption"].create({"version_id": cls.budget.id, "name": "Energy price +2 %", "note": "Supplier offer"})
        cls._cost(cls.c_s, 1000.0, d(1, 10), element=cls.energy, behavior="semi_variable")
        cls._cost(cls.c_s, 1300.0, d(2, 10), element=cls.energy, behavior="semi_variable")
        cls._qty(cls.mh, cls.c_s, 1, 100.0)
        cls._qty(cls.mh, cls.c_s, 2, 200.0)

    def _function(self, range_max=150.0):
        function = self.env["cmc.cost.function"].create({
            "name": "BUD f4 fn", "company_id": self.company.id, "center_id": self.c_s.id, "element_id": self.energy.id,
            "driver_id": self.mh.id, "behavior": "semi_variable", "fixed_amount": 300.0, "variable_rate": 5.0,
            "range_min": 50.0, "range_max": range_max,
        })
        function.with_user(self.manager).action_approve()
        return function

    def _forecast(self):
        self._approve(self.budget)
        return self.budget.with_user(self.manager)._cmc_rolling_forecast(d(2, 28)).sudo()

    def test_numbers_do_not_change(self):
        """Contract F4: the actual months are split as today."""
        self._function()
        lines = self._forecast().budget_line_ids.filtered(lambda line: line.date <= d(2))
        self.assertEqual(
            {(line.date.month, line.behavior): line.figure for line in lines},
            {(1, "fixed"): 500.0, (1, "variable"): 500.0, (2, "fixed"): 300.0, (2, "variable"): 1000.0},
        )

    def test_forecast_declares_function_and_out_of_range(self):
        """AC-09: the function once (two months use it), February outside the range, and what the budget already assumed."""
        function = self._function()
        forecast = self._forecast()
        warning = function._cmc_out_of_range_text(self.energy, self.c_s, 200.0)
        self.assertTrue(warning, "precondition: 200 is outside 50-150")
        self.assertEqual(
            sorted(forecast.assumption_ids.mapped("name")), sorted(["Energy price +2 %", function._cmc_assumption_text(), warning]),
        )
        self.assertEqual(self.budget.assumption_ids.mapped("name"), ["Energy price +2 %"], "the approved budget is not touched")

    def test_in_range_declares_the_function_only(self):
        """FS-0102 §8.3: every month inside the range: one line, the function."""
        function = self._function(range_max=500.0)
        self.assertEqual(
            sorted(self._forecast().assumption_ids.mapped("name")), sorted(["Energy price +2 %", function._cmc_assumption_text()]),
        )

    def test_no_function_no_new_assumption(self):
        """Nothing was used, nothing is declared: the forecast keeps the assumptions of the budget only."""
        self.assertEqual(self._forecast().assumption_ids.mapped("name"), ["Energy price +2 %"])
