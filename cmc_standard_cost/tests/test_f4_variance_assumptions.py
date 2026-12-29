"""Lot F, piece F4 - FS-0102 §8.3 / AC-09: the standard variance run declares the cost functions it used.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F4: the texts of ``_cmc_split_semi_variable`` reach
``cmc.run.register.assumptions`` through ``_cmc_add_assumptions``. The numbers do not change.

On top of the StdCase actuals of Z (105 fixed, 40 variable): 1,000 of semi-variable energy, function v 2 with range 20-80 (or
20-200), 100 hours measured in the month -> variable 200, fixed 800. Totals: fixed 905, variable 240.
"""

from odoo.tests.common import tagged

from .common import P_FROM, TODAY, StdCase


@tagged("post_install", "-at_install")
class TestF4VarianceAssumptions(StdCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL.create({
            "name": "F4 energy", "account_id": cls.z.id, "amount": -1000.0, "company_id": cls.company.id, "date": TODAY,
            "cmc_cost_element_id": cls.energy.id, "cmc_behavior": "semi_variable", "cmc_directness": "indirect",
        })
        cls.env["cmc.measure.quantity"].create({
            "driver_id": cls.hours.id, "center_id": cls.z.id, "company_id": cls.company.id, "date": P_FROM, "quantity": 100.0,
        })

    def _function(self, range_max, approve=True):
        function = self.env["cmc.cost.function"].create({
            "name": "F4 energy Z", "company_id": self.company.id, "center_id": self.z.id, "element_id": self.energy.id,
            "driver_id": self.hours.id, "behavior": "semi_variable", "fixed_amount": 700.0, "variable_rate": 2.0,
            "range_min": 20.0, "range_max": range_max,
        })
        if approve:
            function.with_user(self.manager).action_approve()
        return function

    def _assumptions(self, run):
        register = self.env["cmc.run.register"].search([("res_model", "=", run._name), ("res_id", "=", run.id)])
        self.assertEqual(len(register), 1)
        return (register.assumptions or "").splitlines()

    def _texts(self, function):
        """What the split declares, from the methods that write it."""
        warning = function._cmc_out_of_range_text(self.energy, self.z, 100.0)
        return [function._cmc_assumption_text(), *([warning] if warning else [])]

    def test_numbers_do_not_change(self):
        """Contract F4: the split of the overhead is the one of today: 105 + 800 fixed, 40 + 200 variable."""
        self._function(80.0)
        run = self._run(self._std_version(), user=self.user)
        line = run.absorption_ids.filtered(lambda row: row.center_id == self.z)
        self.assertRecordValues(line, [{"actual_fixed": -905.0, "actual_variable": -240.0, "actual_amount": -1145.0}])

    def test_register_declares_function_and_out_of_range(self):
        """AC-09: the function and its warning (100 hours outside 20-80) stay with the run of the Analyst."""
        function = self._function(80.0)
        texts = self._texts(function)
        self.assertEqual(len(texts), 2, "precondition: 100 is outside 20-80")
        assumptions = self._assumptions(self._run(self._std_version(), user=self.user))
        for text in texts:
            self.assertIn(text, assumptions)

    def test_in_range_declares_the_function_only(self):
        """FS-0102 §8.3 / AC-08: inside the range the function is declared, without a warning."""
        function = self._function(200.0)
        assumptions = self._assumptions(self._run(self._std_version(), user=self.user))
        self.assertIn(function._cmc_assumption_text(), assumptions)
        self.assertFalse([line for line in assumptions if "outside the relevant range" in line])

    def test_recompute_does_not_repeat_the_lines(self):
        """The register is the statement of the last Compute: reset and compute again, each text once."""
        function = self._function(80.0)
        run = self._run(self._std_version(), user=self.manager)
        run.action_reset_to_draft()
        run.action_compute()
        assumptions = self._assumptions(run)
        self.assertEqual([assumptions.count(text) for text in self._texts(function)], [1, 1])

    def test_proposed_function_is_not_declared(self):
        """AD-208: a Proposed function feeds nothing: the cost stays fixed and the run declares no function."""
        function = self._function(80.0, approve=False)
        run = self._run(self._std_version(), user=self.user)
        self.assertFalse([line for line in self._assumptions(run) if function.number in line])
        self.assertIn(self.z.name, run.compute_warning or "")
