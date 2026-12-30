"""Acceptance FS-0304 - what-if scenarios, sensitivity, break values, goal seek, relevant range with steps.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0304 §3, §7, §8, §10, §11. Contract and cases: ``h2_common.py``.
"""

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .h2_common import DELTA, LEVERS, MAR
from .test_h2_fs0303 import CvrCase

STEPS = [(0, 0, {"qty_from": 12001, "qty_to": 0, "fixed_cost": 75000})]


@tagged("post_install", "-at_install")
class TestFs0304Acceptance(CvrCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = cls._cvr(name="Base", **LEVERS)

    def _rows(self, pct=None):
        return {row["lever"]: row for row in self._as(self.base, "direction").sensitivity_analysis(pct)["rows"]}

    def test_ac01_price_up(self):
        # FS-0304 AC-01 / RF-DEC-010: the Direction simulates, the Analyst saves, the figures are the same
        simulated = self._as(self.base, "direction").simulate_scenario({"price": ("percent", 10)})
        saved = self._scenario(self.base, price=("percent", 10))
        for figures in (simulated, saved):
            self._assert_figures(figures, price_unit=220, operating_result=70000, delta_result=20000, delta_pct=40)
        self.assertEqual(self.base.scenario_ids, saved, "A simulation is not saved")

    def test_ac02_fixed_cost_down(self):
        # FS-0304 AC-02
        self._assert_figures(
            self._scenario(self.base, fixed_cost=("percent", -10)), fixed_cost=45000, operating_result=55000, delta_result=5000, delta_pct=10)

    def test_ac03_price_down_volume_up(self):
        # FS-0304 AC-03: 1,100 x 90 - 50,000; every indicator is computed again
        scenario = self._scenario(self.base, price=("percent", -5), volume=("percent", 10))
        self._assert_figures(
            scenario, price_unit=190, volume=1100, operating_result=49000, delta_result=-1000, delta_pct=-2, bep_qty=555.56, mos_ratio=49.49,
            operating_leverage=2.02)
        self.assertEqual(scenario.leverage_status, "defined")

    def test_ac04_elasticities_and_tornado(self):
        # FS-0304 AC-04 / RF-DEC-011: ordered by impact, the price on top; the table of §7
        analysis = self._as(self.base, "direction").sensitivity_analysis(10)
        self._assert_figures(analysis, base_result=50000, pct=10)
        self.assertEqual([row["lever"] for row in analysis["rows"]], ["price", "volume", "variable_unit", "fixed_cost"])
        for row, (elasticity, up, down, up_pct) in zip(
            analysis["rows"], ((4, 70000, 30000, 40), (2, 60000, 40000, 20), (2, 40000, 60000, -20), (1, 45000, 55000, -10)), strict=True):
            with self.subTest(lever=row["lever"]):
                self._assert_figures(
                    row, elasticity=elasticity, result_up=up, result_down=down, delta_up_pct=up_pct, delta_down_pct=-up_pct)
                self.assertTrue(row["label"])

    def test_ac05_break_values(self):
        # FS-0304 AC-05 / US-03: the value of each lever that zeroes the result
        rows = self._rows()
        for lever, value, pct in (("price", 150, -25), ("variable_unit", 150, 50), ("volume", 500, -50), ("fixed_cost", 100000, 100)):
            with self.subTest(lever=lever):
                self._assert_figures(rows[lever], break_value=value, break_pct=pct)

    def test_ac06_goal_seek_on_the_price(self):
        # FS-0304 AC-06 / RF-DEC-012: fixed costs at 60,000, the result to keep
        found = self._as(self.base, "direction").goal_seek("price", 50000, {"fixed_cost": ("percent", 20)})
        self._assert_figures(found, value=210, change_pct=5)

    def test_ac07_goal_seek_on_volume_and_variable_cost(self):
        # FS-0304 AC-07
        base = self._as(self.base, "direction")
        changes = {"fixed_cost": ("value", 60000)}
        self._assert_figures(base.goal_seek("volume", 50000, changes), value=1100, units=1100, change_pct=10)
        self._assert_figures(base.goal_seek("variable_unit", 50000, changes), value=90, change_pct=-10)

    def _assert_step_applied(self, analysis):
        scenario = self._scenario(analysis, volume=("value", 13000))
        self.assertTrue(scenario.out_of_range)
        self._assert_figures(scenario, operating_result=55000, fixed_cost=75000, step_applied=15000)
        for text in ("13,000", "4,000", "12,000", "75,000", "step"):
            self.assertIn(text, scenario.warning or "")

    def test_ac08_step_of_the_cost_function(self):
        # FS-0304 AC-08 / RF-DEC-013: over 12,000 units the fixed costs are 75,000: 55,000 and not 70,000
        self._assert_step_applied(self._delta(cost_function_id=self._step_function().id))

    def test_ac08_step_typed_on_the_analysis(self):
        # FS-0304 AC-08: the same step without a cost function
        self._assert_step_applied(self._delta(step_ids=STEPS))

    def test_ac09_no_step_declared(self):
        # FS-0304 AC-09: the linear result, marked as not reliable
        scenario = self._scenario(self._delta(), volume=("value", 13000))
        self.assertTrue(scenario.out_of_range)
        self._assert_figures(scenario, operating_result=70000, step_applied=0)
        for text in ("no step declared", "not reliable"):
            self.assertIn(text, scenario.warning or "")

    def test_ac10_below_the_range(self):
        # FS-0304 AC-10: 3,500 x 10 - 60,000, with the step declared over the maximum or without
        for vals in ({}, {"step_ids": STEPS}):
            with self.subTest(vals=vals):
                scenario = self._scenario(self._delta(**vals), volume=("value", 3500))
                self.assertTrue(scenario.out_of_range)
                self._assert_figures(scenario, operating_result=-25000, step_applied=0)

    def test_ac11_comparison(self):
        # FS-0304 AC-11 / US-06: the base is the first column and is the analysis itself
        scenarios = (
            self._scenario(self.base, "Price +10%", price=("percent", 10)),
            self._scenario(self.base, "Price -5%, volume +10%", price=("percent", -5), volume=("percent", 10)),
            self._scenario(self.base, "Fixed +20%, price from the goal", fixed_cost=("percent", 20), price=("value", 210)),
        )
        table = self._as(self.base, "direction").scenario_comparison()
        keys = ["base", *("scenario-%s" % scenario.id for scenario in scenarios)]
        self.assertEqual([column["key"] for column in table["columns"]], keys)
        self.assertEqual([column["label"] for column in table["columns"]][1:], [scenario.name for scenario in scenarios])
        rows = {row["key"]: row["values"] for row in table["rows"]}
        self.assertEqual(list(rows), [
            "price_unit", "variable_unit", "fixed_cost", "volume", "operating_result", "bep_qty", "mos_ratio", "operating_leverage"])
        for row, expected in (
            ("operating_result", (50000, 70000, 49000, 50000)), ("price_unit", (200, 220, 190, 210)), ("fixed_cost", (50000, 50000, 50000, 60000)),
            ("volume", (1000, 1000, 1100, 1000)), ("bep_qty", (500, 416.67, 555.56, 545.45)),
        ):
            for key, figure in zip(keys, expected, strict=True):
                with self.subTest(row=row, column=key):
                    self.assertAlmostEqual(rows[row][key], figure, places=2)

    def test_ac12_change_of_the_base_source(self):
        # FS-0304 AC-12: another source of the base; the scenario keeps its figures and says they are old
        cvr = self._sourced(self._delta_run())
        scenario = self._scenario(cvr, price=("percent", 10))
        self._assert_figures(scenario, operating_result=36000)
        self.assertFalse(scenario.base_changed)
        self.assertFalse(scenario.base_warning)
        cvr.margin_run_id = self._delta_run(MAR, variable=8.0)
        self.assertTrue(scenario.base_changed)
        self.assertIn("Base changed: recompute the scenarios", scenario.base_warning)
        self._assert_figures(scenario, variable_unit=10, operating_result=36000, delta_result=16000)
        cvr.action_recompute_scenarios()
        self.assertFalse(scenario.base_changed)
        self._assert_figures(scenario, variable_unit=8, operating_result=52000, delta_result=16000)


@tagged("post_install", "-at_install")
class TestFs0304Rules(CvrCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = cls._cvr(name="Base", **LEVERS)

    def test_modes_of_a_change(self):
        # FS-0304 §5.1: a percent, a change in value or the new value give the same scenario
        for change in (("percent", 10), ("amount", 20), ("value", 220)):
            with self.subTest(change=change):
                self._assert_figures(self._scenario(self.base, price=change), price_unit=220, operating_result=70000)

    def test_at_least_one_lever(self):
        # FS-0304 §5.1
        with self.assertRaises(ValidationError):
            self._scenario(self.base)

    def test_scenario_follows_its_own_levers(self):
        scenario = self._scenario(self.base, price=("percent", 10))
        scenario.price_input = -10
        self._assert_figures(scenario, price_unit=180, operating_result=30000, delta_pct=-40)

    def test_scenarios_never_change_the_base(self):
        # FS-0304 §8.3 / §11
        cvr = self._sourced(self._delta_run())
        before = cvr.read([*DELTA, "operating_result", "source_json", "write_date"])
        self._scenario(cvr, price=("percent", 10), volume=("value", 100))
        cvr.simulate_scenario({"fixed_cost": ("percent", 50)})
        cvr.goal_seek("price", 0)
        self.env.flush_all()
        self.assertEqual(cvr.read([*DELTA, "operating_result", "source_json", "write_date"]), before)
        self.assertFalse(cvr.change_ids)

    def test_price_down_to_the_variable_cost(self):
        # FS-0304 §7.2: a negative result and no break-even, not an error
        scenario = self._scenario(self.base, price=("percent", -50))
        self.assertFalse(scenario.has_breakeven)
        self._assert_figures(scenario, operating_result=-50000, bep_qty=0, delta_result=-100000)
        rows = {row["key"]: row["values"] for row in self.base.scenario_comparison()["rows"]}
        self.assertIsNone(rows["bep_qty"]["scenario-%s" % scenario.id], "A break-even that does not exist is not a zero")

    def test_base_result_zero(self):
        # FS-0304 §11: no elasticity, no percent, and no division by zero; the break value is the value of today
        cvr = self._cvr(**{**LEVERS, "volume": 500.0})
        analysis = cvr.sensitivity_analysis(10)
        self.assertIn("Base result is zero: elasticity not defined", analysis["message"])
        for row in analysis["rows"]:
            with self.subTest(lever=row["lever"]):
                self.assertIsNone(row["elasticity"])
                self.assertIsNone(row["delta_up_pct"])
                self.assertAlmostEqual(row["break_pct"], 0, places=2)
        self._assert_figures(self._scenario(cvr, price=("percent", 10)), delta_result=10000, delta_pct=0)

    def test_break_value_that_does_not_exist(self):
        # US-03: no volume covers a null margin; without volume no price does
        rows = {row["lever"]: row for row in self._cvr(**{**LEVERS, "price_unit": 100.0}).sensitivity_analysis()["rows"]}
        self.assertIsNone(rows["volume"]["break_value"])
        rows = {row["lever"]: row for row in self._cvr(**{**LEVERS, "volume": 0.0}).sensitivity_analysis()["rows"]}
        self.assertIsNone(rows["price"]["break_value"])

    def test_default_width_of_the_tornado(self):
        # FS-0304 §6: 10 % unless the analysis says otherwise
        self._assert_figures(self.base.sensitivity_analysis(), pct=10)
        self.base.sens_pct = 20
        self._assert_figures(self.base.sensitivity_analysis()["rows"][0], result_up=90000)

    def test_goal_seek_without_solution(self):
        # FS-0304 §7.2: null margin, a variable cost or a fixed cost below zero, no volume, an unknown lever
        for lever, target, changes in (
            ("volume", 50000, {"price": ("value", 100)}), ("variable_unit", 200000, None), ("fixed_cost", 200000, None),
            ("price", 50000, {"volume": ("value", 0)}),
        ):
            with self.subTest(lever=lever):
                self._assert_refused(
                    UserError, lambda lever=lever, target=target, changes=changes: self.base.goal_seek(lever, target, changes),
                    "No value of the lever reaches the requested result")
        with self.assertRaises(UserError):
            self.base.goal_seek("discount", 50000)

    def test_goal_seek_fixed_cost_and_whole_units(self):
        # RF-DEC-012: the fourth lever; half a unit is not sold (FS-0303 §11)
        self._assert_figures(self.base.goal_seek("fixed_cost", 60000), value=40000, change_pct=-20)
        self._assert_figures(self.base.goal_seek("volume", 50050), value=1000.5, units=1001)

    def test_goal_seek_counts_the_step(self):
        # US-05: 13,000 units would give 55,000, not 70,000; with the second shift it takes 14,500
        cvr = self._delta(step_ids=STEPS)
        found = cvr.goal_seek("volume", 70000)
        self._assert_figures(found, value=14500, units=14500)
        self.assertIn("75,000", found["warning"] or "")
        self._assert_figures(cvr.simulate_scenario({"volume": ("value", found["value"])}), operating_result=70000)

    def test_step_adds_to_a_change_of_the_fixed_cost(self):
        # §5.1: the step is a variation of the fixed cost: 66,000 + 15,000
        scenario = self._scenario(self._delta(step_ids=STEPS), volume=("value", 13000), fixed_cost=("percent", 10))
        self._assert_figures(scenario, fixed_cost=81000, step_applied=15000, operating_result=49000)

    def test_inside_the_range_nothing_is_said(self):
        scenario = self._scenario(self._delta(step_ids=STEPS), volume=("value", 12000))
        self.assertFalse(scenario.out_of_range)
        self.assertFalse(scenario.warning)
        self._assert_figures(scenario, operating_result=60000, step_applied=0)

    def test_every_part_of_the_base_counts(self):
        # AC-12: a lever, the range or a step; the figures stay until the new calculation
        for vals in ({"fixed_cost": 50000}, {"range_max": 20000}, {"step_ids": STEPS}):
            cvr = self._delta()
            scenario = self._scenario(cvr, volume=("value", 13000))
            cvr.write(vals)
            with self.subTest(vals=vals):
                self.assertTrue(scenario.base_changed)
                self._assert_figures(scenario, operating_result=70000)
                scenario.action_compute()
                self.assertFalse(scenario.base_changed)

    def test_rename_of_the_base_is_no_change(self):
        scenario = self._scenario(self.base, price=("percent", 10))
        self.base.name = "Renamed"
        self.assertFalse(scenario.base_changed)

    def test_single_product_only(self):
        # contract: the four levers have no meaning on a mix, whose what-if is the alternative mix (FS-0305)
        mix = self._mix()
        with self.assertRaises(ValidationError):
            self._scenario(mix, price=("percent", 10))

    def test_comparison_costs_the_same_for_many_scenarios(self):
        # access cost: 40 scenarios cost the queries of 3
        few, many = self._cvr(name="Few", **LEVERS), self._cvr(name="Many", **LEVERS)
        for cvr, count in ((few, 3), (many, 40)):
            for index in range(count):
                self._scenario(cvr, "S%s" % index, price=("percent", index + 1))
        table = self._assert_same_queries(few.scenario_comparison, many.scenario_comparison)
        self.assertEqual(len(table["columns"]), 41)

    def test_lists_cost_the_same_for_many_records(self):
        # access cost: the warnings are computed for every visible row
        run = self._delta_run()
        analyses = [self._sourced(run) for _index in range(33)]
        scenarios = [self._scenario(cvr, price=("percent", 10)) for cvr in analyses]
        for model, records, fnames in (
            ("cmc.cvr.scenario", scenarios, ["name", "operating_result", "base_changed", "base_warning"]),
            ("cmc.cvr.analysis", analyses, ["name", "bep_units", "source_warning"]),
        ):
            Model = self.env[model].with_user(self.users["direction"])
            ids = [record.id for record in records]
            with self.subTest(model=model):
                rows = self._assert_same_queries(
                    lambda Model=Model, ids=ids, fnames=fnames: Model.browse(ids[:3]).read(fnames),
                    lambda Model=Model, ids=ids, fnames=fnames: Model.browse(ids[3:]).read(fnames))
                self.assertEqual(len(rows), 30)


@tagged("post_install", "-at_install")
class TestFs0304Security(CvrCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = cls._delta(step_ids=STEPS)
        cls.scenario = cls._scenario(cls.base, price=("percent", 10))

    def test_analyst_owns_the_scenarios(self):
        # FS-0304 §3
        self.scenario.write({"name": "Mine"})
        self.scenario.unlink()
        self.assertFalse(self.base.scenario_ids)

    def test_direction_simulates_and_does_not_save(self):
        # FS-0304 §3: the Direction saves only with the role of the Analyst
        base, scenario = self._as(self.base, "direction"), self._as(self.scenario, "direction")
        self._assert_figures(scenario, operating_result=36000)
        self._assert_figures(base.simulate_scenario({"volume": ("value", 13000)}), operating_result=55000)
        for call in (
            lambda: self._scenario(self.base, user="direction", price=("percent", 5)), lambda: scenario.write({"price_input": 1}), scenario.unlink,
            scenario.action_compute, base.action_recompute_scenarios, lambda: base.step_ids.write({"fixed_cost": 1}),
        ):
            with self.assertRaises(AccessError):
                call()

    def test_responsible_reads_the_scenarios_of_his_centers(self):
        # FS-0303 §3 applied to the rows of the analysis
        mine = self._scenario(self._delta(center_id=self.centers["F2"].id), price=("percent", 10))
        Scenario = self.env["cmc.cvr.scenario"].with_user(self.users["responsible"])
        self.assertEqual(Scenario.search([("id", "in", (mine | self.scenario).ids)]), mine)

    def test_plain_user_has_no_access(self):
        for record in (self.scenario, self.base.step_ids):
            with self.subTest(model=record._name), self.assertRaises(AccessError):
                self._as(record, "outsider").read(["company_id"])
        with self.assertRaises(AccessError):
            self._as(self.base, "outsider").simulate_scenario({"price": ("percent", 10)})

    def test_second_company_is_separate(self):
        beta = self.env["res.company"].create({"name": "H2 Beta", "currency_id": self.alfa.currency_id.id})
        user = self._alfa_user("h2_beta", "base.group_user,cmc_base.group_cmc_manager", company=beta)
        for record in (self.scenario, self.base.step_ids):
            Model = self.env[record._name].with_user(user).with_context(allowed_company_ids=beta.ids)
            with self.subTest(model=record._name):
                self.assertFalse(Model.search([("id", "in", record.ids)]))
                with self.assertRaises(AccessError):
                    Model.browse(record.ids).read(["company_id"])
