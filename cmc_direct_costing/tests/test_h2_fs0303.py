"""Acceptance FS-0303 - cost-volume-profit analysis of one product.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0303 §3, §7, §8, §10, §11. Contract and cases: ``h2_common.py``.
AC-02 on a budget version is in ``cmc_direct_costing_budget/tests``: only the bridge reads the lines of a version.
"""

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, tagged

from .h2_common import FEB, MAR, CvrMixin

NET = {"price_unit": 10.0, "variable_unit": 4.0, "fixed_cost": 90000.0, "target_profit": 30000.0, "target_basis": "after_tax"}


class CvrCase(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cvr_setup()

    def _as(self, record, user):
        return record.with_user(self.users[user])

    def _assumptions(self, analysis):
        return {row["key"]: row["text"] for row in analysis.declared_assumptions}


@tagged("post_install", "-at_install")
class TestFs0303Acceptance(CvrCase):
    def test_ac01_break_even(self):
        # FS-0303 AC-01 / RF-DEC-001: 60,000 / 10 units; §8.3: there the revenue equals the total cost
        cvr = self._delta()
        cvr.action_recompute()
        self._assert_figures(cvr, bep_units=6000, bep_qty=6000, bep_revenue=120000, mc_unit=10, mc_ratio=0.5)

    def test_ac02_parameters_from_the_source(self):
        # FS-0303 AC-02 / US-01: the four parameters come from the run, each one saying where from
        run = self._delta_run()
        cvr = self._sourced(run)
        expected = {"price_unit": 20, "variable_unit": 10, "fixed_cost": 60000, "volume": 8000}
        self._assert_figures(cvr, **expected)
        self.assertEqual(set(cvr.source_json), set(expected))
        for parameter, figure in expected.items():
            with self.subTest(parameter=parameter):
                self.assertAlmostEqual(cvr.source_json[parameter]["value"], figure, places=2)
                self.assertIn(run.name, cvr.source_json[parameter]["source"])
        self.assertEqual((cvr.date_from, cvr.date_to), (FEB["date_from"], FEB["date_to"]))
        self.assertFalse(cvr.change_ids)
        cvr.action_recompute()
        self._assert_figures(cvr, bep_units=6000, fixed_cost=60000, operating_result=20000)

    def test_ac03_target_profit(self):
        # FS-0303 AC-03 / US-02: (60,000 + 30,000) / 10
        cvr = self._delta(target_profit=30000)
        self._assert_figures(cvr, target_units=9000, target_revenue=180000)

    def test_ac04_net_target_profit(self):
        # FS-0303 AC-04 / US-02: 30,000 net at 40 % = 50,000; the units are rounded up, the revenue stays at the cent
        cvr = self._cvr(tax_rate=40.0, **NET)
        cvr.action_recompute()
        self._assert_figures(cvr, target_profit_pretax=50000, target_units=23334, target_revenue=233333.33)

    def test_ac05_margin_of_safety_and_leverage(self):
        # FS-0303 AC-05 / US-03: value, percent and quantity
        self._assert_figures(
            self._delta(), operating_result=20000, mos_ratio=25, margin_of_safety_qty=2000, margin_of_safety=40000, operating_leverage=4)

    def test_ac06_leverage_table(self):
        # FS-0303 AC-06 / US-04, table of §7, read by the Direction
        cvr = self._as(self._delta(), "direction")
        expected = (
            (5000, 100000, 50000, -10000, -5.0, "below_breakeven", -20.0), (6000, 120000, 60000, 0, None, "undefined", 0.0),
            (7000, 140000, 70000, 10000, 7.0, "defined", 14.29), (8000, 160000, 80000, 20000, 4.0, "defined", 25.0),
            (10000, 200000, 100000, 40000, 2.5, "defined", 40.0), (12000, 240000, 120000, 60000, 2.0, "defined", 50.0),
        )
        table = cvr.leverage_table([row[0] for row in expected])
        for row, (volume, revenue, contribution, result, leverage, status, mos) in zip(table, expected, strict=True):
            with self.subTest(volume=volume):
                self._assert_figures(row, volume=volume, revenue=revenue, contribution=contribution, result=result, mos_pct=mos)
                self.assertEqual(row["status"], status)
                if leverage is None:
                    self.assertIsNone(row["leverage"])
                else:
                    self.assertAlmostEqual(row["leverage"], leverage, places=2)

    def test_ac07_profit_graph(self):
        # FS-0303 AC-07 / US-04: from -60,000 at volume 0, through zero at 6,000, the range 4,000-12,000 highlighted
        graph = self._as(self._delta(), "direction").graph_json
        points = graph["result"]
        self._assert_figures(points[0], volume=0, value=-60000)
        self.assertEqual([point["volume"] for point in points], sorted(point["volume"] for point in points))
        self.assertGreaterEqual(points[-1]["volume"], 12000)
        for point in points:
            self.assertAlmostEqual(point["value"], 10 * point["volume"] - 60000, places=2)
        self.assertIn(6000, [point["volume"] for point in points])
        self._assert_figures(graph["break_even"], volume=6000, revenue=120000)
        self._assert_figures(graph["range"], min=4000, max=12000)
        self.assertAlmostEqual(graph["volume"], 8000, places=2)
        # the diagram of revenues and total costs shares the points
        for revenue, cost, result in zip(graph["revenue"], graph["total_cost"], points, strict=True):
            self.assertAlmostEqual(revenue["value"] - cost["value"], result["value"], places=2)

    def test_ac08_change_with_a_reason(self):
        # FS-0303 AC-08 / US-05: 10.00 -> 9.50 is logged, the break-even is 5,714.29 -> 5,715 units
        cvr = self._sourced(self._delta_run())
        cvr.write({"variable_unit": 9.5, "change_reason": "nuovo listino fornitore"})
        self.assertRecordValues(cvr.change_ids, [{
            "parameter": "variable_unit", "original_value": 10.0, "new_value": 9.5, "user_id": self.users["analyst"].id,
            "reason": "nuovo listino fornitore", "company_id": self.alfa.id}])
        self.assertTrue(cvr.change_ids.date)
        self._assert_figures(cvr, bep_units=5715, bep_qty=5714.29)
        self.assertFalse(cvr.change_reason, "The reason of one change must not justify the next one")
        self.assertAlmostEqual(cvr.source_json["variable_unit"]["value"], 10.0, places=2, msg="the value read is remembered")

    def test_ac09_change_without_a_reason(self):
        # FS-0303 AC-09 / US-05: refused at the save, for each of the four parameters
        cvr = self._sourced(self._delta_run())
        for parameter, figure in (("variable_unit", 9.5), ("price_unit", 21.0), ("fixed_cost", 1.0), ("volume", 9000.0)):
            for reason in ({}, {"change_reason": "  "}):
                with self.subTest(parameter=parameter, reason=reason):
                    vals = {parameter: figure, **reason}
                    self._assert_refused(UserError, lambda vals=vals: cvr.write(vals), "Enter the reason for the change of the parameter")
        self._assert_figures(cvr, variable_unit=10, price_unit=20, fixed_cost=60000, volume=8000)
        self.assertFalse(cvr.change_ids)

    def test_ac10_price_below_the_variable_cost(self):
        # FS-0303 AC-10 / US-06: the message names both figures and no result is shown
        cvr = self._delta(price_unit=10, variable_unit=12, extra_charges=9000, target_profit=30000)
        self._assert_refused(
            UserError, cvr.action_recompute, "The price (10.00) does not exceed the unit variable cost (12.00)", "no break-even possible at any volume")
        self.assertFalse(cvr.has_breakeven)
        self._assert_figures(cvr, bep_units=0, bep_revenue=0, target_units=0, extended_bep_units=0, extended_bep_revenue=0, margin_of_safety_qty=0)
        self.assertIsNone(cvr.graph_json["break_even"])

    def test_ac11_extended_break_even(self):
        # FS-0303 AC-11 / US-07: (60,000 + 9,000) / 10, next to the operating break-even
        cvr = self._delta(extra_charges=9000)
        self._assert_figures(cvr, extended_bep_units=6900, extended_bep_revenue=138000, bep_units=6000, bep_revenue=120000)

    def test_ac12_rigid_and_flexible_structure(self):
        # FS-0303 AC-12 / US-08: the break-even of the comparison is the exact one
        cvr = self._cvr(price_unit=20, variable_unit=8, fixed_cost=200, volume=100)
        compared = self._as(cvr, "direction")._cmc_compare_structure(6.0, 500.0)
        self._assert_figures(
            compared, profit_current=1000, leverage_current=1.2, breakeven_current=16.67, profit_up_current=1240, profit_down_current=760,
            profit_alternative=900, leverage_alternative=1.56, breakeven_alternative=35.71, profit_up_alternative=1180, profit_down_alternative=620)

    def test_ac13_break_even_outside_the_range(self):
        # FS-0303 AC-13 / RF-DEC-008
        cvr = self._delta(fixed_cost=140000)
        self._assert_figures(cvr, bep_units=14000)
        for text in ("14,000", "4,000", "12,000", "outside the relevant range", "not reliable"):
            self.assertIn(text, cvr.range_warning or "")

    def test_ac14_declared_assumptions(self):
        # FS-0303 AC-14 / RF-DEC-009: read by the Direction, always there
        texts = self._assumptions(self._as(self._delta(assumption_note="Listino 2027 confermato"), "direction"))
        self.assertLessEqual({"short_run", "linearity", "production_equals_sales", "single_driver", "operating_break_even", "user"}, set(texts))
        self.assertIn("4,000", texts["linearity"])
        self.assertIn("12,000", texts["linearity"])
        self.assertIn("volume", texts["single_driver"].lower())
        self.assertIn("financial charges", texts["operating_break_even"])
        self.assertEqual(texts["user"], "Listino 2027 confermato")
        self.assertTrue(all(texts.values()))
        self.assertNotIn("constant_mix", texts)


@tagged("post_install", "-at_install")
class TestFs0303Rules(CvrCase):
    def test_units_are_rounded_up_without_float_noise(self):
        # FS-0303 §11: 100 / (10.1 - 10) is 1,000.0000000000035 for the machine, 1,000 units for everybody else
        cvr = self._cvr(price_unit=10.1, variable_unit=10.0, fixed_cost=100, target_profit=0.01)
        self._assert_figures(cvr, bep_units=1000, target_units=1001)

    def test_leverage_not_defined_at_break_even(self):
        # FS-0303 §7.2: planned volume = break-even
        cvr = self._delta(volume=6000)
        self.assertEqual(cvr.leverage_status, "undefined")
        self._assert_figures(cvr, operating_result=0, margin_of_safety_qty=0)

    def test_default_volumes_of_the_leverage_table(self):
        # US-04: the table is there before anybody types a volume
        self.assertLessEqual({4000, 6000, 8000, 12000}, {row["volume"] for row in self._delta().leverage_table()})

    def test_leverage_table_costs_no_query(self):
        # access cost: any number of volumes, no read
        cvr = self._delta()
        cvr.leverage_table([1000])
        self.env.flush_all()
        with self.assertQueryCount(0):
            self.assertEqual(len(cvr.leverage_table(range(100, 20100, 100))), 200)

    def test_net_target_without_a_rate(self):
        # FS-0303 §7.2 / §11
        cvr = self._cvr(tax_rate=0, **NET)
        self._assert_refused(UserError, cvr.action_recompute, "Enter the tax rate for the net target profit")

    def test_tax_rate_proposed_by_the_company(self):
        # FS-0303 §6: 24 % unless the Controller sets another one
        self.assertAlmostEqual(self.alfa.cmc_target_tax_rate, 24.0, places=2)
        self.assertIn("cmc_target_tax_rate", self.env["res.config.settings"]._fields)
        self._assert_figures(self._delta(), tax_rate=24)
        self.alfa.cmc_target_tax_rate = 40
        self._assert_figures(self._cvr(**NET), tax_rate=40, target_units=23334)

    def test_range_from_an_approved_cost_function(self):
        # FS-0303 §5.1 / §8.1: the range comes from the behavior of the cost; a proposed function feeds nothing
        self._assert_figures(self._cvr(cost_function_id=self._step_function().id), range_min=4000, range_max=12000)

    def test_cost_function_not_approved_is_refused(self):
        function = self._step_function(approve=False)
        with self.assertRaises(UserError):
            self._delta(cost_function_id=function.id)

    def test_range_warning_follows_the_figures(self):
        # FS-0303 §11: the volume counts as the break-even does; back in the range the warning leaves
        cvr = self._delta()
        self.assertFalse(cvr.range_warning)
        cvr.volume = 13000
        self.assertIn("13,000", cvr.range_warning or "")
        cvr.volume = 8000
        self.assertFalse(cvr.range_warning)
        cvr.range_min = 7000
        self.assertIn("6,000", cvr.range_warning or "")

    def test_range_is_ordered(self):
        with self.assertRaises(ValidationError):
            self._delta(range_min=5000, range_max=4000)

    def test_result_meets_the_margin_of_the_run(self):
        # FS-0303 §8.3: P1 2nd CM 140,000; family F1 3rd CM 146,000, its unit price 45.5555... does not survive two decimals
        run = self._alfa_run()
        product = self._sourced(run, "P1")
        self._assert_figures(product, price_unit=50, variable_unit=30, volume=10000, fixed_cost=60000, operating_result=140000)
        family = self._sourced(run, object_type="product_family", product_id=False, categ_id=self.families["F1"].id)
        self._assert_figures(family, volume=18000, fixed_cost=150000)
        self.assertAlmostEqual(family.operating_result, 146000, delta=0.05)

    def test_common_share_is_part_of_the_fixed_cost(self):
        # FS-0303 §5.1 / §8.3: 2nd CM 140,000 less the declared 20,000 of common costs; declaring it is no manual change
        cvr = self._sourced(self._alfa_run(), "P1", common_fixed_share=20000)
        self._assert_figures(cvr, fixed_cost=80000, operating_result=120000)
        cvr.common_fixed_share = 30000
        self._assert_figures(cvr, fixed_cost=90000, operating_result=110000)
        self.assertFalse(cvr.change_ids)

    def test_whole_company_from_the_run(self):
        # FS-0303 §5.1: the object can be the company: every fixed cost is to be covered, the result is the one of the run
        cvr = self._sourced(self._alfa_run(), object_type="company", product_id=False)
        self._assert_figures(cvr, volume=23000, fixed_cost=370000)
        self.assertAlmostEqual(cvr.operating_result, 76000, delta=0.05)

    def test_source_prevails_on_the_center(self):
        # contract: the center only says where the object is made; its 120,000 of fixed costs are not the ones of P1
        cvr = self._sourced(self._alfa_run(), "P1", center_id=self.centers["F2"].id)
        cvr.action_recompute()
        self._assert_figures(cvr, fixed_cost=60000)

    def test_warning_until_the_run_is_confirmed(self):
        # FS-0303 §7.2
        run = self._delta_run()
        cvr = self._sourced(run)
        self.assertIn("only Computed", cvr.source_warning or "")
        self._as(run, "controller").action_cmc_confirm()
        cvr.invalidate_recordset()
        self.assertFalse(cvr.source_warning)
        self.assertFalse(self._delta().source_warning)

    def test_source_that_cannot_be_read(self):
        # a draft run has no figures, an unsold product no unit price: a clear refusal, no division by zero
        run = self._alfa_run(compute=False)
        with self.assertRaises(UserError):
            self._sourced(run, "P1")
        run.action_compute()
        self._assert_refused(UserError, lambda: self._sourced(run, "P4"), "P4")

    def test_saved_analysis_does_not_follow_the_run(self):
        # FS-0303 §7.1 step 5: a saved analysis is a photograph; the run is not locked by it and is read again on demand
        run = self._as(self._delta_run(), "controller")
        run.action_cmc_confirm()
        cvr = self._sourced(run)
        run.action_cmc_unconfirm()
        run.action_reset_to_draft()
        self._alfa_cost("materials", 8000, "variable", product="Delta", center="F2", date=FEB["date_from"])
        run.action_compute()
        self._assert_figures(cvr, variable_unit=10, bep_units=6000)
        cvr.action_load_source()
        self._assert_figures(cvr, variable_unit=11, bep_units=6667)
        self.assertFalse(cvr.change_ids, "A value read from the source is no manual change")

    def test_change_of_source(self):
        # FS-0303 §7.1 step 1: another source, all the parameters again
        cvr = self._sourced(self._delta_run())
        cvr.margin_run_id = self._delta_run(MAR, variable=8.0)
        self._assert_figures(cvr, variable_unit=8, bep_units=5000)
        self.assertEqual(cvr.date_from, MAR["date_from"])
        self.assertAlmostEqual(cvr.source_json["variable_unit"]["value"], 8, places=2)

    def test_value_given_at_create_is_a_change(self):
        # FS-0303 §11: the form saves the source and the changed value together
        run = self._delta_run()
        self._assert_refused(UserError, lambda: self._sourced(run, variable_unit=9.5), "Enter the reason for the change of the parameter")
        cvr = self._sourced(run, variable_unit=9.5, price_unit=20.0, change_reason="Nuovo listino")
        self.assertRecordValues(cvr.change_ids, [{"parameter": "variable_unit", "original_value": 10.0, "new_value": 9.5, "reason": "Nuovo listino"}])

    def test_same_value_is_no_change(self):
        cvr = self._sourced(self._delta_run())
        cvr.write({"variable_unit": 10.0, "name": "Renamed"})
        self.assertFalse(cvr.change_ids)

    def test_manual_analysis_has_no_log(self):
        # FS-0303 §11: the rule is about a parameter read from the source
        cvr = self._delta()
        self.assertEqual(cvr.source_type, "manual")
        cvr.variable_unit = 9.5
        self.assertFalse(cvr.change_ids)
        self._assert_figures(cvr, bep_units=5715)

    def test_from_the_screen(self):
        # FS-0303 §7.1: the form proposes at the choice of the source and saves the change with its reason
        run = self._delta_run()
        with Form(self.env["cmc.cvr.analysis"].with_user(self.users["analyst"]).with_context(default_company_id=self.alfa.id)) as form:
            form.name = "Screen"
            form.source_type = "margin_run"
            form.object_type = "product"
            form.product_id = self.products["Delta"]
            form.margin_run_id = run
            self.assertAlmostEqual(form.price_unit, 20.0, places=2)
            self.assertAlmostEqual(form.volume, 8000.0, places=2)
            form.variable_unit = 9.5
            form.change_reason = "Nuovo listino"
        cvr = form.record
        self._assert_figures(cvr, price_unit=20, variable_unit=9.5, fixed_cost=60000, bep_units=5715)
        self.assertRecordValues(cvr.change_ids, [{"parameter": "variable_unit", "original_value": 10.0, "new_value": 9.5}])


@tagged("post_install", "-at_install")
class TestFs0303Security(CvrCase):
    def test_analyst_and_controller_work_on_analyses(self):
        # FS-0303 §3: the Analyst creates, calculates and saves; deleting stays with the Controller, as today
        cvr = self._sourced(self._delta_run())
        cvr.action_recompute()
        with self.assertRaises(AccessError):
            cvr.unlink()
        self._as(cvr, "controller").unlink()
        self.assertFalse(cvr.exists())

    def test_change_log_is_written_by_the_system(self):
        # FS-0303 US-05: a trace the users can edit is no trace, not even for the Controller
        cvr = self._sourced(self._delta_run())
        cvr.write({"volume": 9000, "change_reason": "Forecast"})
        for user in ("analyst", "controller"):
            log = self._as(cvr.change_ids, user)
            with self.subTest(user=user):
                with self.assertRaises(AccessError):
                    log.write({"reason": "Other"})
                with self.assertRaises(AccessError):
                    log.unlink()
                with self.assertRaises(AccessError):
                    log.create({"analysis_id": cvr.id, "parameter": "volume", "original_value": 1, "new_value": 2, "reason": "x"})

    def test_direction_reads_only(self):
        # FS-0303 §3: consultation, the saved analysis and its log do not move
        cvr = self._sourced(self._delta_run())
        cvr.write({"volume": 9000, "change_reason": "Forecast"})
        direction = self._as(cvr, "direction")
        self._assert_figures(direction, bep_units=6000)
        self.assertEqual(direction.change_ids.reason, "Forecast")
        self.assertTrue(direction.source_warning)
        for call in (lambda: direction.write({"volume": 1}), direction.unlink, lambda: self._delta(user="direction")):
            with self.assertRaises(AccessError):
                call()

    def test_responsible_reads_his_centers(self):
        # FS-0303 §3: consultation inside the perimeter; the user of the case manages the center of the F2 line
        mine, other, none = (self._delta(center_id=center) for center in (self.centers["F2"].id, self.centers["F1"].id, False))
        Analysis = self.env["cmc.cvr.analysis"].with_user(self.users["responsible"])
        self.assertEqual(Analysis.search([("id", "in", (mine | other | none).ids)]), mine)
        self._assert_figures(self._as(mine, "responsible"), bep_units=6000, operating_result=20000)
        with self.assertRaises(AccessError):
            self._as(other, "responsible").read(["bep_units"])
        with self.assertRaises(AccessError):
            self._as(mine, "responsible").write({"volume": 1})

    def test_plain_user_has_no_access(self):
        cvr = self._sourced(self._delta_run())
        cvr.write({"volume": 9000, "change_reason": "Forecast"})
        for record in (cvr, cvr.change_ids):
            with self.subTest(model=record._name), self.assertRaises(AccessError):
                self._as(record, "outsider").read(["company_id"])
        with self.assertRaises(AccessError):
            self._delta(user="outsider")

    def test_second_company_is_separate(self):
        # the analyses of Alfa are not readable from Beta, and its runs are no source there
        beta = self.env["res.company"].create({"name": "H2 Beta", "currency_id": self.alfa.currency_id.id})
        user = self._alfa_user("h2_beta", "base.group_user,cmc_base.group_cmc_manager", company=beta)
        run = self._delta_run()
        cvr = self._sourced(run)
        cvr.write({"volume": 9000, "change_reason": "Forecast"})
        for record in (cvr, cvr.change_ids):
            Model = self.env[record._name].with_user(user).with_context(allowed_company_ids=beta.ids)
            with self.subTest(model=record._name):
                self.assertFalse(Model.search([("id", "in", record.ids)]))
        with self.assertRaises(UserError):
            self.env["cmc.cvr.analysis"].with_user(user).with_context(allowed_company_ids=beta.ids).create({
                "name": "Foreign", "company_id": beta.id, "source_type": "margin_run", "margin_run_id": run.id, "object_type": "product",
                "product_id": self.products["Delta"].id})
