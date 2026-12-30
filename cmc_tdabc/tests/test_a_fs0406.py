"""FS-0406 - Time-Driven ABC inside a model version: cost per minute of the practical capacity, time equations, cost per document, hybrid model.

CONTRACT: see a_common. Readings of the spec fixed here:
- The cents of the documents are spread (largest remainder) instead of squared on the largest document: with 8,000 picks at 7.58 the difference is 37.68, more
  than any document is worth (AC-14 taken to the letter gives a document of -30.10).
- Above the practical capacity the documents keep the standard rate, as the spec says: what they carry above the supplied cost is a favourable
  ``volume_variance`` (DL-393), so the run still conserves.
- A document whose path leads to no cost object uses the capacity: its cost is ``unallocated`` and the run says how many documents.
"""

from datetime import date
from pathlib import Path

import polib
from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules import Manifest
from odoo.tests.common import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.tests.day_common import CompanyDayMixin

from .a_common import CAPACITY, COST, EQUATION, GROUP, JAN_DAY, JAN_FROM, JAN_TO, RATE, SHARE, TERM, TimeCase

MSG_FIELD = "The condition uses an information that the document %s does not have."
MSG_NEGATIVE = "The minutes of a term cannot be negative."
MSG_NO_TIME = "The equation produces no time: add a base time or a term."
MSG_CAPACITY = "The practical capacity of the group %s is missing."
MSG_OVER = "The group %(name)s used %(used)s minutes out of %(practical)s (%(percent)s%%): review the practical capacity or the times."
MSG_LOCKED = "Equation used in confirmed runs: create a new version."
MSG_MODEL_USED = "Model used by confirmed runs: create a new version."
MSG_NO_RESOURCE = "These resource groups have no resource: %s"
GAP = "unused capacity or untracked activity"
ITALIAN = {
    MSG_FIELD: "La condizione usa un'informazione che il documento %s non ha.",
    MSG_NEGATIVE: "I minuti di un termine non possono essere negativi.",
    MSG_NO_TIME: "L'equazione non produce tempo: aggiungi un tempo base o un termine.",
    MSG_CAPACITY: "Manca la capacità pratica del gruppo %s.",
    MSG_OVER: "Il gruppo %(name)s ha usato %(used)s minuti su %(practical)s (%(percent)s%%): rivedi la capacità pratica o i tempi.",
    MSG_LOCKED: "Equazione usata in elaborazioni confermate: crea una nuova versione.",
    GAP: "capacità inutilizzata o attività non tracciata",
}


class Fs0406Case(TimeCase):
    @classmethod
    def _t_build(cls):
        cls.pick = cls._t_activity("Pick", "T-PICK")
        cls.pack = cls._t_activity("Special packing", "T-PACK")
        cls.air = cls._t_activity("Ship by air", "T-AIR")

    def _month(self, picks=8000):
        """The month of AC-06 told by pieces: ``picks`` picks of 15 minutes, 2,000 packings of 10, 1,000 air shipments of 5."""
        for activity, minutes, volume in ((self.pick, 15, picks), (self.pack, 10, 2000), (self.air, 5, 1000)):
            self._t_equation(activity, terms=[self._t_quantity(minutes)])
            self._t_jobs(activity.name, count=2, quantity=volume / 2)


@tagged("post_install", "-at_install")
class TestFs0406Module(TransactionCase):
    def test_module_depends_on_cmc_abc(self):
        # DL-367: the equations work inside the ABC run
        self.assertIn("cmc_abc", Manifest.for_addon("cmc_tdabc")["depends"])


@tagged("post_install", "-at_install")
class TestFs0406Group(Fs0406Case):
    # ---- US-01: cost per minute ----------------------------------------------

    def test_ac01_cost_per_minute(self):
        # FS-0406 AC-01: 20 people x 10,560 minutes x 75 %, 80,000 a month
        self.assertAlmostEqual(self.group.practical_minutes, 158400.0, places=2)
        self.assertAlmostEqual(self.group.rate, 0.505051, places=6)
        self.assertAlmostEqual(self.group.hourly_rate, 30.30, places=2)
        self.assertEqual(self.group.company_id, self.company_a)

    def test_ac02_default_practical_percent(self):
        # FS-0406 AC-02: nobody typed the percent: the 80 % of the company; Turney's 75 only changes a parameter
        group = self._t_group("Office", self.env["cmc.abc.resource"], unit_count=20, theoretical_minutes=10560)
        self.assertAlmostEqual(group.practical_percent, 80.0, places=2)
        self.assertAlmostEqual(group.practical_minutes, 168960.0, places=2)
        self.company_a.cmc_practical_capacity_percent = 75
        other = self._t_group("Office 2", self.env["cmc.abc.resource"], unit_count=20, theoretical_minutes=10560)
        self.assertAlmostEqual(other.practical_minutes, 158400.0, places=2)
        self.assertAlmostEqual(group.practical_minutes, 168960.0, places=2, msg="a group already there keeps its own")

    def test_theoretical_minutes_from_the_calendar(self):
        # FS-0406 par. 5.1: the working calendar over the validity: 2027 and 2028 have 521 working days: 521 x 480 / 24 months
        calendar = self.env["resource.calendar"].create({"name": "Office 40 h", "company_id": self.company_a.id, "tz": "UTC"})
        group = self._t_group("Office", self.env["cmc.abc.resource"], unit_count=1, calendar_id=calendar.id)
        self.assertAlmostEqual(group.theoretical_minutes, 521 * 480 / 24, places=1)
        group.theoretical_minutes = 10000
        self.assertAlmostEqual(group.theoretical_minutes, 10000.0, places=2, msg="a proposal: the Controller can type his own")

    def test_units_from_the_headcount(self):
        # FS-0406 par. 5.1: the people come from the resources, the Controller can correct them
        center = self._a_center("Office")
        resource = self._t_resource("Office people", "F204OF", center, headcount=7)
        group = self._t_group("Office", resource, theoretical_minutes=10000)
        self.assertAlmostEqual(group.unit_count, 7.0, places=2)
        group.unit_count = 6
        self.assertAlmostEqual(group.practical_minutes, 48000.0, places=2)

    def test_impossible_capacity_is_refused(self):
        # FS-0406 par. 5.1: a percent is between 0 and 100, people and minutes are not negative
        for vals in ({"practical_percent": 120}, {"practical_percent": -1}, {"unit_count": -1}, {"theoretical_minutes": -1}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self._t_group("Wrong", self.env["cmc.abc.resource"], **vals)

    def test_group_needs_an_owner(self):
        # FS-0406 par. 5.1: the unused capacity always has somebody who answers for it
        self.assertTrue(self.env[GROUP]._fields["responsibility_id"].required)
        self.assertTrue(self.env[GROUP]._fields["model_id"].required, "DL-366")

    def test_resource_of_another_version_is_refused(self):
        # plan contract: the content of a version points inside the version
        with self.assertRaises(UserError):
            self._t_group("Wrong", self.content.res_press)

    # ---- US-02: equations -------------------------------------------------------

    def test_ac10_condition_on_a_missing_information(self):
        # FS-0406 AC-10: gross weight on a purchase order: refused when it is written, with the name of the document
        self._need("purchase.order")
        label = dict(self.env[EQUATION]._cmc_document_models())["purchase.order"]
        order = {"document_model": "purchase.order", "document_domain": "[]", "date_field": "date_approve"}
        for domain in ("[('shipping_weight', '>', 30)]", "[('partner_id.no_such_field', '=', 1)]", "[('order_line', 'any', [('no_such_field', '=', 1)])]"):
            with self.subTest(domain=domain), self._a_refused(MSG_FIELD % label):
                self._t_equation(self.pick, 1, [self._t_condition(3, domain)], **order)
        equation = self._t_equation(self.pick, 1, **order)
        with self._a_refused(MSG_FIELD % label):
            self.env(user=self.controller)[TERM].create({"equation_id": equation.id, **self._t_condition(3, "[('shipping_weight', '>', 30)]")})

    def test_ac10_quantity_on_a_missing_information(self):
        # FS-0406 par. 7.2: the same for the quantity of a term, and for one that is not a number
        for path in ("no_such_field", "partner_id.no_such_field", "name"):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                self._t_equation(self.pick, 1, [self._t_quantity(1, path)])

    def test_ac10_restricted_information_is_refused(self):
        # DL-368: the evaluation reads with sudo: a condition must not answer what the Controller may not ask
        if "employee_id" not in self.env["account.analytic.line"]._fields:
            self.skipTest("hr_timesheet is not installed")
        for domain in ("[('employee_id.private_phone', '!=', False)]", "[('employee_id', 'any', [('private_phone', '!=', False)])]"):
            with self.subTest(domain=domain), self.assertRaises(ValidationError):
                self._t_equation(self.pick, 1, [self._t_condition(3, domain)])

    def test_ac10_condition_is_a_literal(self):
        # DL-368: a condition is data: nothing in it is run
        for domain in ("__import__('os').getcwd()", "name = 'Pick'", "[('name', '=', 'Pick'"):
            with self.subTest(domain=domain), self.assertRaises(ValidationError):
                self._t_equation(self.pick, 1, [self._t_condition(3, domain)])

    def test_ac11_negative_minutes(self):
        # FS-0406 AC-11: -2 minutes on a term, at creation and later; the same for the base time
        for term in (self._t_condition(-2, "[]"), self._t_quantity(-2)):
            with self.subTest(term=term["kind"]), self._a_refused(MSG_NEGATIVE):
                self._t_equation(self.pick, 5, [term])
        equation = self._t_equation(self.pick, 5, [self._t_quantity(2)])
        with self._a_refused(MSG_NEGATIVE):
            equation.term_ids.minutes = -2
        with self.assertRaises(ValidationError):
            equation.base_minutes = -1

    def test_equation_without_time(self):
        # FS-0406 par. 7.2: no base time and no term, or terms of zero minutes: refused, also when the last term goes away
        for terms in ([], [self._t_quantity(0)]):
            with self.subTest(terms=terms), self._a_refused(MSG_NO_TIME):
                self._t_equation(self.pick, 0, terms)
        equation = self._t_equation(self.pick, 0, [self._t_quantity(2)])
        with self._a_refused(MSG_NO_TIME):
            equation.term_ids.unlink()

    def test_equation_group_and_activity_of_one_version(self):
        # plan contract: an equation joins an activity and a group of the same version
        with self.assertRaises(UserError):
            self._t_equation(self.content.setup, 5)

    def test_two_equations_for_the_same_document(self):
        # FS-0406 par. 5.2: two valid equations of an activity on one type of document would time it twice; another period is another version
        self._t_equation(self.pick, 5, date_to=date(2027, 6, 30))
        with self.assertRaises(ValidationError):
            self._t_equation(self.pick, 6, date_from=date(2027, 6, 1))
        self.assertTrue(self._t_equation(self.pick, 6, date_from=date(2027, 7, 1)))

    def test_origin_of_the_times(self):
        # FS-0406 par. 5.2: every time says where it comes from, when and who gave it
        with freeze_time("2027-01-15 10:00:00"):
            equation = self._t_equation(self.pick, 5, [self._t_quantity(1.5)])
        self.assertRecordValues(equation, [{
            "version": 1, "base_source": "estimate", "base_source_date": JAN_DAY, "base_source_user_id": self.controller.id,
            "date_from": False, "date_to": False, "model_id": self.model.id, "company_id": self.company_a.id,
        }])
        self.assertRecordValues(equation.term_ids, [{"source": "estimate", "source_date": JAN_DAY, "source_user_id": self.controller.id}])

    def test_document_types_of_the_equations(self):
        # FS-0406 par. 5.2 / DL-368: tasks, tickets and opportunities are times to measure too; users and settings are not
        Equation = self.env[EQUATION]
        types = {model for model, _label in Equation._cmc_document_models()}
        shared = {model for model, _label in self.env["cmc.abc.document.mixin"]._cmc_document_models()}
        self.assertEqual(types - shared, {model for model in ("project.task", "helpdesk.ticket", "crm.lead") if model in self.env})
        self.assertFalse(shared - types)
        for model in ("res.users", "hr.employee"):
            with self.subTest(model=model), self.assertRaises(ValidationError):
                self._t_equation(self.pick, 1, document_model=model, document_domain="[]", date_field="create_date")

    def test_example_equation(self):
        # FS-0406 par. 6: the example "Fulfil the order" arrives archived with the sample dictionary: 5 + 1.5 a row + 8.5 + 3; loaded once
        self._need("stock.picking")
        model = self._a_model("Sample", year=2030)
        for _i in range(2):
            model.with_user(self.controller).action_cmc_load_sample()
        equation = self.env[EQUATION].with_context(active_test=False).search([("model_id", "=", model.id)])
        self.assertRecordValues(equation, [{"active": False, "document_model": "stock.picking", "base_minutes": 5.0}])
        self.assertEqual(sorted(equation.term_ids.mapped("minutes")), [1.5, 3.0, 8.5])

    # ---- US-02: evaluation of a document ----------------------------------------

    def _dangerous(self):
        """(dangerous and oversize product, plain product) and the two conditions of a pick."""
        dangerous = self.env["product.category"].create({"name": "Dangerous goods"})
        both = self.env["product.product"].create({"name": "Acid drum", "categ_id": dangerous.id, "volume": 3.0})
        plain = self.env["product.product"].create({"name": "Book"})
        return both, plain, [
            self._t_condition(8.5, "[('product_id.categ_id', 'child_of', %s)]" % dangerous.id, "dangerous"),
            self._t_condition(10, "[('product_id.volume', '>', 2)]", "oversize"),
        ]

    def test_ac03_all_the_conditions(self):
        # FS-0406 AC-03: 0.5 + 8.5 + 10 = 19 minutes, 9.60
        both, _plain, terms = self._dangerous()
        equation = self._t_equation(self.pick, 0.5, terms)
        result = equation.with_user(self.analyst)._cmc_try(self._t_jobs("Pick", product_id=both.id))
        self.assertAlmostEqual(result["minutes"], 19.0, places=2)
        self.assertAlmostEqual(result["cost"], 9.60, places=2)

    def test_ac04_no_condition(self):
        # FS-0406 AC-04: the plain product takes the base time: 0.5 minutes, 0.25
        _both, plain, terms = self._dangerous()
        equation = self._t_equation(self.pick, 0.5, terms)
        result = equation.with_user(self.analyst)._cmc_try(self._t_jobs("Pick", product_id=plain.id))
        self.assertAlmostEqual(result["minutes"], 0.5, places=2)
        self.assertAlmostEqual(result["cost"], 0.25, places=2)
        self.assertEqual([term["minutes"] for term in result["terms"]], [0.5], "only what gave time is listed")

    def test_ac05_cost_of_a_delivery(self):
        # FS-0406 AC-05: 5 + 1.5 x 4 rows + 8.5 dangerous + 3 abroad = 22.5 minutes, 11.36, and the terms are there to read
        self._need("stock.picking")
        dangerous, plain, _terms = self._dangerous()
        german = self.env["res.partner"].create({"name": "C08", "country_id": self.env.ref("base.de").id})
        italian = self.env["res.partner"].create({"name": "C09", "country_id": self.env.ref("base.it").id})
        fulfil = self._t_activity("Fulfil the order", "T-ORD")
        equation = self._t_equation(
            fulfil, 5, [
                self._t_quantity(1.5, "move_ids", "rows"),
                self._t_condition(8.5, "[('move_ids.product_id.categ_id', 'child_of', %s)]" % dangerous.categ_id.id, "dangerous"),
                self._t_condition(3, "[('partner_id.country_id.code', '!=', 'IT')]", "abroad"),
            ], document_model="stock.picking", document_domain="[('state', '=', 'done'), ('picking_type_code', '=', 'outgoing')]", date_field="date_done",
        )
        books = self.env["product.product"].create([{"name": "Book %s" % i} for i in range(3)])
        delivery = self._t_deliveries(german, [dangerous, *books])
        self._t_deliveries(italian, [plain], done=False)
        near = self._t_deliveries(italian, [plain], when="2027-02-10 10:00:00")
        row = self._t_run().time_cost_ids
        self.assertRecordValues(row, [{
            "document_model": "stock.picking", "document_id": delivery.id, "document_name": delivery.name, "date": JAN_DAY, "minutes": 22.5, "cost": 11.36,
            "equation_id": equation.id, "equation_version": 1, "group_id": self.group.id,
        }])
        self.assertEqual(row.terms[0]["minutes"], 5.0)
        self.assertEqual([(term["name"], term["minutes"]) for term in row.terms[1:]], [("rows", 6.0), ("dangerous", 8.5), ("abroad", 3.0)])
        self.assertEqual((row.cost_object_id.res_model, row.cost_object_id.res_id), ("res.partner", german.id))
        self.assertAlmostEqual(equation._cmc_try(near)["minutes"], 6.5, places=2, msg="one row, at home")

    def test_characteristic_term(self):
        # DL-367: the characteristics of the stand-alone TDABC keep working in an equation: minutes x value on the product or the partner
        weight = self.env["cmc.tdabc.characteristic"].create({"name": "Weight", "code": "F204W", "ttype": "number", "company_id": self.company_a.id})
        self.customer_a.tdabc_char_value_ids = [Command.create({"characteristic_id": weight.id, "value": 3, "company_id": self.company_a.id})]
        term = {"name": "weight", "kind": "characteristic", "minutes": 2, "characteristic_id": weight.id}
        equation = self._t_equation(self.pick, 0.5, [term])
        heavy, plain = self._t_jobs("Pick"), self._t_jobs("Pick", partner=self.customer_b)
        result = equation._cmc_evaluate(heavy | plain)
        self.assertAlmostEqual(result[heavy.id]["minutes"], 6.5, places=2)
        self.assertAlmostEqual(result[plain.id]["minutes"], 0.5, places=2)


@tagged("post_install", "-at_install")
class TestFs0406Run(CompanyDayMixin, Fs0406Case):
    # ---- US-03: documents and their costs -----------------------------------------

    def test_document_after_midnight_is_of_the_month_of_the_company(self):
        # DL-547: delivered at 00:30 of 1 February in Italy: timed in February, with that day
        self._need("stock.picking")
        self._set_company_zone(self.company_a)
        self._t_equation(
            self._t_activity("Ship by night", "T-NIGHT"), 5, document_model="stock.picking", object_path="partner_id",
            document_domain="[('state', '=', 'done'), ('picking_type_code', '=', 'outgoing')]", date_field="date_done")
        self._t_deliveries(self.customer_a, [self.p1], when="2027-01-31 23:30:00")
        self.assertFalse(self._t_run().time_cost_ids)
        for env in self._callers(self.analyst):
            run = env["cmc.abc.run"].create(self._t_run_vals(date(2027, 2, 1), date(2027, 2, 28)))
            run.action_compute()
            self.assertEqual(run.time_cost_ids.mapped("date"), [date(2027, 2, 1)])

    def test_ac09_cost_per_order_of_two_customers(self):
        # FS-0406 AC-09: A only picks (15 minutes, 7.58); B is dangerous, packed and flown (30 minutes, 15.15)
        order_a = self._t_jobs("Order A", unit_amount=0)
        order_b = self._t_jobs("Order B", partner=self.customer_b, unit_amount=0)
        for activity, minutes, names in ((self.pick, 15, ("Order A", "Order B")), (self.pack, 10, ("Order B",)), (self.air, 5, ("Order B",))):
            self._t_equation(activity, minutes, document_domain="[('name', 'in', %s)]" % list(names))
        run = self._t_run()
        self.assertEqual(len(run.time_cost_ids), 4)
        for order, customer, minutes, cost in ((order_a, self.obj_a, 15.0, 7.58), (order_b, self.obj_b, 30.0, 15.15)):
            rows = run.time_cost_ids.filtered(lambda row, order=order: row.document_id == order.id)
            self.assertAlmostEqual(sum(rows.mapped("minutes")), minutes, places=2)
            self.assertAlmostEqual(sum(rows.mapped("cost")), cost, delta=0.0101)
            self.assertAlmostEqual(self._e_result(run, customer).amount, sum(rows.mapped("cost")), places=2)
            self.assertEqual(rows.cost_object_id, customer)
        self.assertAlmostEqual(sum(run.time_cost_ids.mapped("cost")), 22.73, places=2)
        self._t_assert_conserved(run, 80000.0)

    def test_document_shared_by_its_rows(self):
        # FS-0406 par. 5.3 with the path rule of FS-0403: an order of three rows of P1 and one of P2: the time follows the rows
        self._need("sale.order")
        self._t_warehouse()
        with freeze_time("2027-01-15 10:00:00"):
            order = self.env["sale.order"].with_company(self.company_a).create({
                "partner_id": self.customer_a.id, "company_id": self.company_a.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1}) for product in (self.p1, self.p1, self.p1, self.p2)],
            })
            order.action_confirm()
        self._t_equation(self.pick, 20, document_model="sale.order", document_domain="[('state', '=', 'sale')]", date_field="date_order",
                         object_path="order_line.product_id")
        run = self._t_run()
        self.assertEqual({row.cost_object_id: row.minutes for row in run.time_cost_ids}, {self.obj_p1: 15.0, self.obj_p2: 5.0})
        self.assertAlmostEqual(self._e_result(run, self.obj_p1).amount, 7.58, delta=0.0101)
        self._t_assert_conserved(run, 80000.0)

    def test_document_without_a_cost_object(self):
        # invariant 1: the work was done: the time is used, the cost is reported as unallocated and never spread on the others
        self._t_equation(self.pick, 15)
        self._t_jobs("Pick")
        self._t_jobs("Pick", partner=self.env["res.partner"], count=2)
        run = self._t_run()
        self.assertAlmostEqual(self._t_capacity(run).used_minutes, 45.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.obj_a).amount, 15 * RATE, delta=0.0101)
        self.assertAlmostEqual(run.unallocated_amount, 30 * RATE, delta=0.0101)
        self.assertIn("2", run.compute_warning)
        self._t_assert_conserved(run, 80000.0)

    def test_open_the_document_of_a_cost(self):
        # FS-0406 par. 8.6: every cost opens its document, for who may read it: the Analyst sees the figure, not the order
        self._need("sale.order")
        self._t_warehouse()
        with freeze_time("2027-01-15 10:00:00"):
            order = self.env["sale.order"].with_company(self.company_a).create({
                "partner_id": self.customer_a.id, "company_id": self.company_a.id, "order_line": [Command.create({"product_id": self.p1.id})]})
        self._t_equation(self.pick, 15, document_model="sale.order", document_domain="[]", date_field="date_order")
        row = self._t_run().time_cost_ids
        self.assertFalse(self.env["sale.order"].with_user(self.analyst).has_access("read"))
        self.assertAlmostEqual(row.with_user(self.analyst).minutes, 15.0, places=2)
        with self.assertRaises(AccessError):
            row.with_user(self.analyst).action_cmc_open_document()
        seller = self._a_user("f204_seller", "cmc_base.group_cmc_user,sales_team.group_sale_salesman_all_leads")
        action = row.with_user(seller).action_cmc_open_document()
        self.assertEqual((action["res_model"], action["res_id"]), ("sale.order", order.id))

    def test_validity_follows_the_document(self):
        # FS-0406 par. 5.2: a run over two versions times each document with the version of its own day
        equation = self._t_equation(self.pick, 15)
        equation.with_user(self.controller).action_cmc_new_version(date(2027, 2, 1))
        new = self.env[EQUATION].search([("previous_id", "=", equation.id)])
        new.base_minutes = 10
        self.assertRecordValues(equation, [{"date_to": JAN_TO, "version": 1}])
        self.assertRecordValues(new, [{"date_from": date(2027, 2, 1), "date_to": False, "version": 2, "activity_id": self.pick.id}])
        self._t_jobs("Pick")
        self._t_jobs("Pick", day=date(2027, 2, 15))
        self._a_cost(self.warehouse, 80000, day=date(2027, 2, 15))
        run = self._t_run(date_to=date(2027, 2, 28))
        self.assertEqual([(row.minutes, row.equation_version) for row in run.time_cost_ids.sorted("date")], [(15.0, 1), (10.0, 2)])
        self.assertAlmostEqual(self._t_capacity(run).practical_minutes, 316800.0, places=2, msg="two months of capacity")
        self._t_assert_conserved(run, 160000.0)

    # ---- US-04: capacity ------------------------------------------------------------

    def test_ac06_used_and_unused(self):
        # FS-0406 AC-06: 145,000 minutes used for 73,232.32, 13,400 unused for 6,767.68, 91.54 %, 80,000 in all; by activity as in par. 8.2
        self._month()
        run = self._t_run()
        row = self._t_capacity(run)
        self.assertRecordValues(row, [{
            "supplied_cost": 80000.0, "practical_minutes": 158400.0, "used_minutes": 145000.0, "used_cost": 73232.32, "unused_minutes": 13400.0,
            "unused_cost": 6767.68, "over_minutes": 0.0, "share_cost": 0.0, "difference": 0.0,
        }])
        self.assertAlmostEqual(row.utilization_rate, 91.54, places=2)
        for activity, cost in ((self.pick, 60606.06), (self.pack, 10101.01), (self.air, 2525.25)):
            self.assertAlmostEqual(self._e_row(run, activity).total_cost, cost, places=2, msg=activity.name)
        self.assertAlmostEqual(self._e_result(run, self.obj_a).amount, 73232.32, places=2)
        self.assertRecordValues(run, [{"unused_capacity_cost": 6767.68, "spending_variance": 0.0, "volume_variance": 0.0, "compute_warning": False}])
        self._t_assert_conserved(run, 80000.0)

    def test_ac07_direction_reads_the_capacity(self):
        # FS-0406 AC-07: "Capacity Usage": 18.31 people used and 1.69 not, on the account of Logistics
        self._month()
        run = self._t_run()
        action = self.env["ir.actions.act_window"].with_user(self.direction)._for_xml_id("cmc_tdabc.action_cmc_time_capacity")
        self.assertEqual(action["res_model"], CAPACITY)
        row = self.env(user=self.direction)[CAPACITY].search(safe_eval(action["domain"] or "[]") + [("run_id", "=", run.id)])
        self.assertAlmostEqual(row.used_fte, 18.31, places=2)
        self.assertAlmostEqual(row.unused_fte, 1.69, places=2)
        self.assertEqual(row.responsibility_id, self.logistics)

    def test_ac08_over_the_practical_capacity(self):
        # FS-0406 AC-08: 9,000 picks: the run goes through, warns, shows no unused capacity and 1,600 minutes of over-use; the rate stays the standard one
        self._month(picks=9000)
        run = self._t_run()
        message = MSG_OVER % {"name": "Warehouse people", "used": "160,000", "practical": "158,400", "percent": "101.01"}
        self.assertIn(message, run.compute_warning)
        self.assertRecordValues(self._t_capacity(run), [{"unused_minutes": 0.0, "unused_cost": 0.0, "over_minutes": 1600.0, "used_minutes": 160000.0}])
        self.assertAlmostEqual(self._t_capacity(run).utilization_rate, 101.01, places=2)
        self.assertAlmostEqual(self._e_result(run, self.obj_a).amount, 160000 * RATE, places=2)
        self.assertAlmostEqual(run.volume_variance, 808.08, places=2)
        self._t_assert_conserved(run, 80000.0)

    def test_actual_cost_differs_from_the_standard(self):
        # FS-0406 par. 15 (proposal taken): the rate is the standard one, what was spent more is a variance and reaches nobody
        self._a_cost(self.warehouse, 2000)
        self._month()
        run = self._t_run()
        self.assertAlmostEqual(self._t_capacity(run).rate, RATE, places=6)
        self.assertAlmostEqual(self._t_capacity(run).unused_cost, 6767.68, places=2)
        self.assertAlmostEqual(run.spending_variance, -2000.0, places=2)
        self._t_assert_conserved(run, 82000.0)

    def test_group_without_a_standard_cost(self):
        # FS-0406 par. 5.1: no standard: the actual cost of the resources in the period makes the rate
        self.group.standard_cost = 0
        self._a_cost(self.warehouse, 79200)  # 159,200 in the ledger
        self._month()
        run = self._t_run()
        self.assertAlmostEqual(self._t_capacity(run).supplied_cost, 159200.0, places=2)
        self.assertAlmostEqual(self._t_capacity(run).rate, 159200 / 158400, places=6)
        self.assertAlmostEqual(run.spending_variance, 0.0, places=2)
        self._t_assert_conserved(run, 159200.0)

    def test_run_of_a_quarter(self):
        # FS-0406 par. 5.1: capacity and standard are monthly: a quarter takes them three times
        for month in (2, 3):
            self._a_cost(self.warehouse, 80000, day=date(2027, month, 15))
        self._month()
        run = self._t_run(date_to=date(2027, 3, 31))
        self.assertRecordValues(self._t_capacity(run), [{"supplied_cost": 240000.0, "practical_minutes": 475200.0, "used_cost": 73232.32}])
        self.assertAlmostEqual(self._t_capacity(run).used_fte + self._t_capacity(run).unused_fte, 20.0, places=2)
        self._t_assert_conserved(run, 240000.0)

    def test_month_without_documents(self):
        # FS-0406 par. 7: nothing done: the whole month of the group is unused capacity
        self._t_equation(self.pick, 15)
        run = self._t_run()
        self.assertRecordValues(self._t_capacity(run), [{"used_cost": 0.0, "unused_cost": 80000.0, "unused_fte": 20.0, "utilization_rate": 0.0}])
        self._t_assert_conserved(run, 80000.0)

    def test_group_without_practical_capacity_blocks(self):
        # FS-0406 par. 7.2: no minutes, no rate: the Analyst reads which group
        self.group.theoretical_minutes = 0
        self._t_equation(self.pick, 15)
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals())
        with self._a_refused(MSG_CAPACITY % "Warehouse people"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    # ---- US-05: hybrid model ------------------------------------------------------------

    def _inventory(self, **vals):
        activity = self._t_activity("Take the inventory", "T-INV", **{"level": "facility", **vals})
        self.env(user=self.controller)[SHARE].create({"group_id": self.group.id, "activity_id": activity.id, "percent": 5})
        return activity

    def test_ac12_hybrid_group(self):
        # FS-0406 AC-12: the inventory at 5 % (7,920 minutes, 4,000.00) next to the equations: 2,767.68 stay unused
        inventory = self._inventory()
        self._month()
        run = self._t_run()
        self.assertRecordValues(self._t_capacity(run), [{
            "share_minutes": 7920.0, "share_cost": 4000.0, "equation_minutes": 145000.0, "equation_cost": 73232.32, "unused_minutes": 5480.0,
            "unused_cost": 2767.68, "used_cost": 77232.32, "supplied_cost": 80000.0,
        }])
        self.assertAlmostEqual(self._e_row(run, inventory).total_cost, 4000.0, places=2)
        self.assertAlmostEqual(run.sustaining_cost, 4000.0, places=2)
        self._t_assert_conserved(run, 80000.0)

    def test_ac12_share_reaches_the_objects_through_its_driver(self):
        # FS-0406 AC-12: an activity at % has its own activity driver, as in the ordinary ABC
        inventory = self._inventory(level="batch", driver=self.setups)
        self._month()
        run = self._t_run(line_ids=[self._e_edge(inventory, self.obj_p1, 3), self._e_edge(inventory, self.obj_p2, 1)])
        self.assertAlmostEqual(self._e_result(run, self.obj_p1).amount, 3000.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.obj_p2).amount, 1000.0, places=2)
        self._t_assert_conserved(run, 80000.0)

    def test_ac12_with_an_ordinary_pool(self):
        # US-05 / DL-367: in one run a department by percent and driver, another one by equations
        press = self._t_resource("Press people", "F204PR", self.press)
        setup = self._t_activity("Set up the machine", "T-SET", center=self.press, driver=self.setup_hours)
        self._month()
        run = self._t_run(
            resource_line_ids=[Command.create({"resource_id": press.id, "activity_id": setup.id, "percent": 100})],
            line_ids=[self._e_edge(setup, self.obj_p1, 30), self._e_edge(setup, self.obj_a, 30)],
        )
        self.assertAlmostEqual(self._e_result(run, self.obj_p1).amount, 30000.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.obj_a).amount, 30000.0 + 73232.32, places=2)
        self.assertEqual(run.time_capacity_ids.group_id, self.group)
        self._t_assert_conserved(run, 140000.0)

    def test_shares_above_the_whole_capacity(self):
        # FS-0406 par. 8.4: the activities at % take a part of the group: more than 100 % of it is a typing error, and so is a negative one
        self._inventory()
        for percent in (96, -1):
            with self.subTest(percent=percent), self.assertRaises(ValidationError):
                self.env[SHARE].create({"group_id": self.group.id, "activity_id": self.pick.id, "percent": percent})

    # ---- US-06: cycle time ------------------------------------------------------------------

    def test_ac13_the_gap_is_shown(self):
        # FS-0406 AC-13: booking centre: 58,066.41 explained, 1,933.59 (3.2 %) not, and 23.4375 an hour whatever happened
        center = self._a_center("Booking centre")
        self._a_cost(center, 60000)
        group = self._t_group("Booking people", self._t_resource("Booking people", "F204BK", center), unit_count=20, theoretical_minutes=128 * 60,
                              practical_percent=100, standard_cost=60000)
        for name, code, minutes, volume in (("Take a booking", "T-BOOK", 7.5, 9100), ("Answer a request", "T-REQ", 4, 20100)):
            activity = self._t_activity(name, code, center=center)
            self._t_equation(activity, terms=[self._t_quantity(minutes)], group_id=group.id)
            self._t_jobs(name, quantity=volume)
        run = self._t_run()
        row = self._t_capacity(run, group)
        self.assertRecordValues(row, [{"used_cost": 58066.41, "unused_cost": 1933.59, "gap_note": GAP}])
        self.assertAlmostEqual(row.unused_percent, 3.2, places=1)
        self.assertAlmostEqual(row.rate * 60, 23.4375, places=3)
        self.assertAlmostEqual(group.hourly_rate, 23.4375, places=4)
        self._t_assert_conserved(run, 140000.0)

    # ---- versions and locks ------------------------------------------------------------------

    def _confirmed(self):
        equation = self._t_equation(self.pick, 15, [self._t_quantity(1)])
        self._t_jobs("Pick")
        self._t_approve()
        run = self._t_run()
        run.with_user(self.controller).action_cmc_confirm()
        return equation, run

    def test_approval_does_not_ask_a_driver(self):
        # DL-374: the equation is the driver of its activity
        self._t_equation(self.pick, 15)
        (self.pack | self.air).active = False
        self._t_approve()
        self.assertEqual(self.model.state, "approved")

    def test_approval_asks_the_resources_of_the_groups(self):
        # FS-0406 par. 5.1 / DL-374: a group without resources costs nothing real: told at the approval, not at the save
        self._t_equation(self.pick, 15)
        (self.pack | self.air).active = False
        self._t_group("Empty group", self.env["cmc.abc.resource"], unit_count=1, theoretical_minutes=1, standard_cost=1)
        with self._a_refused(MSG_NO_RESOURCE % "Empty group"):
            self._t_approve()

    def test_equation_behind_a_confirmed_run_is_locked(self):
        # FS-0406 par. 11: the times of a confirmed run change in a new version only, term by term; the new version is allowed
        (self.pack | self.air).active = False
        equation, run = self._confirmed()
        term = equation.term_ids
        for change in (
            lambda: equation.with_user(self.controller).write({"base_minutes": 10}), lambda: equation.with_user(self.controller).unlink(),
            lambda: term.with_user(self.controller).write({"minutes": 2}), lambda: term.with_user(self.controller).unlink(),
            lambda: self.env(user=self.controller)[TERM].create({"equation_id": equation.id, **self._t_quantity(1)}),
        ):
            with self._a_refused(MSG_LOCKED):
                change()
        equation.with_user(self.controller).action_cmc_new_version(date(2027, 2, 1))
        new = self.env[EQUATION].search([("previous_id", "=", equation.id)])
        new.with_user(self.controller).write({"base_minutes": 10})
        self.assertEqual(new.term_ids.minutes, 1.0)
        self.assertRecordValues(run.time_cost_ids, [{"minutes": 16.0, "equation_id": equation.id, "equation_version": 1}])

    def test_new_version_cannot_reach_into_a_confirmed_run(self):
        # invariant 4: a version that starts inside a confirmed period would change what it read
        (self.pack | self.air).active = False
        equation, _run = self._confirmed()
        with self.assertRaises(UserError):
            equation.with_user(self.controller).action_cmc_new_version(date(2027, 1, 10))

    def test_group_behind_a_confirmed_run_is_locked(self):
        # invariant 4: neither the capacity nor the shares move under a confirmed run
        (self.pack | self.air).active = False
        self._confirmed()
        group = self.group.with_user(self.controller)
        for change in (lambda: group.write({"practical_percent": 80}), lambda: group.unlink(),
                       lambda: group.write({"share_ids": [Command.create({"activity_id": self.pick.id, "percent": 5})]})):
            with self._a_refused(MSG_MODEL_USED):
                change()

    def test_results_are_a_snapshot(self):
        # invariant 4: a computed run keeps rate, terms and owner whatever is changed later
        self._month()
        run = self._t_run()
        self.group.write({"practical_percent": 90, "responsibility_id": self.logistics.copy({"name": "Another owner"}).id})
        self.env[EQUATION].search([("activity_id", "=", self.pick.id)]).term_ids.minutes = 99
        self.assertRecordValues(self._t_capacity(run), [{"practical_minutes": 158400.0, "used_cost": 73232.32, "responsibility_id": self.logistics.id}])
        self.assertEqual(self._t_rows(run, self.pick)[0].minutes, 60000.0)

    def test_new_model_version_copies_groups_and_equations(self):
        # FS-0412 AC-05: the copy has its own groups, equations, terms and shares, on its own activities and resources
        inventory = self._inventory()
        self._t_equation(self.pick, 5, [self._t_quantity(1.5)])
        (self.pack | self.air).active = False
        self._t_approve()
        new = self._a_new_version(self.model)
        group = self.env[GROUP].search([("model_id", "=", new.id)])
        equation = self.env[EQUATION].search([("model_id", "=", new.id)])
        self.assertRecordValues(group, [{"name": "Warehouse people", "practical_minutes": 158400.0, "standard_cost": 80000.0, "responsibility_id": self.logistics.id}])
        self.assertEqual((group.resource_ids.model_id, group.resource_ids.code), (new, "F204WH"))
        self.assertRecordValues(group.share_ids, [{"percent": 5.0}])
        self.assertEqual(group.share_ids.activity_id.origin_id, inventory)
        self.assertRecordValues(equation, [{"group_id": group.id, "base_minutes": 5.0, "object_path": "partner_id"}])
        self.assertEqual(equation.activity_id.origin_id, self.pick)
        self.assertEqual(equation.term_ids.minutes, 1.5)
        self.assertEqual(self.group.resource_ids, self.people, "the origin keeps its own")

    def test_yearly_copy_still_times_the_documents(self):
        # FS-0412 par. 7.2: copy, move the validity, approve, compute: the times of last year serve the new one
        self._t_equation(self.pick, 15)
        (self.pack | self.air).active = False
        self._t_approve()
        new = self._a_new_version(self.model)
        new.with_user(self.controller).write({"date_from": date(2029, 1, 1), "date_to": date(2029, 12, 31)})
        new.with_user(self.controller).action_cmc_approve()
        self._t_jobs("Pick", 9000, day=date(2029, 1, 15))
        self._a_cost(self.warehouse, 80000, day=date(2029, 1, 15))
        year = {"date_from": date(2029, 1, 1), "date_to": date(2029, 1, 31)}
        run = self._t_run(model_id=new.id, **year)
        self.assertAlmostEqual(run.total_object_cost, 68181.82, places=2)
        self.assertAlmostEqual(run.unused_capacity_cost, 11818.18, places=2)
        run.with_user(self.controller).action_cmc_confirm()
        # US-02: the old version on the same month gives the same cost, says it is out of its year and stays a comparison
        old = self._t_run(**year)
        self.assertAlmostEqual(old.total_object_cost, 68181.82, places=2)
        self.assertIn("outside the validity", old.compute_warning)
        with self.assertRaisesRegex(UserError, "outside the validity"):
            old.with_user(self.controller).action_cmc_confirm()

    def test_fewer_executions_of_a_timed_activity(self):
        # FS-0410 US-04 on an activity in minutes: 8,000 picks of 15 minutes instead of 9,000, not 8,000 minutes
        self._t_equation(self.pick, 15)
        self._t_jobs("Pick", 9000)
        self._a_cost(self.warehouse, 80000)
        (self.pack | self.air).active = False
        self._t_approve()
        run = self._t_run()
        run.with_user(self.controller).action_cmc_confirm()
        simulation = self.env(user=self.analyst)["cmc.abm.simulation"].create({
            "name": "Fewer picks", "company_id": self.company_a.id, "run_id": run.id,
            "line_ids": [Command.create({"activity_id": self.pick.id, "intervention": "executions", "value": 8000})]})
        simulation.action_compute()
        self.assertAlmostEqual(simulation.used_cost_before, 68181.82, places=2)
        self.assertAlmostEqual(simulation.used_cost_after, 60606.06, places=2)

    def test_gap_between_two_versions_of_an_equation(self):
        # days without a valid version take no time: told; undoing the second version gives its days back to the first
        first = self._t_equation(self.pick, 15)
        first.with_user(self.controller).action_cmc_new_version(date(2027, 1, 10))
        second = self.env[EQUATION].search([("previous_id", "=", first.id)])
        self._t_jobs("Pick", 9000)
        self._a_cost(self.warehouse, 80000)
        self.assertNotIn("No time equation is valid", self._t_run().compute_warning or "")
        second.with_user(self.controller).date_from = date(2027, 1, 20)
        self.assertIn("No time equation is valid in a part of the period", self._t_run().compute_warning)
        second.with_user(self.controller).date_from = date(2027, 1, 10)
        second.with_user(self.controller).unlink()
        self.assertFalse(first.date_to)
        self.assertNotIn("No time equation is valid", self._t_run().compute_warning or "")

    def test_reset_deletes_the_results(self):
        # AD-001: the rows of a run live and die with its results
        self._month()
        run = self._t_run()
        with self.assertRaises(UserError):
            run.time_cost_ids[0].cost = 0
        run.action_reset_to_draft()
        self.assertFalse(run.time_cost_ids)
        self.assertFalse(run.time_capacity_ids)

    def test_run_without_groups_is_unchanged(self):
        # invariant 3: a version without groups computes as before this lot
        run = self._a_run()
        self.assertFalse(run.time_cost_ids)
        self.assertFalse(run.time_capacity_ids)
        self.assertAlmostEqual(run.total_object_cost, 67000.0, places=2)
        self._t_assert_conserved(run, 70000.0)

    # ---- who does what ---------------------------------------------------------------------------

    def test_role_only_the_controller_configures(self):
        # FS-0406 par. 3: groups and equations are the Controller's; the others read, and the Analyst computes
        equation = self._t_equation(self.pick, 5)
        for user in (self.analyst, self.direction, self.responsible):
            with self.subTest(user=user.login):
                with self.assertRaises(AccessError):
                    self._t_group("Mine", self.env["cmc.abc.resource"], user=user)
                with self.assertRaises(AccessError):
                    self._t_equation(self.pack, 5, user=user)
                with self.assertRaises(AccessError):
                    equation.with_user(user).base_minutes = 1
                with self.assertRaises(AccessError):
                    self.group.with_user(user).practical_percent = 1
        self.assertEqual(equation.with_user(self.analyst).base_minutes, 5.0)
        self.assertEqual(equation.with_user(self.direction).base_minutes, 5.0)

    def test_role_responsible_validates_his_times(self):
        # FS-0406 par. 3: Mario validates the times of Purchasing, not those of the Warehouse; a new time asks for a new validation
        mine = self._t_equation(self._t_activity("Chase suppliers", "T-CHA", center=self.purchasing), 5)
        other = self._t_equation(self.pick, 5)
        self.assertEqual(self.env(user=self.responsible)[EQUATION].search([("model_id", "=", self.model.id)]), mine)
        mine.with_user(self.responsible).action_cmc_validate()
        self.assertEqual(mine.validated_by_id, self.responsible)
        self.assertTrue(mine.validated_on)
        with self.assertRaises(AccessError):
            other.with_user(self.responsible).action_cmc_validate()
        mine.with_user(self.controller).base_minutes = 6
        self.assertFalse(mine.validated_on or mine.validated_by_id)

    def test_role_responsible_reads_his_costs(self):
        # FS-0406 par. 3: the results follow the perimeter: Purchasing yes, Warehouse no
        chase = self._t_activity("Chase suppliers", "T-CHA", center=self.purchasing)
        for activity in (chase, self.pick):
            self._t_equation(activity, 5)
            self._t_jobs(activity.name)
        run = self._t_run()
        rows = self.env(user=self.responsible)[COST].search([("run_id", "=", run.id)])
        self.assertEqual(rows.activity_id, chase)
        self.assertEqual(len(self.env(user=self.direction)[COST].search([("run_id", "=", run.id)])), 2)

    def test_other_company(self):
        # DL-368: the evaluation reads with more rights than the user: company A never times the documents of B, and B sees nothing of A
        self._t_equation(self.pick, 15)
        self._t_jobs("Pick")
        company_b = self.env["res.company"].create({"name": "CMC F2-04 B"})
        account_b = self.work.copy({"company_id": company_b.id})
        self._t_jobs("Pick", company_id=company_b.id, account_id=account_b.id)
        run = self._t_run()
        self.assertEqual(len(run.time_cost_ids), 1)
        stranger = self._a_user("f204_time_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=stranger, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        for model in (GROUP, EQUATION, COST, CAPACITY):
            self.assertFalse(env_b[model].search([]), model)

    # ---- access cost -------------------------------------------------------------------------------

    def _evaluated(self, size, month):
        """(queries of a run on ``size`` jobs of that month, its rows)."""
        partners = self.env["res.partner"].create([
            {"name": "Volume %s" % i, "country_id": self.env.ref("base.de" if i % 2 else "base.it").id} for i in range(min(size, 50))])
        products = self.env["product.product"].create([{"name": "Volume %s" % i, "volume": i} for i in range(min(size, 50))])
        self.env["cmc.cost.object"]._cmc_ensure_objects(partners, company=self.company_a, object_type="customer")
        self.env["account.analytic.line"].create([{
            "name": "Pick", "account_id": self.work.id, "company_id": self.company_a.id, "date": date(2027, month, 15), "amount": 0.0, "unit_amount": 1,
            "partner_id": partners[i % len(partners)].id, "product_id": products[i % len(products)].id,
        } for i in range(size)])
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals(
            date_from=date(2027, month, 1), date_to=fields.Date.end_of(date(2027, month, 1), "month")))
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        run.action_compute()
        self.env.flush_all()
        queries = self.cr.sql_log_count - start
        self.assertEqual(len(run.time_cost_ids), size)
        return queries

    def test_evaluation_query_count(self):
        # access cost: documents grow with use: 1,000 of them cost the queries of 20 plus the batches of their inserts, never one each
        self._t_equation(self.pick, 5, [
            self._t_quantity(1.5), self._t_condition(3, "[('partner_id.country_id.code', '!=', 'IT')]", "abroad"),
            self._t_condition(10, "[('product_id.volume', '>', 2)]", "oversize"),
        ])
        self._evaluated(1, 5)  # warm the caches of the registry
        small = self._evaluated(20, 6)
        self.assertLess(self._evaluated(1000, 7) - small, 100)

    def test_rows_of_the_documents_query_count(self):
        # access cost: a term on the rows of the document (x2many) must not read the documents one by one
        self._need("sale.order")
        self._t_warehouse()

        def cost(size, month):
            with freeze_time("2027-%02d-15 10:00:00" % month):
                orders = self.env["sale.order"].with_company(self.company_a).create([{
                    "partner_id": self.customer_a.id, "company_id": self.company_a.id,
                    "order_line": [Command.create({"product_id": self.p1.id}), Command.create({"product_id": self.p2.id})]} for _i in range(size)])
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            result = equation._cmc_evaluate(orders)
            self.assertEqual({row["minutes"] for row in result.values()}, {10.0})
            return self.cr.sql_log_count - start

        equation = self._t_equation(self.pick, 5, [
            self._t_quantity(1, "order_line", "rows"), self._t_condition(3, "[('order_line.product_id', '=', %s)]" % self.p1.id)],
            document_model="sale.order", document_domain="[]", date_field="date_order")
        cost(1, 5)
        small = cost(3, 6)
        self.assertLessEqual(cost(60, 7), small + 5)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0406 par. 11: the Italian user reads the text of the spec
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0406Volume(Fs0406Case):
    """The 11,000 documents of AC-14, one computed run for the class."""

    @classmethod
    def _t_build(cls):
        super()._t_build()
        for activity, minutes, volume in ((cls.pick, 15, 8000), (cls.pack, 10, 2000), (cls.air, 5, 1000)):
            cls._t_equation(activity, minutes)
            cls._t_jobs(activity.name, count=volume)
        cls.run_month = cls.env(user=cls.analyst)["cmc.abc.run"].create({
            "name": "TDABC run", "company_id": cls.company_a.id, "model_id": cls.model.id, "date_from": JAN_FROM, "date_to": JAN_TO})
        cls.run_month.action_compute()

    def test_ac14_the_documents_square_with_the_group(self):
        # FS-0406 AC-14: 11,000 costs + unused capacity = 80,000.00, difference 0.00, with no document more than one cent from its own time x rate
        rows = self.run_month.time_cost_ids
        self.assertEqual(len(rows), 11000)
        self.assertAlmostEqual(sum(rows.mapped("cost")), 73232.32, places=2)
        capacity = self._t_capacity(self.run_month).with_user(self.analyst)
        self.assertRecordValues(capacity, [{"unused_cost": 6767.68, "used_cost": 73232.32, "difference": 0.0}])
        self.assertLess(max(abs(row.cost - row.minutes * RATE) for row in rows), 0.0101)
        for activity, cost in ((self.pick, 60606.06), (self.pack, 10101.01), (self.air, 2525.25)):
            self.assertAlmostEqual(sum(self._t_rows(self.run_month, activity).mapped("cost")), cost, places=2, msg=activity.name)
        self._t_assert_conserved(self.run_month, 80000.0)


@tagged("post_install", "-at_install")
class TestFs0406Carry(TimeCase):
    """DL-367: the stand-alone TDABC goes into a version; its own run keeps computing the same figures."""

    CONTRACT = {**TimeCase.CONTRACT, "cmc.tdabc.carry": (
        "model_id", "activity_ids", "responsibility_id", "document_model", "document_domain", "date_field", "object_path")}

    @classmethod
    def _t_build(cls):
        cls.hazard = cls.env["cmc.tdabc.characteristic"].create({"name": "Hazard", "code": "F204HZ", "company_id": cls.company_a.id})
        cls.customer_b.tdabc_char_value_ids = [Command.create({"characteristic_id": cls.hazard.id, "company_id": cls.company_a.id})]
        cls.old_resource = cls.env["cmc.tdabc.resource"].create({
            "name": "Old warehouse", "cost": 80000, "theoretical_time": 211200, "util_factor": 75, "company_id": cls.company_a.id})
        cls.old_pick, cls.old_pack = cls.env["cmc.tdabc.activity"].create([
            {"name": "Old pick", "code": "OLDPICK", "resource_id": cls.old_resource.id, "base_time": 0.5, "company_id": cls.company_a.id,
             "term_ids": [Command.create({"characteristic_id": cls.hazard.id, "coefficient": 8.5})]},
            {"name": "Old pack", "code": "OLDPACK", "resource_id": cls.old_resource.id, "base_time": 10, "company_id": cls.company_a.id},
        ])

    def _carry(self, user=None, **vals):
        wizard = self.env(user=user or self.controller)["cmc.tdabc.carry"].create({
            "model_id": self.model.id, "responsibility_id": self.logistics.id, "document_model": "account.analytic.line", "document_domain": "[]",
            "date_field": "date", "object_path": "partner_id", **vals})
        wizard.action_cmc_carry()
        return self.env[EQUATION].search([("model_id", "=", self.model.id)]).sorted(lambda e: e.activity_id.code)

    def _old_run(self):
        run = self.env(user=self.analyst)["cmc.tdabc.run"].create({
            "name": "Old run", "company_id": self.company_a.id, "date_from": JAN_FROM, "date_to": JAN_TO,
            "line_ids": [Command.create({"activity_id": self.old_pick.id, "cost_object_type": "customer", "partner_id": self.customer_b.id, "volume": 10})]})
        run.action_compute()
        return run.result_ids.cost_absorbed

    def test_carry_into_a_version(self):
        # DL-367: resources -> groups, activities -> activities, base time and terms -> equations
        pack, pick = self._carry()
        self.assertRecordValues(pack | pick, [{"base_minutes": 10.0, "version": 1}, {"base_minutes": 0.5, "version": 1}])
        self.assertEqual((pack | pick).activity_id.mapped("code"), ["OLDPACK", "OLDPICK"])
        self.assertEqual((pack | pick).activity_id.model_id, self.model)
        self.assertEqual(len(pack.group_id | pick.group_id), 1)
        self.assertRecordValues(pick.group_id, [{
            "name": "Old warehouse", "practical_minutes": 158400.0, "standard_cost": 80000.0, "practical_percent": 75.0, "responsibility_id": self.logistics.id}])
        self.assertAlmostEqual(pick.group_id.rate, self.old_resource.rate, places=6)
        self.assertRecordValues(pick.term_ids, [{"kind": "characteristic", "characteristic_id": self.hazard.id, "minutes": 8.5}])

    def test_carried_equation_gives_the_same_time(self):
        # DL-367: 0.5 + 8.5 on the customer with the characteristic, 0.5 on the other, as the stand-alone model
        pick = self._carry(activity_ids=[Command.set(self.old_pick.ids)])
        self.assertEqual(len(pick), 1, "only the chosen activities")
        job_a, job_b = self._t_jobs("Any"), self._t_jobs("Any", partner=self.customer_b)
        result = pick._cmc_evaluate(job_a | job_b)
        for job, partner in ((job_a, self.customer_a), (job_b, self.customer_b)):
            old = self.old_pick._unit_time(self.old_pick._char_map(self.env["product.product"], partner, self.company_a))
            self.assertAlmostEqual(result[job.id]["minutes"], old, places=6)

    def test_stand_alone_run_is_untouched(self):
        # DL-367: carrying copies, it does not move
        before = self._old_run()
        self._carry()
        self.assertAlmostEqual(before, 90 * 80000 / 158400, places=2)
        self.assertAlmostEqual(self._old_run(), before, places=2)

    def test_carry_twice_does_not_double(self):
        # DL-367: what the version already has is left alone
        first = self._carry()
        first.filtered(lambda e: e.activity_id.code == "OLDPACK").base_minutes = 12
        again = self._carry()
        self.assertEqual(again, first)
        self.assertEqual(again.mapped("base_minutes"), [12.0, 0.5])

    def test_carry_is_for_the_controller_and_for_drafts(self):
        # DL-377: the Analyst does not write a model through the wizard; a version used by confirmed runs is closed
        with self.assertRaises(AccessError):
            self._carry(user=self.analyst)
        self._a_run(confirm=True)
        with self._a_refused(MSG_MODEL_USED):
            self._carry(model_id=self.approved_model.id)
