"""C9 fix pre-corso - cmc_scenario (DISPATCH_fix.md §1 K1/K2/K9, §3 C9; ADR_fix.md AD-122, AD-123).

Contract names used here (K9 + C9 brief; the ones marked [C9] are fixed by this lane, see the report):
- ``cmc.scenario.run.mixin.evaluator_key`` = ``fields.Selection(selection="_selection_evaluator_key", required=True)``;
  comparison / consolidation override ``_selection_evaluator_key`` with ``versioned_only=True``. Dynamic selection:
  a run created with a key string keeps working (no migration).
- ``cmc.scenario.run.mixin.evaluator_param_ref`` = Reference on ``_selection_evaluator_param``; passed to
  ``prepare(version, param)``; mandatory when the registry entry declares ``param_model``.
- ``prepare(version, param=None) -> {"inputs", "evaluate", "labels"?}``.
- ``cmc.scenario.simulation.action_cmc_add_uncertain_inputs()`` -> window action on the transient
  ``cmc.scenario.input.wizard`` (``res_id`` = the wizard, prefilled) with ``line_ids`` ->
  ``cmc.scenario.input.wizard.line`` (``input_path``, ``label``, ``base_value``, ``selected``);
  [C9] the confirm button is ``action_confirm()``: one ``cmc.scenario.variable`` per selected line,
  ``name = label``, ``input_path`` = the path, central value (normal ``mean``) = ``base_value``.
- M106: comparison and simulation record the use of the APPROVED versions they read (``_cmc_record_usage``).
- M107: every child of a consolidation descends from the parent (``parent_id`` chain); a child and its own
  descendant together are refused.
- M108: ``baseline_id`` is derived from ``scenario_id.parent_id`` and readonly; scenario = baseline -> error.
- M111: the tornado swings around the central value of each distribution (normal mean, uniform (low+high)/2,
  symmetric triangular centre), not around the version input.
- M112: the simulation profit is rounded per cell in company currency, like the comparison.
"""

# why UserError only: ValidationError subclasses it, and the Odoo assertRaises refuses a tuple of exceptions
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import EVALUATOR_KEY, FIXED, PRICE, VARCOST, VOLUME, ScenarioCase

FLAT_KEY = "wp11_c9_flat"
FLAT_NAME = "WP11 C9 flat evaluator"
TOLERANCE = 5


class C9ScenarioCase(ScenarioCase):
    """ScenarioCase + a non-versioned test evaluator and readable labels on the test evaluator (AD-122 point 2)."""

    def setUp(self):
        super().setUp()
        Version = type(self.env["cmc.plan.version"])
        patched = Version._cmc_scenario_evaluators
        entry = {"key": FLAT_KEY, "name": FLAT_NAME, "versioned": False, "prepare": self._prepare}

        def evaluators(model):
            return patched(model) + [entry]

        self.patch(Version, "_cmc_scenario_evaluators", evaluators)

    def _prepare(self, version, param=None):
        prepared = super()._prepare(version)
        names = {center.id: center.name for center in self.env["account.analytic.account"].search([("name", "=like", "WP11%")])}
        prepared["labels"] = {
            path: "%s / %s / %s" % (names.get(int(path.split("/")[0]), "?"), path.split("/")[1], path.split("/")[2])
            for path in prepared["inputs"]
        }
        return prepared

    @staticmethod
    def _selection_keys(model, field="evaluator_key"):
        return [key for key, _label in model.fields_get([field])[field]["selection"]]


@tagged("post_install", "-at_install")
class TestFixCourseC9Scenario(C9ScenarioCase):
    # ---- F32 / AD-122: evaluator from the registry ------------------------------------------

    def test_f32_evaluator_key_is_a_selection(self):
        # F32 / AD-122 (1): the evaluator is chosen from a menu, not typed
        for model in ("cmc.scenario.comparison", "cmc.scenario.simulation", "cmc.scenario.consolidation"):
            with self.subTest(model=model):
                self.assertEqual(self.env[model]._fields["evaluator_key"].type, "selection")

    def test_f32_simulation_offers_every_evaluator(self):
        # F32 / AD-122 (1): a simulation perturbs one version: versioned and non-versioned evaluators are offered
        keys = self._selection_keys(self.env["cmc.scenario.simulation"].with_user(self.user))
        self.assertIn(EVALUATOR_KEY, keys)
        self.assertIn(FLAT_KEY, keys)

    def test_f32_comparison_and_consolidation_offer_versioned_only(self):
        # F32 / AD-122 (1) / M109: comparing or summing versions on a non-versioned evaluator is meaningless
        for model in ("cmc.scenario.comparison", "cmc.scenario.consolidation"):
            with self.subTest(model=model):
                keys = self._selection_keys(self.env[model].with_user(self.user))
                self.assertIn(EVALUATOR_KEY, keys)
                self.assertNotIn(FLAT_KEY, keys)

    def test_f32_run_created_with_the_key_string_stays_valid(self):
        # F32 / AD-122: the varchar column stays, a run created with the key string computes and reads back
        comparison = self._comparison(self._scenario(), user=self.user)
        comparison.action_compute()
        self.assertEqual(comparison.read(["evaluator_key"])[0]["evaluator_key"], EVALUATOR_KEY)
        self.assertEqual(comparison.state, "done")

    # ---- F32 / AD-122 (3): wizard "Add uncertain inputs" --------------------------------------

    def _open_wizard(self, simulation):
        action = simulation.action_cmc_add_uncertain_inputs()
        self.assertEqual(action["res_model"], "cmc.scenario.input.wizard")
        self.assertTrue(action.get("res_id"), "the action opens the prefilled wizard")
        return simulation.env[action["res_model"]].browse(action["res_id"])

    def test_f32_wizard_lists_the_evaluator_inputs_with_labels(self):
        # F32 / AD-122 (3): one line per evaluator input, readable label, base value of the version, nothing pre-selected
        sim = self._simulation([], user=self.user)
        wizard = self._open_wizard(sim)
        price_a = self._path(self.center_a, PRICE)
        self.assertEqual(len(wizard.line_ids), 8)
        line = wizard.line_ids.filtered(lambda wl: wl.input_path == price_a)
        self.assertRecordValues(line, [{"label": "WP11 center A / 2026-01 / %s" % PRICE, "base_value": 10.0, "selected": False}])

    def test_f32_wizard_creates_variables_named_by_label(self):
        # F32 / AD-122 (3): the CMC user ticks two inputs; variables named by label, hidden path, centre = base value
        sim = self._simulation([], user=self.user)
        wizard = self._open_wizard(sim)
        price_a, fixed_b = self._path(self.center_a, PRICE), self._path(self.center_b, FIXED)
        wizard.line_ids.filtered(lambda wl: wl.input_path in (price_a, fixed_b)).selected = True
        wizard.action_confirm()
        self.assertRecordValues(sim.variable_ids.sorted(lambda v: v.input_path != price_a), [
            {"name": "WP11 center A / 2026-01 / %s" % PRICE, "input_path": price_a, "distribution": "normal", "mean": 10.0},
            {"name": "WP11 center B / 2026-01 / %s" % FIXED, "input_path": fixed_b, "distribution": "normal", "mean": 500.0},
        ])
        self.assertEqual(sim.variable_ids.create_uid, self.user)

    def test_f32_wizard_cost_flat_in_the_number_of_inputs(self):
        # F32 / AD-114: the wizard lists every input of the version (data-driven size): 120 lines cost the queries of 12
        def wide(n):
            centers = self.env["account.analytic.account"].create([
                {"name": "WP11 c9 wide %s-%s" % (n, i), "plan_id": self.plan.id, "cmc_center_type": "final"} for i in range(n)
            ])
            return self._version("WP11 c9 wide %s" % n, {c: (10.0, 100.0, 6.0, 50.0) for c in centers})

        small = self._simulation([], version=wide(3))
        big = self._simulation([], version=wide(30))
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        self._open_wizard(small)
        self.env.flush_all()
        budget = self.cr.sql_log_count - start + TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            wizard = self._open_wizard(big)
            self.env.flush_all()
        self.assertEqual(len(wizard.line_ids), 120)

    # ---- M106: comparison and simulation record the use of the versions ------------------------

    def test_m106_comparison_locks_the_approved_baseline(self):
        # M106 / AD-002: a computed comparison reads the approved baseline: the manager cannot reopen it under it
        comparison = self._comparison(self._scenario(), user=self.user)
        comparison.action_compute()
        with self.assertRaises(UserError):
            self.baseline.with_user(self.manager).action_reset_to_draft()
        comparison.with_user(self.user).action_reset_to_draft()
        self.baseline.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(self.baseline.state, "draft")

    def test_m106_simulation_locks_its_approved_version(self):
        # M106 / AD-002: a computed simulation on the approved baseline pins it
        sim = self._simulation([(self._path(self.center_a, PRICE), "uniform", {"low": 9.0, "high": 11.0})], user=self.user)
        sim.action_compute()
        with self.assertRaises(UserError):
            self.baseline.with_user(self.manager).action_reset_to_draft()
        sim.action_reset_to_draft()
        self.baseline.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(self.baseline.state, "draft")

    def test_m106_draft_scenario_still_compared(self):
        # M106: only approved versions are pinned; a draft scenario keeps being compared (FCS-02)
        scenario = self._scenario()
        comparison = self._comparison(scenario)
        comparison.action_compute()
        self.assertEqual(comparison.state, "done")
        self.assertEqual(scenario.state, "draft")

    # ---- M107: children descend from the parent ------------------------------------------------

    def test_m107_child_not_descending_from_parent_refused(self):
        # M107: a consolidation sums versions copied from its parent; an unrelated version is refused
        parent = self._version("WP11 c9 parent", {})
        stranger = self._version("WP11 c9 stranger", {self.center_a: (1.0, 1.0, 0.0, 0.0)})
        stranger.action_approve()
        with self.assertRaises(UserError):
            self._consolidation(parent, stranger, user=self.user).action_compute()

    def test_m107_grandchild_accepted(self):
        # M107: descending means the whole parent_id chain, not only direct copies
        parent = self._version("WP11 c9 parent", {})
        child = self._version("WP11 c9 child", {}, parent_id=parent.id)
        grandchild = self._version("WP11 c9 grandchild", {self.center_a: (10.0, 10.0, 0.0, 0.0)}, parent_id=child.id)
        grandchild.action_approve()
        run = self._consolidation(parent, grandchild, user=self.user)
        run.action_compute()
        self.assertEqual(run.total_amount, 100.0)

    def test_m107_ancestor_and_descendant_together_refused(self):
        # M107: a version and its own scenario summed together would count the same plan twice
        parent = self._version("WP11 c9 parent", {})
        child = self._version("WP11 c9 child", {self.center_a: (10.0, 10.0, 0.0, 0.0)}, parent_id=parent.id)
        grandchild = self._version("WP11 c9 grandchild", {self.center_a: (10.0, 10.0, 0.0, 0.0)}, parent_id=child.id)
        (child | grandchild).action_approve()
        with self.assertRaises(UserError):
            self._consolidation(parent, child | grandchild, user=self.user).action_compute()

    # ---- M108: the baseline is the scenario's parent ---------------------------------------------

    def test_m108_baseline_is_readonly_and_derived(self):
        # M108: the base is derived from the scenario (readonly), it follows when the scenario changes
        self.assertTrue(self.env["cmc.scenario.comparison"]._fields["baseline_id"].readonly)
        other = self._version("WP11 c9 other baseline", {self.center_a: (10.0, 1000.0, 6.0, 2000.0)})
        comparison = self._comparison(self._scenario(), user=self.user)
        self.assertEqual(comparison.baseline_id, self.baseline)
        comparison.scenario_id = other._cmc_scenario_copy()
        self.assertEqual(comparison.baseline_id, other)

    def test_m108_scenario_equal_to_baseline_refused(self):
        # M108: comparing a version with itself is refused, also when forced through the ORM
        scenario = self._scenario()
        with self.assertRaises(UserError):
            comparison = self._comparison(scenario)
            comparison.write({"baseline_id": scenario.id})
            comparison.action_compute()

    # ---- M111: tornado on the central value of the distribution ----------------------------------

    def test_m111_tornado_on_the_normal_mean(self):
        # M111: price A normal(20, 1) while the version says 10: the tornado swings 20 +/-10% (18 / 22), like the Monte Carlo
        path = self._path(self.center_a, PRICE)
        sim = self._simulation([(path, "normal", {"mean": 20.0, "stdev": 1.0})], user=self.user)
        sim.action_compute()
        # profit = 1,000 x price - 8,700
        self.assertRecordValues(sim.tornado_ids, [{"input_path": path, "base_value": 20.0, "output_low": 9300.0, "output_high": 13300.0, "swing": 4000.0}])

    def test_m111_tornado_on_the_uniform_and_triangular_centre(self):
        # M111: uniform(19, 23) centre 21; symmetric triangular volume (1,800, 2,000, 2,200) centre 2,000
        price, volume = self._path(self.center_a, PRICE), self._path(self.center_a, VOLUME)
        sim = self._simulation([
            (price, "uniform", {"low": 19.0, "high": 23.0}),
            (volume, "triangular", {"low": 1800.0, "mode": 2000.0, "high": 2200.0}),
        ])
        sim.action_compute()
        rows = {row.input_path: row for row in sim.tornado_ids}
        self.assertEqual(rows[price].base_value, 21.0)
        self.assertEqual(rows[volume].base_value, 2000.0)
        # other inputs at their own centre: price 21, volume 2,000 -> (21 - 6) x 2,000 - 3,000 + 300
        self.assertAlmostEqual(rows[price].output_low, (18.9 - 6.0) * 2000.0 - 3000.0 + 300.0, places=2)
        self.assertAlmostEqual(rows[volume].output_high, (21.0 - 6.0) * 2200.0 - 3000.0 + 300.0, places=2)

    # ---- M112: simulation rounded per cell like the comparison ------------------------------------

    def test_m112_simulation_base_output_rounded_per_cell(self):
        # M112: 3 revenue cells of 10 x 1.0004 = 10.004 -> 10.00 each: 30.00 (comparison rule), never 30.01 (sum then round)
        centers = [self._center("WP11 c9 cent %s" % i) for i in range(3)]
        version = self._version("WP11 c9 cents", {c: (10.0, 1.0, 0.0, 0.0) for c in centers}, currency_rate=1.0004)
        sim = self._simulation([(self._path(centers[0], VARCOST), "uniform", {"low": 0.0, "high": 1.0})], version=version, trials=12)
        sim.action_compute()
        self.assertEqual(sim.base_output, 30.0)


@tagged("post_install", "-at_install")
class TestFixCourseC9ScenarioContract(C9ScenarioCase):
    def test_k9_registry_helper_feeds_the_selection(self):
        # K9: the selection is the registry helper of cmc_base (versioned_only for comparison/consolidation)
        Version = self.env["cmc.plan.version"]
        self.assertIn((EVALUATOR_KEY, "WP11 test CVR"), Version._cmc_scenario_evaluator_selection())
        self.assertNotIn(FLAT_KEY, dict(Version._cmc_scenario_evaluator_selection(versioned_only=True)))
