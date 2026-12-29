"""Acceptance FS-0206, FS-0207: cost pools, single and multiple base, reference and unused capacity (spec 02, lot G3)."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .sheet_common import SheetCommon

FEB27 = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}


@tagged("post_install", "-at_install")
class TestCostPools(SheetCommon):
    # ---- FS-0206 ----------------------------------------------------------

    def test_multiple_base(self):
        run = self._costing(capacity_reference="actual")
        self.assertEqual([round(self._row(run, center).coefficient, 4) for center in (self.tag, self.mon)], [53.8418, 19.9552])
        self.assertEqual((self._unit(run, self.p1), self._unit(run, self.p2)), (31.5143, 56.2513))
        self.assertEqual((self._sheet(run, self.p1).cost_indiretto, self._sheet(run, self.p2).cost_indiretto), (63028.65, 56251.35))
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")), 119280.0, 2)
        self.assertEqual(run.unabsorbed_cost, 0)

    def test_single_bases(self):
        run = self._costing("single", single_driver_id=self.measures["LABOUR"].id)
        self.assertEqual((round(run.capacity_ids.coefficient, 4), self._unit(run, self.p1), self._unit(run, self.p2)), (54.2182, 27.1091, 65.0618))
        run = self._costing("single_value", value_base="prime")
        self.assertEqual((round(run.capacity_ids.coefficient * 100, 4), self._unit(run, self.p1), self._unit(run, self.p2)), (109.4312, 26.8106, 65.6587))
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")), 119280.0, 2)

    def test_two_pools_in_a_center(self):
        element = self.env["cmc.cost.element"].create({"name": "Machines", "code": "SHMAC", "company_id": self.company.id})
        lines = self.env["account.analytic.line"].search([("account_id", "=", self.mon.id), ("cmc_directness", "=", "indirect"), ("cmc_behavior", "=", "fixed")])
        lines.amount += 13901.53
        self._mec_cost(self.mon, 13901.53, "fixed", cmc_cost_element_id=element.id)
        self._measure("ASSEMBLY", 200, self.mon, self.p1)
        self._measure("ASSEMBLY", 300, self.mon, self.p2)
        machines = self._pool("Assembly machines", self.mon, "ASSEMBLY", element_ids=[(6, 0, element.ids)])
        run = self._costing(capacity_reference="actual")
        rows = {row.pool_id: row for row in run.capacity_ids}
        self.assertEqual((round(rows[self.pools["MON"]].coefficient, 4), round(rows[machines].coefficient, 4)), (13.6364, 27.8031))
        for product, expected in ((self.p1, 9.5985), (self.p2, 24.7046)):
            lines = self._sheet(run, product).sheet_line_ids.filtered(lambda line: line.center_id == self.mon)
            self.assertAlmostEqual(sum(lines.mapped("unit_amount")), expected, 3)
        with self.assertRaisesRegex(ValidationError, "is already in the pool"):
            self._pool("Again", self.mon, "ASSEMBLY", element_ids=[(6, 0, element.ids)])

    def test_compare_methods(self):
        run = self._costing(single_driver_id=self.measures["LABOUR"].id)
        action = run.with_user(self.users["analyst"]).action_compare_methods()
        wizard = self.env["cmc.costing.compare"].browse(action["res_id"])
        rows = {line.product_id: line for line in wizard.line_ids}
        self.assertEqual((round(rows[self.p1].change, 2), round(rows[self.p2].change, 2)), (-13.98, 15.66))
        self.assertTrue(rows[self.p1].is_signal and rows[self.p2].is_signal)
        self.assertIn("activity-based", wizard.signal_text)
        self.company.cmc_cross_subsidy_threshold = 50
        wizard.action_compare()
        self.assertFalse(wizard.signal_text)

    def test_trend_of_the_responsible(self):
        january = self._costing(capacity_reference="actual")
        self._mec_cost(self.tag, 74000, "fixed", date=date(2027, 2, 10))
        self._measure("MACHINE", 1450, self.tag, self.p1, day=date(2027, 2, 1))
        self._measure("PRODUCED", 100, None, self.p1, day=date(2027, 2, 1))
        closing = self.env["cmc.closing.run"].create({"name": "Feb", **FEB27, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        self._costing(closing=closing, capacity_reference="actual", **FEB27)
        rows = self.env["cmc.costing.capacity"].with_user(self.users["tag"]).search([], order="date_from")
        self.assertEqual(rows.center_id, self.tag)
        self.assertEqual([round(rows[-1][name], 4) for name in ("previous_coefficient", "coefficient")], [53.8418, 51.0345])
        self.assertEqual(round(rows[-1].coefficient_change, 2), -5.21)
        with self.assertRaises(AccessError):
            self._row(january, self.mon).with_user(self.users["tag"]).read(["coefficient"])

    def test_zero_output(self):
        self.env["cmc.measure.quantity"].search([("driver_id", "=", self.measures["LABOUR"].id)]).unlink()
        with self.assertRaisesRegex(UserError, r"MON has no labour hours in January 2027: its cost \(43901.53\) cannot be charged"), self.env.cr.savepoint():
            self._costing(capacity_reference="actual")
        run = self._costing()
        self.assertEqual((self._row(run, self.mon).unabsorbed_cost, self._row(run, self.mon).absorbed_cost), (43901.53, 0.0))

    def test_missing_consumption_and_pool(self):
        p3 = self.env["product.product"].create({"name": "P3", "company_id": self.company.id})
        self.objects[p3] = self._object(p3)
        self._measure("PRODUCED", 100, None, p3)
        run = self._costing()
        self.assertIn("P3 was produced (100) but has no machine hours on TAG", run.warning_text)
        self.pools["MON"].active = False
        with self.assertRaisesRegex(UserError, "The center MON belongs to no cost pool"):
            self._costing()

    def test_draft_closing(self):
        with self.assertRaises(UserError):
            self._costing(closing=self._mec_closing(self.company, compute=False))

    def test_pool_rights_and_lock(self):
        with self.assertRaises(AccessError):
            self.pools["TAG"].with_user(self.users["analyst"]).name = "x"
        closing = self._mec_closing(self.company)
        run = self._costing(closing=closing)
        (closing | self.env["cmc.closing.run"]).with_user(self.users["controller"]).action_cmc_confirm()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        with self.assertRaisesRegex(UserError, "is used by confirmed periods"):
            self.pools["TAG"].with_user(self.users["controller"]).driver_id = self.measures["LABOUR"]

    def test_standard_and_typed_use(self):
        self.pools["TAG"].write({"consumption_source": "standard", "standard_ids": [
            (0, 0, {"product_id": self.p1.id, "quantity": 0.4}), (0, 0, {"product_id": self.p2.id, "quantity": 0.6})]})
        self.pools["MON"].consumption_source = "manual"
        run = self._costing(compute=False, capacity_reference="actual")
        run.line_ids = [
            (0, 0, {"center_id": self.mon.id, "product_id": product.id, "driver_id": self.measures["LABOUR"].id, "driver_qty": quantity})
            for product, quantity in ((self.p1, 1000), (self.p2, 1200))]
        run.action_compute()
        self.assertEqual((self._unit(run, self.p1), self._unit(run, self.p2)), (31.5143, 56.2513))

    # ---- FS-0207 ----------------------------------------------------------

    def test_practical_capacity(self):
        run = self._costing()
        self.assertRecordValues(self._row(run, self.tag) | self._row(run, self.mon), [
            {"absorbed_cost": 67259.27, "unabsorbed_cost": 8119.20, "capacity_unused": 200, "unused_level": "center"},
            {"absorbed_cost": 40697.66, "unabsorbed_cost": 3203.87, "capacity_unused": 200, "unused_level": "center"},
        ])
        tag = self._row(run, self.tag)
        self.assertEqual([round(tag[name], 4) for name in ("variable_rate", "fixed_rate", "coefficient")], [7.4464, 40.5960, 48.0423])
        self.assertEqual(round(self._row(run, self.mon).coefficient, 4), 18.4989)
        lines = {(line.result_id.product_id, line.center_id): round(line.unit_amount, 4) for line in run.result_ids.sheet_line_ids if line.center_id}
        self.assertEqual(lines, {(self.p1, self.tag): 19.2169, (self.p1, self.mon): 9.2495, (self.p2, self.tag): 28.8254, (self.p2, self.mon): 22.1987})
        rows = self.env["cmc.costing.capacity"].with_user(self.users["direction"]).search([("run_id", "=", run.id)])
        self.assertAlmostEqual(sum(rows.mapped("unabsorbed_cost")), 11323.07, 2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")), 107956.93, 2)

    def test_other_reference_capacities(self):
        closing = self._mec_closing(self.company)
        for level, rate, absorbed, unused in (
            ("theoretical", 39.9231, 55892.40, 19486.07), ("normal", 50.7487, 71048.23, 4330.24), ("actual", 53.8418, 75378.47, 0.0)):
            with self.subTest(level=level):
                row = self._row(self._costing(closing=closing, capacity_reference=level), self.tag)
                self.assertEqual((round(row.coefficient, 4), row.absorbed_cost, row.unabsorbed_cost), (rate, absorbed, unused))
        with self.assertRaisesRegex(ValidationError, "Indicate why the pool uses the normal capacity instead of the practical one"), self.env.cr.savepoint():
            self.pools["TAG"].reference_capacity = "normal"
        self.pools["TAG"].write({"reference_capacity": "normal", "capacity_rationale": "Three-year average."})
        self.assertEqual(self._row(self._costing(closing=closing), self.tag).unabsorbed_cost, 4330.24)

    def test_curve_and_estimate(self):
        action = self._row(self._costing(), self.tag).with_user(self.users["analyst"]).action_open_curve()
        wizard = self.env["cmc.costing.curve"].browse(action["res_id"])
        wizard.write({"volume_from": 1000, "volume_to": 2000, "step": 200, "estimate_volume": 1000})
        wizard.action_compute_curve()
        curve = {line.volume: round(line.unit_cost, 4) for line in wizard.line_ids}
        self.assertEqual([curve[volume] for volume in (1000, 1400, 1600, 2000)], [72.3999, 53.8418, 48.0423, 39.9231])
        self.assertIn("53841.76", wizard.estimate_warning)
        self.assertIn("72399.93", wizard.estimate_warning)

    def test_curve_of_another_center(self):
        row = self._row(self._costing(), self.mon)
        with self.assertRaises(AccessError):
            self.env["cmc.costing.curve"].with_user(self.users["tag"]).create({"capacity_id": row.id})

    def test_unused_goes_to_the_product_line(self):
        line = self.env["product.category"].create({"name": "Special profiles"})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.pools["TAG"].unused_level = "product_line"
        self.pools["TAG"].write({"unused_level": "product_line", "unused_categ_id": line.id})
        row = self._row(self._costing(), self.tag)
        self.assertEqual((row.unabsorbed_cost, row.unused_categ_id), (8119.20, line))

    def test_above_capacity(self):
        self._measure("MACHINE", 300, self.tag, self.p1, day=date(2027, 1, 2))
        run = self._costing()
        row = self._row(run, self.tag)
        self.assertEqual((row.unabsorbed_cost, row.over_absorbed_cost), (0.0, 4059.60))
        self.assertIn("TAG worked 1700 machine hours, above its practical capacity of 1600", run.warning_text)

    def test_missing_capacity(self):
        self.capacity["TAG"].unlink()
        with self.assertRaisesRegex(UserError, "The practical capacity of TAG for January 2027 is missing"):
            self._costing()

    # ---- manual cases: one center, its own figures -------------------------

    def _alone(self, fixed, variable, uses, produced=None, **capacity):
        """A company with one center, no services: {product: rate x use} of a costing."""
        company = self.env["res.company"].create({"name": "Manual", "currency_id": self.company.currency_id.id})
        self.env.user.company_ids += company
        center = self.env["account.analytic.account"].create({"name": "Dept", "code": "DEP", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": company.id})
        for amount, behavior in ((fixed, "fixed"), (variable, "variable")):
            if amount:
                self._mec_cost(center, amount, behavior)
        hours, made = self.env["cmc.cost.driver"].create([
            {"name": name, "code": "MAN%s" % name, "company_id": company.id, "measure_kind": "statistical"} for name in ("hours", "made")])
        products = self.env["product.product"].create([{"name": name, "company_id": company.id} for name in uses])
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(products, company, "product")
        for product, cost_object, quantity in zip(products, objects, uses.values(), strict=True):
            self.env["cmc.measure.quantity"].create([
                {"driver_id": driver.id, "center_id": where, "cost_object_id": cost_object.id, "quantity": value, "date": date(2027, 1, 1), "company_id": company.id, "note": "x"}
                for driver, where, value in ((hours, center.id, quantity), (made, False, (produced or {}).get(product.name, 1)))])
        self.env["cmc.cost.pool"].create({
            "name": "Dept", "center_id": center.id, "driver_id": hours.id, "company_id": company.id, "date_from": date(2027, 1, 1), "criterion": "cause_effect", "rationale": "x"})
        if capacity:
            self.env["cmc.capacity.analysis"].create({
                "center_id": center.id, "driver_id": hours.id, "company_id": company.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31), "practical_method": "manual",
                **{"capacity_%s" % level: value for level, value in capacity.items()}})
        closing = self._mec_closing(company, method="direct")

        def compute(level):
            run = self.env["cmc.costing.run"].create({
                "name": level, "date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31), "company_id": company.id, "closing_run_id": closing.id, "base": "pools",
                "prime_cost_source": "actual", "produced_measure_id": made.id, "capacity_reference": level})
            run.action_compute()
            return run
        return compute

    def test_manual_department_minutes(self):
        run = self._alone(100239.43, 0, {"A": 2400, "B": 1440, "C": 780})("actual")
        self.assertEqual(round(run.capacity_ids.coefficient, 4), 21.6968)
        costs = {result.product_id.name: result.cost_indiretto for result in run.result_ids}
        self.assertAlmostEqual(costs["A"], 52072.43, 2)
        self.assertAlmostEqual(costs["B"], 31243.46, 2)
        self.assertAlmostEqual(costs["C"], 16923.54, 2)

    def test_manual_capacities(self):
        compute = self._alone(500, 1000, {"A": 500}, theoretical=1000, practical=800, normal=600, budget=550)
        rates = [round(compute(level).capacity_ids.coefficient, 4) for level in ("theoretical", "practical", "normal", "budget", "actual")]
        self.assertEqual(rates, [2.5, 2.625, 2.8333, 2.9091, 3.0])

    def test_manual_maintenance(self):
        compute = self._alone(2400, 800, {"Z": 60, "Y": 20}, practical=120, theoretical=150)
        for level, z, y, unused in (("practical", 1800, 600, 800), ("actual", 2400, 800, 0)):
            run = compute(level)
            costs = {result.product_id.name: result.cost_indiretto for result in run.result_ids}
            self.assertEqual((costs["Z"], costs["Y"], run.unabsorbed_cost), (z, y, unused))

    def test_manual_person_rate(self):
        run = self._alone(6000, 0, {"Job": 120})("actual")
        self.assertEqual(run.capacity_ids.coefficient, 50.0)
        rate = self.env["cmc.rate"].search([("origin_model", "=", run._name), ("origin_id", "=", run.id), ("holder_id", "=", run.capacity_ids.center_id.id), ("component", "=", "total"),
                                            ("holder_model", "=", "account.analytic.account")])
        self.assertEqual(rate.value, 50.0)
