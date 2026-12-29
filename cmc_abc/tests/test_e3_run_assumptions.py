"""Lot E3 - FS-0102 AC-09 / §8.3 on a real run: the ABC run declares the cost functions it used (FS-0105, AD-208).

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §3 (split ``assumptions``) and §4 (``_cmc_add_assumptions``).
- The ABC engine forwards ``split["assumptions"]`` of ``_cmc_split_semi_variable`` to the run; after Compute the run
  register ``assumptions`` carries «Cost function <number> (...)» and the out-of-range warning of every month whose
  measure is outside the relevant range.
- A Proposed function feeds nothing: the semi-variable cost stays fixed (M21 warning), no function in the assumptions.

Fixture: center W with one semi-variable line of 1,000 in March 2027 on nature «E3 energy», 100 machine hours, function
K 0 v 2 with range 20-80 (100 h is out of range).
"""

from odoo.tests.common import tagged

from .abc2_common import D_FROM, Abc2Case


@tagged("post_install", "-at_install")
class TestE3RunAssumptions(Abc2Case):
    def _semi_run(self, suffix, approve=True):
        env = self.env_a
        nature = env["cmc.cost.element"].create({"name": "E3 energy %s" % suffix, "code": "E3ABC%s" % suffix, "company_id": self.company_a.id})
        center = self._center(env, "E3 W %s" % suffix, self.company_a)
        resource = env["cmc.abc.resource"].create({
            "name": "E3 energy %s" % suffix, "code": "E3R%s" % suffix, "center_id": center.id,
            "cost_element_ids": [(6, 0, nature.ids)], "driver_basis": "percent",
        })
        self._cost(env, center, 1000, nature, "semi_variable")
        function = env["cmc.cost.function"].create({
            "name": "E3 fn %s" % suffix, "company_id": self.company_a.id, "center_id": center.id, "element_id": nature.id,
            "driver_id": self.mhours.id, "behavior": "semi_variable", "fixed_amount": 0.0, "variable_rate": 2.0,
            "range_min": 20.0, "range_max": 80.0, "valid_from": D_FROM,
        })
        if approve:
            function.action_approve()
        env["cmc.measure.quantity"].create({
            "driver_id": self.mhours.id, "date": D_FROM, "company_id": self.company_a.id, "center_id": center.id, "quantity": 100.0,
        })
        run = self._main_run(
            name="E3 semi %s" % suffix, trace_direct=False, output_measure_id=False,
            resource_lines=[{"resource_id": resource.id, "activity_id": self.setup.id, "percent": 100}],
            edges=[{"activity_id": self.setup.id, "cost_object_id": self.obj_p1.id, "driver_id": self.setups.id, "driver_qty": 1}],
            capacity=[],
        )
        register = self.env["cmc.run.register"].search([("res_model", "=", run._name), ("res_id", "=", run.id)])
        return run, register, function, nature, center

    def test_ac09_register_declares_function_and_out_of_range(self):
        """FS-0102 AC-09 / §8.3: number and range of the function, and «100 ... outside the relevant range 20-80», in the run."""
        _run, register, function, nature, center = self._semi_run("A")
        unit = self.mhours.uom_id.name or self.mhours.name
        self.assertIn(
            "Cost function %s (%s — %s): K 0.00, v 2.0000, range 20-80" % (function.number, nature.name, center.code or center.name),
            register.assumptions,
        )
        self.assertIn(
            "%s — %s: 100 %s are outside the relevant range 20-80 of the cost function %s: the result is not reliable."
            % (nature.name, center.code or center.name, unit, function.number),
            register.assumptions,
        )

    def test_proposed_function_not_used_by_the_run(self):
        """AD-208: only approved functions feed a run; the Proposed one leaves the cost fixed and is not declared."""
        run, register, function, _nature, center = self._semi_run("P", approve=False)
        self.assertNotIn(function.number, register.assumptions or "")
        self.assertIn(center.name, run.compute_warning or "", "M21: a semi-variable cost treated as fixed is told")
