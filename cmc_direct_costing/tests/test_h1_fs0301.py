"""Acceptance FS-0301 - the direct costing margin statement, simple and evolved, by level and by dimension.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0301 §7, §8, §10, §11. Case, contract and choices: ``h1_common.py``.
AC-11 (budget) is in ``cmc_direct_costing_budget/tests``. The bill of AC-13 is its analytic line: this module does not depend on
``account``.
"""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .h1_common import NOVEMBER, AlfaMixin

QUERY_TOLERANCE = 10


class AlfaCase(AlfaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._alfa_setup()


@tagged("post_install", "-at_install")
class TestFs0301Acceptance(AlfaCase):
    def test_ac01_simple_direct_costing(self):
        # FS-0301 AC-01 / RF-DC-001: one margin, every fixed cost below it
        run = self._alfa_run("simple")
        self.assertEqual(run.state, "done")
        self._assert_totals(run, revenue_total=1220000, variable_total=774000, input_total=1144000, unclassified_total=0, result=76000)
        self.assertAlmostEqual(run.specific_total + run.common_total, 370000, places=2)
        rows = self._alfa_rows(self._alfa_statement(run))
        for key, total in (("revenue", 1220000), ("variable", 774000), ("cm1", 446000), ("fixed", 370000), ("result", 76000)):
            self._assert_row(rows, key, {}, total)
        self.assertNotIn("cm2", rows)

    def test_ac02_evolved_by_product(self):
        # FS-0301 AC-02 / RF-DC-002: the second margin takes off the fixed costs of the product only
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run()))
        self._assert_row(rows, "revenue", {"P1": 500000, "P2": 320000, "P3": 400000}, 1220000)
        self._assert_row(rows, "variable", {"P1": 300000, "P2": 224000, "P3": 250000}, 774000)
        self._assert_row(rows, "cm1", {"P1": 200000, "P2": 96000, "P3": 150000}, 446000)
        self._assert_row(rows, "specific_1", {"P1": 60000, "P2": 40000, "P3": 70000}, 170000)
        self._assert_row(rows, "cm2", {"P1": 140000, "P2": 56000, "P3": 80000}, 276000)

    def test_ac03_evolved_by_family(self):
        # FS-0301 AC-03 / RF-DC-003: the third margin by family, same result as the simple scheme
        run = self._alfa_run()
        self._assert_totals(run, variable_total=774000, specific_total=250000, common_total=120000, unclassified_total=0, result=76000)
        rows = self._alfa_rows(self._alfa_statement(run, "product_family"))
        self._assert_row(rows, "cm1", {"F1": 296000, "F2": 150000}, 446000)
        self._assert_row(rows, "specific_1", {"F1": 100000, "F2": 70000}, 170000)
        self._assert_row(rows, "cm2", {"F1": 196000, "F2": 80000}, 276000)
        self._assert_row(rows, "specific_2", {"F1": 50000, "F2": 30000}, 80000)
        self._assert_row(rows, "cm3", {"F1": 146000, "F2": 50000}, 196000)
        self._assert_row(rows, "common", {}, 120000)
        self._assert_row(rows, "result", {}, 76000)
        self.assertAlmostEqual(self._alfa_run("simple").result, run.result, places=2)

    def test_ac04_family_cost_only_on_the_family(self):
        # FS-0301 AC-04 / §11: a fixed cost is not spread below its level, even when its line names a product of the family
        statement = self._alfa_statement(self._alfa_run(), group_by="product_family")
        rows = self._alfa_rows(statement)
        self._assert_row(rows, "specific_2", {"P1": 0, "P2": 0, "P3": 0, "F1": 50000, "F2": 30000}, 80000)
        self._assert_row(rows, "specific_1", {"P1": 60000, "P2": 40000, "F1": 100000})
        self._assert_row(rows, "cm3", {"P1": 0, "P2": 0, "F1": 146000, "F2": 50000}, 196000)
        columns = [column["key"] for column in statement.cmc_reclass_json["columns"]]
        self.assertEqual(columns, [self._alfa_column(code) for code in ("P1", "P2", "F1", "P3", "F2")])

    def test_ac05_unit_margin_percent_and_share(self):
        # FS-0301 AC-05 / RF-DC-006: 96,000 / 8,000, / 320,000 and / 446,000
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run()))
        self._assert_row(rows, "quantity", {"P2": 8000})
        self._assert_row(rows, "cm1_unit", {"P2": 12.0})
        self._assert_row(rows, "cm1_pct", {"P2": 30.0}, 36.6, places=1)
        self._assert_row(rows, "cm1_share", {"P2": 21.5}, 100.0, places=1)

    def test_ac06_change_of_dimension(self):
        # FS-0301 AC-06 / US-04: the same facts read by channel; what is not specific to a channel goes down one row
        run = self._alfa_run()
        facts = run.fact_ids
        rows = self._alfa_rows(self._alfa_statement(run, "channel"))
        self._assert_row(rows, "cm1", {"retail": 240000, "online": 206000}, 446000)
        self._assert_row(rows, "specific_dimension", {"retail": 0, "online": 10000}, 10000)
        self._assert_row(rows, "not_specific", {"retail": 0, "online": 0}, 360000)
        self._assert_row(rows, "result", {}, 76000)
        self.assertEqual(run.fact_ids, facts, "Another dimension must not recompute the run")

    def test_ac07_drill_down_to_the_lines(self):
        # FS-0301 AC-07 / US-05: the lines behind the variable cost of P1 add up to 300,000.00
        statement = self._alfa_statement(self._alfa_run(), user="analyst", group_by="product_family")
        for row, column, expected in (
            ("variable", "P1", -300000), ("variable_commercial", "P1", -30000), ("revenue", "P1", 500000),
            ("specific_1", "P3", -70000), ("specific_2", "F1", -50000),
        ):
            with self.subTest(row=row, column=column):
                action = statement.action_drill_down(row, self._alfa_column(column))
                self.assertEqual((action["type"], action["res_model"]), ("ir.actions.act_window", "account.analytic.line"))
                lines = self.env["account.analytic.line"].with_user(self.users["analyst"]).search(action["domain"])
                self.assertAlmostEqual(sum(lines.mapped("amount")), expected, places=2)

    def test_ac08_unclassified_cost_blocks_the_confirmation(self):
        # FS-0301 AC-08 / US-06: computing goes through with a warning, confirming does not
        line = self._alfa_cost("misc", 4500, False, center="HQ")
        run = self._alfa_run()
        self.assertEqual(run.state, "done")
        self._assert_totals(run, input_total=1148500, unclassified_total=4500, common_total=120000, result=71500)
        self.assertIn("H1 misc", run.warning_message)
        controller = run.with_user(self.users["controller"])
        self._assert_refused(UserError, controller.action_cmc_confirm, "4,500.00", "of unclassified costs remain: classify or assign them before confirming")
        self.assertFalse(run.cmc_confirmed)
        # once classified and computed again the run is confirmed
        line.write({"cmc_behavior": "fixed", "cmc_specificity": "common"})
        run.action_reset_to_draft()
        run.action_compute()
        controller.action_cmc_confirm()
        self.assertTrue(run.cmc_confirmed)
        self._assert_totals(run, unclassified_total=0, common_total=124500)

    def test_ac09_difference_over_the_tolerance(self):
        # FS-0301 AC-09 / US-06: 12.00 of difference against a tolerance of 1.00 leaves the run in draft
        run = self._alfa_run(compute=False)
        self.assertEqual(self.alfa.cmc_margin_tolerance, 1.0)
        self.patch(self.env.registry["cmc.margin.run"], "_cmc_input_total", lambda run: 1144012.0)
        self._assert_refused(UserError, run.action_compute, "The classified total differs from the input total by", "12.00")
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.fact_ids)
        # the tolerance is a parameter of the company
        self.alfa.cmc_margin_tolerance = 12.0
        run.action_compute()
        self.assertEqual(run.state, "done")

    def test_ac10_product_without_sales(self):
        # FS-0301 AC-10 / §7.2: the fixed cost of an unsold product shows, and lowers the result
        self._alfa_cost("moulds", 15000, "fixed", product="P4", center="HQ")
        run = self._alfa_run()
        statement = self._alfa_statement(run)
        rows = self._alfa_rows(statement)
        self.assertIn(self._alfa_column("P4"), [column["key"] for column in statement.cmc_reclass_json["columns"]])
        self._assert_row(rows, "revenue", {"P4": 0})
        self._assert_row(rows, "cm1", {"P4": 0}, 446000)
        self._assert_row(rows, "cm1_pct", {"P4": 0})
        self._assert_row(rows, "cm2", {"P4": -15000}, 261000)
        self._assert_row(rows, "result", {}, 61000)

    def test_ac12_responsible_sees_his_perimeter(self):
        # FS-0301 AC-12 / US-08: the manager of the F2 line reads P3 and F2, neither the common costs (20,000 are on his own
        # center) nor the result of the company
        run = self._alfa_run()
        statement = self._alfa_statement(run, user="responsible", group_by="product_family")
        payload = statement.cmc_reclass_json
        self.assertEqual([column["key"] for column in payload["columns"]], [self._alfa_column("P3"), self._alfa_column("F2")])
        rows = self._alfa_rows(statement)
        self._assert_row(rows, "cm1", {"P3": 150000, "F2": 150000}, 150000)
        self._assert_row(rows, "cm3", {"F2": 50000}, 50000)
        # the share on the margin of the company would give that margin away
        self._assert_row(rows, "cm1_share", {"P3": 100.0}, places=1)
        self.assertFalse({"common", "not_specific", "unclassified", "result"} & rows.keys())
        facts = self.env["cmc.margin.fact"].with_user(self.users["responsible"]).search([("run_id", "=", run.id)])
        self.assertTrue(facts)
        self.assertEqual(facts.center_id, self.centers["F2"])
        self.assertNotIn("common", facts.mapped("bucket"))
        for fname in ("result", "common_total", "revenue_total", "input_total"):
            with self.subTest(field=fname), self.assertRaises(AccessError):
                run.with_user(self.users["responsible"]).read([fname])

    def test_ac13_source_changed_after_the_confirmation(self):
        # FS-0301 AC-13 / §7.2: a late cost of 2,000 raises a warning; the figures move only after reopening
        run = self._alfa_run()
        controller = run.with_user(self.users["controller"])
        controller.action_cmc_confirm()
        self.assertFalse(run.input_warning)
        # no center on the line: the change must be seen all the same
        self._alfa_cost("materials", 2000, "variable", product="P1", channel="retail")
        run.invalidate_recordset()
        self.assertAlmostEqual(run.cmc_input_delta, 2000, places=2)
        self.assertIn("Source data changed after the confirmation", run.input_warning)
        self._assert_row(self._alfa_rows(self._alfa_statement(run)), "cm1", {"P1": 200000}, 446000)
        self._assert_totals(run, input_total=1144000, result=76000)
        controller.action_cmc_unconfirm()
        controller.action_reset_to_draft()
        controller.action_compute()
        self.assertFalse(run.input_warning)
        self._assert_row(self._alfa_rows(self._alfa_statement(run)), "cm1", {"P1": 198000}, 444000)

    def test_ac13_cost_moved_between_products_after_the_confirmation(self):
        # the total does not change, the margins of the two products do
        run = self._alfa_run()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        self._alfa_cost("materials", 2000, "variable", product="P1", channel="retail")
        self._alfa_cost("materials", -2000, "variable", product="P2", channel="retail")
        run.invalidate_recordset()
        self.assertAlmostEqual(run.cmc_input_delta, 0.0, places=2)
        self.assertIn("Source data changed after the confirmation", run.input_warning or "")

    def test_rf_dc_004_margin_by_responsibility_center(self):
        run = self._alfa_run()
        rows = self._alfa_rows(self._alfa_statement(run, dimension="center"))
        facts = run.fact_ids.filtered("center_id")
        fixed = facts.filtered(lambda fact: fact.bucket in ("specific", "common"))
        self.assertTrue(fixed)
        for center in fixed.center_id:
            own = fixed.filtered(lambda fact, center=center: fact.center_id == center)
            self.assertAlmostEqual(rows["specific_dimension"]["values"]["center-%s" % center.id], sum(own.mapped("amount")), places=2, msg=center.name)
        self._assert_row(rows, "result", {}, run.result)

    def test_ac14_volume_margin_matrix(self):
        # FS-0301 AC-14 / US-09: median volume 8,000 and average CM% 36.6; a value equal to the threshold is high
        matrix = self._alfa_statement(self._alfa_run())._cmc_matrix()
        self.assertAlmostEqual(matrix["volume_threshold"], 8000, places=2)
        self.assertAlmostEqual(matrix["margin_threshold"], 36.6, places=1)
        quadrants = {row["id"]: row["quadrant"] for row in matrix["rows"]}
        self.assertEqual(quadrants, {self.products["P1"].id: "star", self.products["P3"].id: "push", self.products["P2"].id: "reprice"})
        percents = {row["id"]: round(row["cm1_pct"], 1) for row in matrix["rows"]}
        self.assertEqual(percents, {self.products["P1"].id: 40.0, self.products["P3"].id: 37.5, self.products["P2"].id: 30.0})

    def test_ac15_indirect_variable_on_its_driver(self):
        # FS-0301 AC-15 / RF-DC-004: energy 9,000 on 300 machine hours, 200 of them of P1
        self._alfa_energy({"P1": 200, "P2": 60, "P3": 40})
        run = self._alfa_run()
        self._assert_totals(run, input_total=1153000, variable_total=783000, result=67000)
        rows = self._alfa_rows(self._alfa_statement(run))
        self._assert_row(rows, "variable_indirect", {"P1": 6000, "P2": 1800, "P3": 1200}, 9000)
        self.assertIn("Machine hours", rows["variable_indirect"]["label"])
        self._assert_row(rows, "cm1", {"P1": 194000}, 437000)
        self.assertEqual(run.fact_ids.filtered(lambda fact: fact.bucket == "variable_indirect").driver_id, self.machine_hours)


@tagged("post_install", "-at_install")
class TestFs0301Rules(AlfaCase):
    def test_draft_run_shows_the_input_total(self):
        # FS-0301 §7.1 step 1: the cost of the perimeter is known before computing
        run = self._alfa_run(compute=False)
        self.assertEqual(run.state, "draft")
        self._assert_totals(run, input_total=1144000)

    def test_conservation_of_the_input(self):
        # FS-0301 §8.3 / §11: every cost is counted once, whatever its class
        self._alfa_cost("misc", 4500, False, center="HQ")
        self._alfa_energy({"P1": 1, "P2": 1, "P3": 1}, amount=100)
        run = self._alfa_run()
        self.assertAlmostEqual(run.input_total, 1148600, places=2)
        classes = run.variable_total + run.specific_total + run.common_total + run.unclassified_total
        self.assertAlmostEqual(classes, run.input_total, places=2)
        costs = run.fact_ids.filtered(lambda fact: fact.bucket != "revenue")
        self.assertAlmostEqual(sum(costs.mapped("amount")), run.input_total, places=2, msg="the cents of 100 / 3 are not lost")

    def test_variable_costs_by_destination(self):
        # FS-0301 §5.3: industrial 27 x 10,000, commercial 3 x 10,000 for P1
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run()))
        self._assert_row(rows, "variable_industrial", {"P1": 270000, "P2": 200000, "P3": 225000}, 695000)
        self._assert_row(rows, "variable_commercial", {"P1": 30000, "P2": 24000, "P3": 25000}, 79000)

    def test_indirect_variable_without_driver(self):
        # FS-0301 §7.2: no driver on the nature, the amount stays at company level and the warning lists it
        self._alfa_energy()
        self._assert_unattributed(self._alfa_run())

    def test_indirect_variable_without_measures(self):
        # FS-0301 §7.2: a driver nobody measured in the period cannot attribute anything either
        self._alfa_energy({})
        self._assert_unattributed(self._alfa_run())

    def _assert_unattributed(self, run):
        self._assert_totals(run, variable_total=783000, unclassified_total=0, result=67000)
        self.assertIn("H1 energy", run.warning_message)
        self.assertIn("9,000.00", run.warning_message)
        rows = self._alfa_rows(self._alfa_statement(run))
        self._assert_row(rows, "variable_unattributed", {"P1": 0, "P2": 0, "P3": 0}, 9000)
        self._assert_row(rows, "cm1", {"P1": 200000, "P2": 96000, "P3": 150000})
        self._assert_row(rows, "result", {}, 67000)

    def test_specificity_of_the_line_prevails(self):
        # FS-0301 §5.3: a common nature, but this line is specific to P1
        self._alfa_cost("administration", 5000, "fixed", product="P1", center="HQ", cmc_specificity="object")
        run = self._alfa_run()
        self._assert_totals(run, specific_total=255000, common_total=120000)
        self._assert_row(self._alfa_rows(self._alfa_statement(run)), "cm2", {"P1": 135000})

    def test_fixed_cost_that_cannot_be_placed_is_unclassified(self):
        # FS-0301 §5.2: no specificity level, no object to be specific to, or neither fixed nor variable
        self._alfa_cost("misc", 100, "fixed", center="HQ")
        self._alfa_cost("moulds", 200, "fixed", center="HQ")
        self._alfa_cost("materials", 400, "semi_variable", product="P1", center="F1")
        self._assert_totals(self._alfa_run(), unclassified_total=700, specific_total=250000, common_total=120000, variable_total=774000)

    def test_common_costs_are_never_on_an_object(self):
        # FS-0301 §11: in every dimension the common costs have a total and no cell
        run = self._alfa_run()
        for dimension in ("product", "product_family"):
            with self.subTest(dimension=dimension):
                values = self._alfa_rows(self._alfa_statement(run, dimension))["common"]["values"] or {}
                self.assertFalse(any(values.values()))
        common = run.fact_ids.filtered(lambda fact: fact.bucket == "common")
        self.assertFalse(common.product_id or common.categ_id)

    def test_lines_without_the_key_keep_the_total(self):
        # FS-0301 §8.3: the online sales have no customer; they stay in their own column, the total is the one of the company
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run(), "customer"))
        values = rows["cm1"]["values"]
        self.assertAlmostEqual(values["customer-%s" % self.customer.id], 240000, places=2)
        self.assertAlmostEqual(values["customer-0"], 206000, places=2)
        self._assert_row(rows, "cm1", {}, 446000)
        self._assert_row(rows, "result", {}, 76000)

    def test_third_level_of_the_scheme(self):
        # FS-0301 §5.1: up to three levels; a level the scheme does not have is common
        types = {name: self._alfa_object_type(name) for name in ("product", "product_family")}
        scheme = self.env["cmc.margin.scheme"].create({
            "name": "Three levels", "company_id": self.alfa.id, "scheme_type": "evolved", "level_1_type_id": types["product"].id,
            "level_2_type_id": types["product_family"].id, "level_3_type_id": self._alfa_object_type("channel").id})
        self._alfa_cost("administration", 7000, "fixed", center="HQ", channel="online", cmc_specificity="level_3")
        run = self._alfa_run(scheme_id=scheme.id)
        self._assert_totals(run, specific_total=257000, common_total=120000, result=69000)
        self.assertAlmostEqual(sum(run.fact_ids.filtered(lambda fact: fact.level == 3).mapped("amount")), 7000, places=2)
        self._assert_totals(self._alfa_run(), specific_total=250000, common_total=127000, result=69000)

    def test_only_the_period_is_read(self):
        # FS-0301 §5.2: the perimeter is the period of the run
        for day in (date(2026, 10, 31), date(2026, 12, 1)):
            self._alfa_cost("materials", 999, "variable", product="P1", center="F1", date=day)
            self._alfa_revenue(999, product="P1", center="F1", date=day)
        self._assert_totals(self._alfa_run(), revenue_total=1220000, input_total=1144000)

    def test_confirmed_run_is_not_computed_again(self):
        # FS-0301 §11: «Elaborazione confermata: riaprila per ricalcolare»
        run = self._alfa_run()
        controller = run.with_user(self.users["controller"])
        controller.action_cmc_confirm()
        self._assert_refused(UserError, controller.action_compute, "is confirmed: reopen it to compute it again")
        self.assertTrue(run.cmc_confirmed)

    def test_run_used_by_an_approved_decision_is_not_reopened(self):
        # FS-0301 §7.2 / §11: the run read by a confirmed decision stays as it is
        controller = self._alfa_run().with_user(self.users["controller"])
        controller.action_cmc_confirm()
        decision = self.env["cmc.decision"].with_user(self.users["controller"]).create({
            "name": "DEC-2026-014", "decision_type": "generic", "date": NOVEMBER["date_to"], "company_id": self.alfa.id,
            "line_ids": [(0, 0, {"name": "Revenue", "line_type": "revenue", "amount_current": 1, "amount_alternative": 2})]})
        decision.action_compute()
        decision.with_context(cmc_run_state=CMC_RUN_STATE)._cmc_record_usage(controller)
        decision.action_cmc_confirm()
        self._assert_refused(UserError, controller.action_cmc_unconfirm, "DEC-2026-014")
        self._assert_refused(UserError, controller.action_reset_to_draft, "DEC-2026-014")
        self.assertTrue(controller.cmc_confirmed)

    def test_a_run_read_by_two_decisions_is_named_once(self):
        run = self._alfa_run()
        for name in ("First", "Second"):
            decision = self.env["cmc.decision"].create({
                "name": name, "decision_type": "generic", "date": NOVEMBER["date_to"], "company_id": self.alfa.id,
                "line_ids": [(0, 0, {"name": "Revenue", "line_type": "revenue", "amount_current": 1, "amount_alternative": 2})]})
            decision.action_compute()
            decision.with_context(cmc_run_state=CMC_RUN_STATE)._cmc_record_usage(run)
        with self.assertRaises(UserError) as refused:
            run.action_reset_to_draft()
        self.assertEqual(str(refused.exception).count(run.display_name), 1)

    def test_late_revenue_raises_the_warning_too(self):
        # FS-0301 §7.2: "source data" are the revenues as well as the costs
        run = self._alfa_run()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        self._alfa_revenue(1000, product="P1", center="F1")
        run.invalidate_recordset()
        self.assertIn("Source data changed after the confirmation", run.input_warning or "")
        self._assert_totals(run, revenue_total=1220000, result=76000)

    def test_footnote_on_the_differential_analysis(self):
        # FS-0301 §11: a negative 2nd CM is no reason to drop a product
        self._alfa_cost("moulds", 15000, "fixed", product="P4", center="HQ")
        note = self._alfa_statement(self._alfa_run()).cmc_reclass_json["note"]
        self.assertIn("differential analysis", note)
        self.assertIn("avoidable fixed costs", note)

    def test_matrix_with_typed_thresholds(self):
        # FS-0301 §11: low volume and low margin = to review
        matrix = self._alfa_statement(self._alfa_run(), volume_threshold=9000, margin_threshold=38)._cmc_matrix()
        quadrants = {row["id"]: row["quadrant"] for row in matrix["rows"]}
        self.assertEqual(quadrants, {self.products["P1"].id: "star", self.products["P2"].id: "review", self.products["P3"].id: "review"})

    def test_matrix_leaves_out_what_was_not_sold(self):
        # US-09: an unsold product would move the median from 8,000 to 6,500
        self._alfa_cost("moulds", 15000, "fixed", product="P4", center="HQ")
        matrix = self._alfa_statement(self._alfa_run())._cmc_matrix()
        self.assertAlmostEqual(matrix["volume_threshold"], 8000, places=2)
        self.assertNotIn(self.products["P4"].id, [row["id"] for row in matrix["rows"]])

    def test_ranking_by_margin(self):
        # US-09: the classification of the products by 1st CM
        ranking = self._alfa_statement(self._alfa_run())._cmc_ranking()
        self.assertEqual([row["id"] for row in ranking], [self.products[code].id for code in ("P1", "P3", "P2")])
        self.assertEqual([round(row["cm1"], 2) for row in ranking], [200000, 150000, 96000])
        self.assertAlmostEqual(ranking[2]["cm1_unit"], 12.0, places=2)

    def test_figures_read_by_the_other_lots(self):
        # Plan of spec 03: the one reader of CVP, decisions and profitability
        run = self._alfa_run()
        expected = {
            "product": {
                self.products["P1"].id: (10000, 500000, 300000, 60000, 200000, 140000),
                self.products["P4"].id: (0, 0, 0, 0, 0, 0),
            },
            "product_family": {self.families["F1"].id: (18000, 820000, 524000, 100000, 296000, 196000)},
            "channel": {self.channels["online"].id: (10000, 560000, 354000, 10000, 206000, 196000)},
        }
        for dimension, by_id in expected.items():
            figures = run._cmc_object_figures(dimension, list(by_id))
            self.assertEqual(set(figures), set(by_id))
            for record_id, values in by_id.items():
                for key, value in zip(("quantity", "revenue", "variable", "specific", "cm1", "cm2"), values, strict=True):
                    with self.subTest(dimension=dimension, record=record_id, key=key):
                        self.assertAlmostEqual(figures[record_id][key], value, places=2)
        family = run._cmc_object_figures("product_family", [self.families["F1"].id])[self.families["F1"].id]
        self._assert_values(family, specific=100000, cm2=196000, specific_2=50000, specific_3=0, cm3=146000)

    def _assert_values(self, values, **expected):
        for key, figure in expected.items():
            self.assertAlmostEqual(values[key], figure, places=2, msg=key)

    def test_family_cost_needs_no_product(self):
        # FS-0301 §5.2: a cost of a family names the family on its line; it prevails on the category of a product
        self._alfa_cost("fairs", 5000, "fixed", center="F1", cmc_categ_id=self.families["F1"].id)
        self._alfa_cost("fairs", 1000, "fixed", product="P1", center="F1", cmc_categ_id=self.families["F2"].id)
        run = self._alfa_run()
        self._assert_totals(run, specific_total=256000, unclassified_total=0, result=70000)
        rows = self._alfa_rows(self._alfa_statement(run, "product_family"))
        self._assert_row(rows, "specific_2", {"F1": 55000, "F2": 31000}, 86000)

    def test_supplier_of_a_vendor_bill_is_no_customer(self):
        # AD: the partner of a cost from a vendor document is a supplier, unless the cost object is a customer
        if "vendor_bill" not in dict(self.env["account.analytic.line"]._fields["category"]._description_selection(self.env)):
            self.skipTest("Vendor documents need the accounting module.")
        supplier = self.env["res.partner"].create({"name": "H1 Supplier"})
        keys = {"product": "P1", "center": "F1", "partner_id": supplier.id, "category": "vendor_bill"}
        self._alfa_cost("materials", 700, "variable", **keys)
        obj = self.env["cmc.cost.object"]._cmc_ensure_objects(self.customer, self.alfa, "customer")
        self._alfa_cost("materials", 300, "variable", cmc_cost_object_id=obj.id, **keys)
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run(), "customer"))
        self.assertNotIn("customer-%s" % supplier.id, rows["variable"]["values"])
        self.assertAlmostEqual(rows["variable"]["values"]["customer-0"], 354000 + 700, places=2)
        self.assertAlmostEqual(rows["variable"]["values"]["customer-%s" % self.customer.id], 420000 + 300, places=2)

    def test_responsible_drill_down_has_no_common_cost(self):
        # FS-0301 AC-12: the drill-down gives the Responsible the lines of the figure he reads, the rent of his center is not one
        statement = self._alfa_statement(self._alfa_run("simple"), user="responsible")
        action = statement.action_drill_down("fixed", "total")
        self.assertEqual(action["domain"], [("id", "in", [])])
        self._assert_refused(AccessError, lambda: statement.action_drill_down("result", "total"), "perimeter")

    def test_dimensions_offered(self):
        # Plan of spec 03: the dimensions configured for the company, and no other
        Statement = self.env["cmc.margin.statement"].with_user(self.users["direction"])
        self.assertLessEqual({"product", "product_family", "customer", "channel"}, set(dict(Statement._cmc_dimensions())))
        self._alfa_object_type("channel").active = False
        self.assertNotIn("channel", dict(Statement._cmc_dimensions()))

    def test_dimension_without_its_module_is_not_offered(self):
        # Plan of spec 03: a channel read from the sales team needs the module of the sales teams
        if "crm.team" in self.env:
            self.skipTest("The sales teams are installed here: the absence of their module cannot be observed.")
        self._alfa_object_type("channel", source="attribute", read_rule="sales_team")
        self.assertNotIn("channel", dict(self.env["cmc.margin.statement"]._cmc_dimensions()))


@tagged("post_install", "-at_install")
class TestFs0301Scheme(AlfaCase):
    def test_two_schemes_per_company(self):
        # FS-0301 §6: a new company starts with the simple and the evolved scheme
        company = self.env["res.company"].create({"name": "H1 new company"})
        schemes = self.env["cmc.margin.scheme"].search([("company_id", "=", company.id)])
        self.assertEqual(sorted(schemes.mapped("scheme_type")), ["evolved", "simple"])
        evolved = schemes.filtered(lambda scheme: scheme.scheme_type == "evolved")
        self.assertEqual((evolved.level_1_type_id.object_type, evolved.level_2_type_id.object_type), ("product", "product_family"))
        self.assertFalse(evolved.level_3_type_id)

    def test_levels_are_checked(self):
        # FS-0301 §5.1: the hierarchy of an evolved scheme is complete, ordered and without repetitions
        product, family = (self._alfa_object_type(name).id for name in ("product", "product_family"))
        for levels in ({}, {"level_2_type_id": family}, {"level_1_type_id": product, "level_3_type_id": family},
                       {"level_1_type_id": product, "level_2_type_id": product}):
            with self.subTest(levels=levels), self.assertRaises(ValidationError):
                self.env["cmc.margin.scheme"].create({"name": "Wrong", "company_id": self.alfa.id, "scheme_type": "evolved", **levels})


    def test_the_structure_of_a_used_scheme_is_kept(self):
        # the statement reads the levels live: a simple scheme under an evolved run lost 160,000 of specific costs
        run = self._alfa_run()
        scheme = run.scheme_id.with_user(self.users["controller"])
        customer = self._alfa_object_type("customer")
        for vals in ({"scheme_type": "simple"}, {"level_1_type_id": customer.id}):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, run.name), self.env.cr.savepoint():
                scheme.write(vals)
        # RN-170: nor does the way its levels are read
        with self.assertRaisesRegex(UserError, run.name), self.env.cr.savepoint():
            scheme.level_1_type_id.with_user(self.users["controller"]).write({"read_rule": "partner"})
        scheme.write({"name": "Renamed", "scheme_type": "evolved"})
        run.action_reset_to_draft()
        scheme.write({"scheme_type": "simple"})


@tagged("post_install", "-at_install")
class TestFs0301Security(AlfaCase):
    def test_analyst_computes_but_does_not_confirm(self):
        # FS-0301 §3: the Analyst computes and resets, the Controller confirms; nobody writes a result by hand
        run = self._alfa_run(user="analyst")
        with self.assertRaises(AccessError):
            run.action_cmc_confirm()
        with self.assertRaises(UserError):
            run.fact_ids[:1].write({"amount": 1.0})
        with self.assertRaises(AccessError):
            run.scheme_id.write({"name": "Mine"})
        run.action_reset_to_draft()
        self.assertFalse(run.fact_ids)

    def test_controller_configures_and_confirms(self):
        # FS-0301 §3: schemes, natures and confirmation belong to the Controller
        controller = self.users["controller"]
        run = self._alfa_run()
        run.with_user(controller).action_cmc_confirm()
        self.assertEqual(run.cmc_confirmed_by_id, controller)
        self._alfa_scheme("simple").with_user(controller).write({"name": "Simple of Alfa"})
        self.natures["misc"].with_user(controller).write({"cmc_specificity": "common"})
        self.assertEqual(self.natures["misc"].cmc_specificity, "common")

    def test_direction_reads_only(self):
        # FS-0301 §3: the Direction reads every statement and changes nothing
        run = self._alfa_run().with_user(self.users["direction"])
        self._assert_totals(run, result=76000)
        self._assert_row(self._alfa_rows(self._alfa_statement(run)), "result", {}, 76000)
        for call in (run.action_reset_to_draft, run.action_cmc_confirm, lambda: run.write({"name": "Mine"})):
            with self.assertRaises(AccessError):
                call()
        with self.assertRaises(AccessError):
            self._alfa_run(user="direction", compute=False)

    def test_responsible_does_not_compute(self):
        # FS-0301 §3: consultation only
        with self.assertRaises(AccessError):
            self._alfa_run(user="responsible", compute=False)
        with self.assertRaises(AccessError):
            self._alfa_run().with_user(self.users["responsible"]).action_reset_to_draft()

    def test_plain_user_has_no_access(self):
        # FS-0301 §3: who has no controlling role reads neither the run, nor the facts, nor the statement
        run = self._alfa_run()
        for record in (run, run.fact_ids[:1], run.scheme_id):
            with self.subTest(model=record._name), self.assertRaises(AccessError):
                record.with_user(self.users["outsider"]).read(["company_id"])
        with self.assertRaises(AccessError):
            self._alfa_statement(run, user="outsider")

    def test_second_company_is_separate(self):
        # FS-0301 §5.2: the perimeter of a run is one company, for the reader and for the engine
        beta = self.env["res.company"].create({"name": "H1 Beta", "currency_id": self.alfa.currency_id.id})
        user = self._alfa_user("h1_beta", "base.group_user,cmc_base.group_cmc_manager", company=beta)
        run = self._alfa_run()
        for model, domain in (("cmc.margin.run", [("id", "=", run.id)]), ("cmc.margin.fact", [("run_id", "=", run.id)]),
                              ("cmc.margin.scheme", [("company_id", "=", self.alfa.id)])):
            with self.subTest(model=model):
                self.assertFalse(self.env[model].with_user(user).with_context(allowed_company_ids=beta.ids).search(domain))
        scheme = self.env["cmc.margin.scheme"].search([("company_id", "=", beta.id), ("scheme_type", "=", "simple")])
        other = self.env["cmc.margin.run"].with_user(user).with_context(allowed_company_ids=beta.ids).create({
            "name": "Beta", "company_id": beta.id, "scheme_id": scheme.id, **NOVEMBER})
        other.action_compute()
        self._assert_totals(other, revenue_total=0, input_total=0, result=0)


@tagged("post_install", "-at_install")
class TestFs0301Volume(AlfaCase):
    """AD-114: the lines, the products and the indirect costs are read in groups, never one by one."""

    def _month(self, month, count):
        """`count` products sold in the month, each with its costs and its machine hours."""
        products = self.env["product.product"].create([
            {"name": "Vol %s-%s" % (month, i), "categ_id": self.families["F1"].id, "company_id": self.alfa.id} for i in range(count)])
        day = date(2026, month, 10)
        common = {"name": "vol", "company_id": self.alfa.id, "date": day, "account_id": self.centers["F1"].id}
        vals_list = [{**common, "amount": -100.0, "cmc_behavior": "variable", "cmc_cost_element_id": self.natures["energy"].id}]
        for product in products:
            vals_list += [
                {**common, "product_id": product.id, "amount": 1000.0, "unit_amount": 10.0},
                {**common, "product_id": product.id, "amount": -600.0, "cmc_behavior": "variable", "cmc_cost_element_id": self.natures["materials"].id},
                {**common, "product_id": product.id, "amount": -50.0, "cmc_behavior": "fixed", "cmc_cost_element_id": self.natures["moulds"].id},
            ]
        self.env["account.analytic.line"].create(vals_list)
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(products, self.alfa, "product")
        self.env["cmc.measure.quantity"].create([
            {"driver_id": self.machine_hours.id, "company_id": self.alfa.id, "date": date(2026, month, 1), "quantity": 1.0, "note": "meter", "cost_object_id": obj.id}
            for obj in objects])
        return self._alfa_run(compute=False, date_from=date(2026, month, 1), date_to=date(2026, month, 28))

    def _queries(self, call):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        call()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def test_queries_do_not_grow_with_the_products(self):
        # RF-DC-005: 60 products cost the queries of 4, to compute and to read
        self._alfa_energy({})
        warm, small, big = self._month(2, 2), self._month(3, 4), self._month(4, 60)
        warm.action_compute()
        self._alfa_statement(warm, group_by="product_family").mapped("cmc_reclass_json")
        budget = self._queries(small.action_compute) + QUERY_TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        self._assert_totals(big, revenue_total=60000, input_total=39100, specific_total=3000, result=20900)
        small_statement, big_statement = (self._alfa_statement(run, group_by="product_family") for run in (small, big))
        budget = self._queries(lambda: small_statement.cmc_reclass_json) + QUERY_TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            payload = big_statement.cmc_reclass_json
        self.assertEqual(len(payload["columns"]), 61)
