"""C9 fix pre-corso - cmc_target_lcc (DISPATCH_fix.md §1 K7, §3 C9; ADR_fix.md AD-120, F30, F31, M122-M127).

Contract names used here (the ones marked [C9] are fixed by this lane, see the report):
- F30 / K7: ``cmc.feature.variable`` and ``cmc.lcc.cost.line`` inherit ``cmc.rate.holder.mixin``: ``holder_ref``
  (Reference, non stored, compute/inverse on ``holder_model``/``holder_id``) works alone in create/write; selection =
  registry (cost centers, cost objects, + ABC when installed); a ``holder_model`` outside the registry ->
  ValidationError. On LCC lines the holder stays optional.
- F31 [C9]: ``cmc.feature.result.is_estimated`` (Boolean): an alternative without variables, or costed 0, gets a
  result row with ``is_estimated = False`` and ``rank = 0``; ranks 1..n and ``best_alternative_id`` only among the
  estimated ones.
- M122: a variable whose guideline has another driver -> ValidationError.
- M123: a cumulative net never negative -> breakeven = start year (``has_breakeven`` True).
- M124: ``cmc.lcc.cost.line.commit_year`` defaults to ``year``; ``commit_year > year`` -> ValidationError.
- M125 / M126 [C9]: ``cmc.target.cost.deploy_warning`` (Text, readonly output): set when the components do not add
  up to the product cost beyond the tolerance (M125) or when components exist but no function (deployment skipped,
  M126); empty otherwise. The sheet still computes.
- M127: kaizen - no rate in any tracked month -> UserError; base month not before the tracked months -> error;
  ``reduction_pct`` outside 0..100 -> ValidationError (both bases).
"""

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .common import APR, D_JAN, FEB, JAN, MAR, TlcCase


@tagged("post_install", "-at_install")
class TestFixCourseC9TargetLcc(TlcCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Guideline = cls.env["cmc.design.guideline"]
        cls.g_robot = Guideline.create({"name": "WP16 c9 robot insertion", "driver_id": cls.insertions.id, "relative_factor": 3.0})

    def _costing(self, user=None):
        model = self.env["cmc.feature.costing"]
        costing = (model.with_user(user) if user else model).create({"name": "WP16 c9 features", "date": D_JAN})
        alt = self.env["cmc.feature.alternative"].with_env(costing.env).create({"costing_id": costing.id, "name": "A"})
        return costing, alt

    # ---- F30 / AD-120: holder chosen from a menu ---------------------------------------------------

    def test_f30_variable_holder_ref_selection_lists_the_registry(self):
        # F30 / K7: the CMC user picks the holder among cost centers and cost objects, no technical model name
        for model in ("cmc.feature.variable", "cmc.lcc.cost.line"):
            with self.subTest(model=model):
                selection = dict(self.env[model].with_user(self.user).fields_get(["holder_ref"])["holder_ref"]["selection"])
                self.assertIn("account.analytic.account", selection)
                self.assertIn("cmc.cost.object", selection)

    def test_f30_variable_created_with_holder_ref_only(self):
        # F30 / K7 (H3): create with the Reference alone fills the two columns and the variable is costed
        costing, alt = self._costing(user=self.user)
        var = self.env["cmc.feature.variable"].with_user(self.user).create({
            "costing_id": costing.id, "alternative_id": alt.id, "name": "WP16 c9 parts", "driver_id": self.parts.id,
            "quantity": 10.0, "holder_ref": "%s,%s" % (self.assembly._name, self.assembly.id),
        })
        self.assertRecordValues(var, [{"holder_model": "account.analytic.account", "holder_id": self.assembly.id}])
        self.assertEqual(var.holder_ref, self.assembly)
        costing.action_compute()
        self.assertRecordValues(var, [{"rate_value": 2.0, "amount": 20.0}])

    def test_f30_holder_outside_the_registry_refused(self):
        # F30 / K7: a holder model nobody publishes rates for is refused
        costing, alt = self._costing()
        with self.assertRaises(ValidationError):
            self.env["cmc.feature.variable"].create({
                "costing_id": costing.id, "alternative_id": alt.id, "name": "WP16 c9 bad", "driver_id": self.parts.id,
                "holder_model": "res.partner", "holder_id": self.supplier.id,
            })

    def test_f30_lcc_line_with_holder_ref(self):
        # F30 / K7: an LCC driver line on the product cost object chosen by Reference: 2 units x 180 = 360
        model = self._lcc([(0, 10, 100.0, False)], [{
            "name": "WP16 c9 unit cost", "phase": "production", "category": "usual", "year": 0, "commit_year": 0,
            "holder_ref": "%s,%s" % (self.obj_p._name, self.obj_p.id), "driver_id": self.units.id, "quantity": 2.0,
        }], user=self.user, rate_date=JAN, horizon_years=1)
        line = model.cost_line_ids
        self.assertRecordValues(line, [{"holder_model": "cmc.cost.object", "holder_id": self.obj_p.id}])
        model.action_compute()
        self.assertRecordValues(line, [{"rate_value": 180.0}])
        self.assertEqual(model.lc_cost, 360.0)

    def test_f30_lcc_line_without_holder_stays_valid(self):
        # F30 / AD-120: on LCC lines the holder is optional (estimate lines)
        model = self._lcc([(0, 10, 100.0, False)], [self._cost("WP16 c9 estimate", "rd", "usual", 0, 50.0)], horizon_years=1)
        self.assertFalse(model.cost_line_ids.holder_ref)

    # ---- F31: alternative without estimate out of the ranking --------------------------------------

    def test_f31_alternative_without_variables_not_estimated(self):
        # F31: an empty alternative (cost 0) is not the cheapest: "not estimated", out of the ranking
        costing, alts = self._feature({
            "A": [(self.assembly, self.parts, 20, None)],
            "Empty": [],
        }, user=self.user)
        costing.action_compute()
        rows = {row.alternative_id.name: row for row in costing.result_ids}
        self.assertRecordValues(rows["Empty"], [{"is_estimated": False, "rank": 0}])
        self.assertRecordValues(rows["A"], [{"is_estimated": True, "rank": 1, "estimated_cost": 40.0}])
        self.assertEqual(costing.best_alternative_id, alts["A"])

    def test_f31_alternative_costed_zero_not_estimated(self):
        # F31: quantities all zero give no estimate either
        costing, alts = self._feature({
            "A": [(self.assembly, self.parts, 20, None)],
            "Zero": [(self.assembly, self.parts, 0, None)],
        })
        costing.action_compute()
        zero = costing.result_ids.filtered(lambda row: row.alternative_id == alts["Zero"])
        self.assertRecordValues(zero, [{"is_estimated": False, "rank": 0}])
        self.assertEqual(costing.best_alternative_id, alts["A"])

    # ---- M122: guideline driver = variable driver ----------------------------------------------------

    def test_m122_guideline_of_another_driver_refused(self):
        # M122: a relative factor for insertions cannot price parts
        with self.assertRaises(UserError):
            costing, _alts = self._feature({"X": [(self.assembly, self.parts, 10, self.g_robot)]}, user=self.user)
            costing.action_compute()

    # ---- M123 / M124: LCC breakeven and commitment year ----------------------------------------------

    def test_m123_never_negative_breaks_even_in_the_start_year(self):
        # M123: a life always in profit breaks even at once, it is not "never"
        model = self._lcc([(0, 100, 10.0, False)], [self._cost("WP16 c9 make", "production", "usual", 0, 100.0)], horizon_years=1)
        model.action_compute()
        self.assertRecordValues(model, [{"has_breakeven": True, "breakeven_year": 2026}])

    def test_m124_commit_year_defaults_to_the_year(self):
        # M124: a cost not told otherwise is committed when it is incurred, not in year 0
        model = self._lcc([(2, 10, 1.0, False)], [self._cost("WP16 c9 late", "use", "usual", 2, 100.0)], user=self.user)
        self.assertEqual(model.cost_line_ids.commit_year, 2)

    def test_m124_commit_after_the_year_refused(self):
        # M124: a cost cannot be committed after it is incurred
        with self.assertRaises(ValidationError):
            self._lcc([(1, 10, 1.0, False)], [self._cost("WP16 c9 bad commit", "use", "usual", 1, 100.0, commit_year=2)])

    # ---- M125 / M126: target cost warnings -----------------------------------------------------------

    def test_m125_components_not_reconciled_warn(self):
        # M125: components 50 + 80 = 130 vs product unit cost 180: the deployment works on another basis -> warning
        target = self._target(user=self.user)
        _f1, _f2, c1, _c2 = self._deploy(target)
        c1.current_cost = 50.0
        target.action_compute()
        self.assertEqual(target.state, "done")
        self.assertTrue(target.deploy_warning)

    def test_m125_reconciled_components_no_warning(self):
        # M125: components 100 + 80 = 180 = product unit cost -> no warning
        target = self._target()
        self._deploy(target)
        target.action_compute()
        self.assertFalse(target.deploy_warning)

    def test_m126_components_without_functions_warn(self):
        # M126: components but no function -> no deployment, said out loud
        target = self._target(user=self.user)
        self.env["cmc.target.cost.component"].with_user(self.user).create([
            {"target_id": target.id, "name": "C1 motor", "current_cost": 100.0},
            {"target_id": target.id, "name": "C2 housing", "current_cost": 80.0},
        ])
        target.action_compute()
        self.assertEqual(target.state, "done")
        self.assertFalse(target.result_ids)
        self.assertTrue(target.deploy_warning)

    # ---- M127: kaizen guards -------------------------------------------------------------------------

    def _kaizen(self, user=None, **kw):
        vals = {"name": "WP16 c9 kaizen", "basis": "unit", "product_id": self.k.id, "unit_driver_id": self.units.id,
                "base_date": JAN, "date_from": FEB, "date_to": APR, "reduction_pct": 6.0, **kw}
        model = self.env["cmc.kaizen.target"]
        return (model.with_user(user) if user else model).create(vals)

    def test_m127_no_rate_in_tracked_months_refused(self):
        # M127: nothing published in the tracked months is no "computed at 0 / not met"
        kaizen = self._kaizen(user=self.user, date_from=APR, date_to=APR)
        with self.assertRaises(UserError):
            kaizen.action_compute()
        self.assertEqual(kaizen.state, "draft")

    def test_m127_base_month_must_precede_the_tracked_months(self):
        # M127: the baseline month comes before the tracked months
        for base, start in ((FEB, FEB), (MAR, FEB)):
            with self.subTest(base=base, start=start), self.assertRaises(UserError):
                self._kaizen(user=self.user, base_date=base, date_from=start).action_compute()

    def test_m127_reduction_between_0_and_100(self):
        # M127: a reduction below 0% or above 100% is refused, unit and flexible alike
        for pct in (-5.0, 120.0):
            with self.subTest(basis="unit", pct=pct), self.assertRaises(ValidationError):
                self._kaizen(reduction_pct=pct)
            with self.subTest(basis="flexible", pct=pct), self.assertRaises(ValidationError):
                self.env["cmc.kaizen.target"].create({
                    "name": "WP16 c9 flexible", "basis": "flexible", "reduction_pct": pct,
                    "fixed_budget": 100.0, "variable_budget": 100.0, "actual_cost": 150.0,
                })
