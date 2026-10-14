"""C9 fix pre-corso - the real evaluators of the producers (files ``cmc_budget/models/cmc_scenario_evaluator.py`` and
``cmc_direct_costing/models/cmc_scenario_evaluator.py``, owned by C9). Skipped when the producer is not installed.

Contract (DISPATCH_fix.md K9, H7; ADR_fix.md AD-122, AD-127, M42):
- ``prepare(version, param=None) -> {"inputs", "evaluate", "labels": {path: str}}``: ``budget_lines`` returns a
  readable label per input (center / element / month / kind), so the user never types database ids.
- ``cvr`` declares ``param_model = "cmc.cvr.analysis"``: the CVR analysis is CHOSEN (``evaluator_param_ref`` on the
  run, passed as ``param``), never "the latest of the span"; the operating result is spread on the months of the CVR
  period (AD-127, K5 ``"months"``). The parameter is mandatory for that evaluator.

Hand cases. Budget: revenue 5,000 / cost 1,000 in 2034-01 on center "WP11 real center".
CVR: chosen analysis Jan-Mar 2042, (10 - 6) x 900 - 2,700 = 900 -> 300 per month; a later analysis of the same span
(Jun 2042, result 5,000) must be ignored.
"""

from datetime import date

# why UserError only: ValidationError subclasses it, and the Odoo assertRaises refuses a tuple of exceptions
from odoo.exceptions import UserError
from odoo.tests.common import new_test_user, tagged

from .test_real_evaluators import RealEvaluatorCase


@tagged("post_install", "-at_install")
class TestFixCourseC9BudgetEvaluator(RealEvaluatorCase):
    _producer = "cmc_budget"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Element = cls.env["cmc.cost.element"]
        cls.el_cost = Element.create({"name": "WP11 c9 cost", "code": "WP11C9C", "company_id": cls.env.company.id})
        cls.el_rev = Element.create({"name": "WP11 c9 revenue", "code": "WP11C9R", "company_id": cls.env.company.id})
        cls.version = cls._version(2034)
        cls.env["cmc.budget.line"].create([
            {"version_id": cls.version.id, "kind": "cost", "center_id": cls.center.id, "element_id": cls.el_cost.id,
             "date": date(2034, 1, 1), "figure": 1000.0},
            {"version_id": cls.version.id, "kind": "revenue", "center_id": cls.center.id, "element_id": cls.el_rev.id,
             "date": date(2034, 1, 1), "figure": 5000.0},
        ])
        cls.cost_path = "%s/%s/2034-01/cost" % (cls.center.id, cls.el_cost.id)
        cls.user = new_test_user(cls.env, login="cmc_wp11_c9_budget_user", groups="base.group_user,cmc_base.group_cmc_user")

    def test_f32_budget_evaluator_returns_labels(self):
        # F32 / AD-122 (2): every input of budget_lines has a readable label naming center, element and month
        prepared = self.version._cmc_scenario_evaluator("budget_lines")["prepare"](self.version)
        labels = prepared.get("labels") or {}
        self.assertEqual(set(labels), set(prepared["inputs"]))
        label = labels[self.cost_path]
        for part in (self.center.name, self.el_cost.name, "2034-01"):
            self.assertIn(part, label)
        self.assertNotIn(str(self.center.id) + "/", label)

    def test_f32_wizard_on_budget_lines_names_variables_by_label(self):
        # F32 / AD-122 (3): end to end as a CMC user - pick the cost line in the wizard, the variable is named by its label
        sim = self.env["cmc.scenario.simulation"].with_user(self.user).create({
            "name": "WP11 c9 budget", "version_id": self.version.id, "evaluator_key": "budget_lines",
        })
        action = sim.action_cmc_add_uncertain_inputs()
        wizard = sim.env[action["res_model"]].browse(action["res_id"])
        line = wizard.line_ids.filtered(lambda wl: wl.input_path == self.cost_path)
        self.assertEqual(line.base_value, 1000.0)
        line.selected = True
        wizard.action_confirm()
        self.assertRecordValues(sim.variable_ids, [{"input_path": self.cost_path, "name": line.label, "mean": 1000.0}])
        self.assertIn(self.el_cost.name, sim.variable_ids.name)


@tagged("post_install", "-at_install")
class TestFixCourseC9CvrEvaluator(RealEvaluatorCase):
    _producer = "cmc_direct_costing"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.version = cls._version(2042)
        CVR = cls.env["cmc.cvr.analysis"]
        cls.chosen = CVR.create({
            "name": "WP11 c9 chosen CVR", "mode": "simulazione", "center_id": cls.center.id,
            "date_from": date(2042, 1, 1), "date_to": date(2042, 3, 31),
            "price_unit": 10.0, "variable_unit": 6.0, "volume": 900.0, "fixed_cost": 2700.0,
        })
        # the latest analysis of the span (the one the old evaluator picked): must be ignored
        cls.latest = CVR.create({
            "name": "WP11 c9 latest CVR", "mode": "simulazione", "center_id": cls.center.id,
            "date_from": date(2042, 6, 1), "date_to": date(2042, 6, 30),
            "price_unit": 20.0, "variable_unit": 10.0, "volume": 1000.0, "fixed_cost": 5000.0,
        })

    def _ref(self, cvr):
        return "%s,%s" % (cvr._name, cvr.id)

    def test_m42_cvr_entry_declares_its_parameter_model(self):
        # M42 / H7: the registry entry names the model of the parameter the user must choose
        entry = self.version._cmc_scenario_evaluator("cvr")
        self.assertEqual(entry.get("param_model"), "cmc.cvr.analysis")
        Simulation = self.env["cmc.scenario.simulation"]
        selection = Simulation.fields_get(["evaluator_param_ref"])["evaluator_param_ref"]["selection"]
        self.assertIn("cmc.cvr.analysis", dict(selection))

    def test_m42_prepare_reads_the_chosen_cvr(self):
        # M42: the CVR passed as parameter is evaluated, not the latest of the version span
        prepared = self.version._cmc_scenario_evaluator("cvr")["prepare"](self.version, self.chosen)
        self.assertAlmostEqual(sum(prepared["evaluate"](prepared["inputs"]).values()), 900.0)

    def test_m42_result_spread_on_the_cvr_months(self):
        # M42 / AD-127: a three-month CVR puts a third of its result in each month, not all in the start month
        prepared = self.version._cmc_scenario_evaluator("cvr")["prepare"](self.version, self.chosen)
        out = prepared["evaluate"](prepared["inputs"])
        by_month = {key[2]: amount for key, amount in out.items()}
        self.assertEqual(set(by_month), {date(2042, 1, 1), date(2042, 2, 1), date(2042, 3, 1)})
        for month, amount in by_month.items():
            self.assertAlmostEqual(amount, 300.0, msg=month)
        self.assertEqual({key[0] for key in out}, {self.center.id})

    def test_m42_simulation_with_the_chosen_cvr(self):
        # M42: the simulation run carries the chosen CVR; base output = its result (900), not the latest one (5,000)
        sim = self._simulation(self.version, "cvr", [("volume", "uniform", {"low": 800.0, "high": 1000.0})], evaluator_param_ref=self._ref(self.chosen))
        self.assertAlmostEqual(sim.base_output, 900.0)

    def test_m42_cvr_without_parameter_refused(self):
        # M42: the parameter is mandatory for an evaluator that declares param_model
        with self.assertRaises(UserError):
            self._simulation(self.version, "cvr", [("volume", "uniform", {"low": 800.0, "high": 1000.0})])
