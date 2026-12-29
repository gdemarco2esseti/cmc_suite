"""Acceptance FS-0209 and FS-0210: inventory valuation and management income statement (spec 02, lot G4)."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .sheet_common import SheetCommon


class StatementCommon(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()

    def _valuation(self, run, compute=True, **vals):
        valuation = self.env["cmc.inventory.valuation"].with_user(self.users["analyst"]).create({
            "costing_run_id": run.id, "company_id": self.company.id, "name": run.name, **vals})
        if compute:
            valuation.action_compute()
        return valuation

    def _line(self, valuation, product):
        return valuation.line_ids.filtered(lambda line: line.product_id == product)

    def _statement(self, run, scheme="full", user="direction", **vals):
        action = self.env["cmc.income.statement"].with_user(self.users[user])._cmc_open(run.with_user(self.users[user]))
        statement = self.env["cmc.income.statement"].with_user(self.users[user]).browse(action["res_id"])
        statement.write({"scheme": scheme, **vals})
        return statement

    def _rows(self, statement):
        rows = {}
        for row in statement.cmc_reclass_json["rows"]:
            values = row["values"] or {}
            rows[row["label"]] = (values.get(str(self.p1.id)), values.get(str(self.p2.id)), row["total"])
        return rows


@tagged("post_install", "-at_install")
class TestInventoryValuation(StatementCommon):
    def test_levels(self):
        run = self._costing()
        for level, unit, value in (("industrial", 52.9664, 10593.28), ("prime", 24.5, 4900.0), ("variable", 28.7183, 5743.67)):
            line = self._line(self._valuation(run, valuation_level=level), self.p1)
            self.assertEqual((line.closing_quantity, round(line.unit_cost, 4), line.value), (200, unit, value))
        self.assertEqual(self._line(self._valuation(run), self.p2).value, 0)

    def test_actual_capacity(self):
        line = self._line(self._valuation(self._costing(capacity_reference="actual")), self.p1)
        self.assertEqual((round(line.unit_cost, 4), line.value), (56.0143, 11202.87))

    def test_flow(self):
        self._measure("SOLD", 100, None, self.p1)
        run = self._costing()
        opening = [(0, 0, {"product_id": self.p1.id, "quantity": 100, "value": 5100})]
        fifo = self._line(self._valuation(run, opening_ids=opening), self.p1)
        self.assertEqual((fifo.closing_quantity, fifo.value), (200, 10593.28))
        average = self._line(self._valuation(run, opening_ids=opening, flow_criterion="average"), self.p1)
        self.assertEqual((round(average.unit_cost, 4), average.value), (52.8728, 10574.55))

    def test_next_month_opens_with_the_closing(self):
        # RN-151: another level still opens with the quantities and the value of its own level
        january = self._valuation(self._costing(), valuation_level="prime")
        span = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}
        self._measure("SOLD", 50, None, self.p1, day=span["date_from"])
        closing = self.env["cmc.closing.run"].create({"name": "Feb", **span, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        self.pools["TAG"].date_to = self.pools["MON"].date_to = False
        for center, measure in ((self.tag, "MACHINE"), (self.mon, "LABOUR")):
            self._capacity(center, measure, 2000, 1600, 1500, 1400, span=span)
        february = self._valuation(self._costing(closing=closing, **span))
        line = self._line(february, self.p1)
        self.assertEqual((february.previous_id, line.opening_quantity, line.closing_quantity, line.value), (january, 200, 150, 7944.96))
        with self.assertRaises(UserError):
            january.action_reset_to_draft()

    def test_a_missing_month_is_told(self):
        # RN-151: without the period before the opening is zero, and the valuation says so
        run = self._costing()
        january = self._valuation(run, compute=False)
        self.assertFalse(january.warning_text)
        span = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}
        closing = self.env["cmc.closing.run"].create({"name": "Feb", **span, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        self.pools["TAG"].date_to = self.pools["MON"].date_to = False
        for center, measure in ((self.tag, "MACHINE"), (self.mon, "LABOUR")):
            self._capacity(center, measure, 2000, 1600, 1500, 1400, span=span)
        february = self._valuation(self._costing(closing=closing, **span))
        self.assertIn("the opening inventory is zero", february.warning_text)

    def test_standard_prime_cost_is_told(self):
        self.assertFalse(self._valuation(self._costing()).warning_text)

    def test_sold_more_than_available(self):
        self._measure("SOLD", 500, None, self.p1)
        valuation = self._valuation(self._costing())
        self.assertEqual(self._line(valuation, self.p1).closing_quantity, 0)
        self.assertIn("Check the opening inventory", valuation.warning_text)
        self.assertTrue(self._statement(valuation.costing_run_id).is_reconciled)

    def test_industrial_at_most(self):
        run = self._costing()
        for level in ("commercial", "full", "economic"):
            with self.assertRaisesRegex(ValidationError, "valued at the industrial cost at most"), self.env.cr.savepoint():
                self._valuation(run, compute=False, valuation_level=level)

    def test_rights_and_lock(self):
        run = self._costing()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env["cmc.inventory.valuation"].with_user(self.users["direction"]).create({"costing_run_id": run.id})
        valuation = self._valuation(run)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            valuation.flow_criterion = "average"
        with self.assertRaises(UserError), self.env.cr.savepoint():
            run.action_reset_to_draft()
        with self.assertRaises(AccessError):
            self.env["cmc.inventory.valuation"].with_user(self.users["tag"]).search([])


@tagged("post_install", "-at_install")
class TestIncomeStatement(StatementCommon):
    def test_full_cost_scheme(self):
        run = self._costing()
        self._valuation(run)
        rows = self._rows(self._statement(run))
        self.assertEqual(rows, {
            "Revenue": (117000.0, 155000.0, 272000.0),
            "Direct costs of the goods sold": (44100.0, 60000.0, 104100.0),
            "1st margin": (72900.0, 95000.0, 167900.0),
            "Productive centers": (51239.53, 51024.13, 102263.66),
            "2nd margin (industrial margin)": (21660.47, 43975.87, 65636.34),
            "Commercial": (9139.76, 12108.24, 21248.0),
            "Administration": (9920.01, 11551.99, 21472.0),
            "Product result": (2600.70, 20315.64, 22916.34),
            "Unused capacity": (None, None, 11323.07),
            "Operating result": (None, None, 11593.27),
            "Figurative costs": (3214.96, 3785.04, 7000.0),
            "Economic-technical result": (-614.26, 16530.60, 4593.27),
        })

    def test_margin_scheme(self):
        run = self._costing()
        self._valuation(run)
        rows = self._rows(self._statement(run, "margins"))
        self.assertEqual(
            [rows[label][2] for label in ("1st margin", "2nd margin (industrial margin)", "Unused capacity", "Commercial", "Administration", "Operating result")],
            [167900.0, 65636.34, 11323.07, 21248.0, 21472.0, 11593.27])
        self.assertEqual(rows["Commercial"][:2], (None, None))
        self.assertEqual(self.company.cmc_income_scheme, "margins")

    def test_contribution_scheme(self):
        run = self._costing()
        self._valuation(run)
        rows = self._rows(self._statement(run, "contribution"))
        self.assertEqual(
            [rows[label][2] for label in ("Contribution margin", "Operating result", "Operating result at full cost", "Fixed costs in the change of inventories")],
            [152863.67, 6743.67, 11593.27, 4849.61])

    def test_reconciliation(self):
        run = self._costing()
        self._valuation(run)
        statement = self._statement(run)
        self.assertEqual(
            [round(statement[name], 2) for name in ("period_cost", "closing_value", "opening_value", "expected_cost", "statement_cost", "rounding_difference")],
            [271000.0, 10593.28, 0.0, 260406.72, 260406.73, -0.01])
        self.assertTrue(statement.is_reconciled)
        html = self.env["ir.actions.report"].with_user(self.users["direction"])._render_qweb_html("cmc_full_costing.report_income_statement", statement.ids)[0].decode()
        self.assertIn("11.593,27", html)

    def test_cost_out_of_the_run(self):
        run = self._costing()
        self._valuation(run)
        loose = self.env["account.analytic.account"].create({"name": "Loose", "plan_id": self.plan.id, "company_id": self.company.id})
        self._mec_cost(loose, 150, "fixed")
        statement = self._statement(run)
        self.assertFalse(statement.is_reconciled)
        message = "does not reconcile with the costs of the period: difference 150.00"
        self.assertRegex(statement.reconciliation_message, message)
        with self.assertRaisesRegex(UserError, message):
            statement.action_print()
        with self.assertRaises(Exception):
            self.env["ir.actions.report"]._render_qweb_html("cmc_full_costing.report_income_statement", statement.ids)

    def test_valuation_missing(self):
        run = self._costing()
        with self.assertRaisesRegex(UserError, "Compute the inventory valuation of January 2027 before the management income statement"):
            self._statement(run)

    def test_job_costs_are_a_row(self):
        partner = self.env["res.partner"].create({"name": "Job customer"})
        job = self.env["cmc.cost.object"]._cmc_ensure_objects(partner, self.company, "customer")
        loose = self.env["account.analytic.account"].create({"name": "Job", "plan_id": self.plan.id, "company_id": self.company.id})
        self._mec_cost(loose, 700, "variable", cmc_directness="direct", cmc_cost_object_id=job.id)
        self._mec_cost(self.tag, 300, "variable", cmc_directness="direct", cmc_cost_object_id=job.id)
        run = self._costing()
        self._valuation(run)
        statement = self._statement(run)
        # the 300 on a productive center stay in its pool: only the costs of a product leave it (AD-130)
        self.assertEqual(self._rows(statement)["Jobs and other costs not on the products"][2], 700)
        self.assertTrue(statement.is_reconciled)

    def test_unused_capacity_of_a_line(self):
        line = self.env["product.category"].create({"name": "Line A"})
        self.p1.categ_id = line
        self.pools["TAG"].write({"unused_level": "product_line", "unused_categ_id": line.id})
        run = self._costing()
        self._valuation(run)
        statement = self._statement(run, column_by="category")
        row = next(row for row in statement.cmc_reclass_json["rows"] if row["label"] == "Unused capacity - Line A")
        self.assertEqual((row["values"], row["total"]), ({str(line.id): 8119.20}, 8119.20))

    def test_period_center(self):
        self.level["commercial"].center_ids = False
        self.profile.period_center_ids = self.com
        run = self._costing()
        self._valuation(run)
        statement = self._statement(run)
        rows = self._rows(statement)
        self.assertEqual((rows["Other costs of the period"][2], rows["Operating result"][2]), (21248.0, 11593.27))
        self.assertTrue(statement.is_reconciled)

    def test_compare_periods(self):
        run = self._costing()
        first = self._valuation(run)
        other = self._valuation(self._costing(capacity_reference="actual"))
        statement = self._statement(run, compare_id=other.id)
        rows = {row["label"]: row for row in statement.cmc_reclass_json["rows"]}
        self.assertEqual(statement.valuation_id, first)
        # nothing is unused at the actual capacity: the difference in the result is what the inventories carry
        self.assertAlmostEqual(rows["Operating result"]["values"]["compare"] - 11593.27, 11202.87 - 10593.28, delta=0.03)
