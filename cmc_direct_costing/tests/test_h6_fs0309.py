"""FS-0309 - make or buy: relevant costs only, indifference quantity, opportunity cost of the capacity set free.

Contract: ``h6_common`` §1 and §3. Component X of §7: 13 variable, 2 avoidable fixed, 3 other fixed, measured at 10,000 units,
offer 16. The differential is buy - make: +10,000 «in favour of make» of the spec reads -10,000 with the verdict «Make».
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .h3_common import APPROVED_MSG
from .h6_common import H6Case

ALWAYS_BUY = "The external price does not exceed the internal variable cost: buying is cheaper at any volume"
ALWAYS_MAKE = "Making is cheaper at any volume"


class Fs0309Case(H6Case):
    def _component(self, propose=True, extra_rows=(), **vals):
        rows = [
            {"name": "Materials", "unit_cost": 8},
            {"name": "Direct labour", "unit_cost": 1},
            {"name": "Variable production costs", "unit_cost": 4},
            {"name": "Engineer", "unit_cost": 2, "cost_behavior": "fixed", "avoidable": True},
            {"name": "Depreciation, insurance, administration", "unit_cost": 3, "cost_behavior": "fixed"},
            *extra_rows,
        ]
        vals = {"volume": 10000, "buy_price_unit": 16, "unit_cost_ids": [Command.create(row) for row in rows], **vals}
        decision = self._decision("make_or_buy", alternatives=(), center_id=False, product_id=self.products["X"].id, **vals)
        if propose:
            decision.action_propose_entries()
        return decision

    def _assert_relevant(self, decision, make, buy):
        self.assertEqual(self._current(decision).relevant_cost, make)
        self.assertEqual(self._other(decision).relevant_cost, buy)


@tagged("post_install", "-at_install")
class TestH6Fs0309Criteria(Fs0309Case):
    def test_ac01_relevant_costs(self):
        # FS-0309 AC-01: 150,000 (15.00) against 160,000 (16.00): make, by 10,000
        decision = self._computed(self._component())
        self._assert_relevant(decision, 150000.0, 160000.0)
        self.assertRecordValues(decision, [{
            "differential": -10000.0, "verdict": "current", "verdict_label": "Make", "make_unit_cost": 15.0, "buy_unit_cost": 16.0,
        }])
        self.assertEqual(self._rows(decision), [
            ("ceasing_cost", 10000.0, 0.0), ("ceasing_cost", 20000.0, 0.0), ("ceasing_cost", 40000.0, 0.0),
            ("ceasing_cost", 80000.0, 0.0), ("irrelevant", 30000.0, 30000.0), ("source_cost", 0.0, 160000.0),
        ])
        self._assert_document(decision)

    def test_ac02_totals_give_the_same_difference(self):
        # FS-0309 AC-02 / §8.2, read by the Direction: 180,000 against 190,000
        decision = self._as(self.direction, self._computed(self._component()))
        self.assertEqual((self._current(decision).total_cost, self._other(decision).total_cost), (180000.0, 190000.0))
        self.assertRecordValues(decision, [{"current_total": -180000.0, "alternative_total": -190000.0, "differential": -10000.0}])

    def test_ac03_indifference_quantity(self):
        # FS-0309 AC-03: 20,000 / (16 - 13) = 6,666.67, rounded up
        decision = self._computed(self._component())
        self.assertRecordValues(decision, [{"has_indifference": True, "indifference_qty": 6667.0, "indifference_note": False}])

    def test_ac04_half_the_quantity(self):
        # FS-0309 AC-04: at 5,000 the fixed costs stay 20,000: 85,000 against 80,000: buy
        decision = self._computed(self._component())
        decision.action_reset_to_draft()
        decision.volume = 5000
        self._computed(decision)
        self.assertEqual(decision.reference_qty, 10000.0)
        self._assert_relevant(decision, 85000.0, 80000.0)
        self.assertRecordValues(decision, [{
            "differential": 5000.0, "verdict": "alternative", "verdict_label": "Buy", "indifference_qty": 6667.0,
        }])
        self._assert_document(decision)

    def test_ac05_opportunity_cost(self):
        # FS-0309 AC-05: the capacity set free is worth 15,000: 165,000 against 160,000: buy
        decision = self._computed(self._component(opportunity_cost=15000))
        self._assert_relevant(decision, 165000.0, 160000.0)
        self.assertRecordValues(decision, [{"differential": 5000.0, "verdict": "alternative"}])
        self.assertIn(("opportunity_cost", 15000.0, 0.0), self._rows(decision))
        self._assert_document(decision)

    def test_ac06_price_below_the_variable_cost(self):
        # FS-0309 AC-06: 12 against 13: no indifference quantity, and the reason is told
        decision = self._computed(self._component(buy_price_unit=12))
        self.assertRecordValues(decision, [{"has_indifference": False, "indifference_qty": 0.0, "verdict": "alternative"}])
        self.assertIn(ALWAYS_BUY, decision.indifference_note or "")

    def test_ac07_extra_costs_of_the_purchase(self):
        # FS-0309 AC-07: transport 0.50: 165,000, make by 15,000, 20,000 / 3.50 = 5,714.29 rounded up
        decision = self._computed(self._component(extra_rows=[{"name": "Transport", "side": "buy", "unit_cost": 0.5}]))
        self._assert_relevant(decision, 150000.0, 165000.0)
        self.assertRecordValues(decision, [{"differential": -15000.0, "verdict": "current", "indifference_qty": 5715.0, "buy_unit_cost": 16.5}])
        self.assertIn(("source_cost", 0.0, 5000.0), self._rows(decision))
        self._assert_document(decision)


@tagged("post_install", "-at_install")
class TestH6Fs0309Rules(Fs0309Case):
    def test_no_avoidable_fixed_cost(self):
        # FS-0309 §7.2 and §11: fixed costs with no indication stay; Q* = 0
        decision = self._component()
        engineer = decision.unit_cost_ids.filtered(lambda row: row.name == "Engineer")
        engineer.avoidable = False
        self._computed(decision)
        self.assertRecordValues(decision, [{"indifference_qty": 0.0, "differential": -30000.0, "verdict": "current"}])
        self.assertIn(ALWAYS_MAKE, decision.indifference_note or "")

    def test_price_equal_to_the_variable_cost(self):
        # FS-0309 §7.2 «Pe <= v»: the boundary, extra costs included (12.50 + 0.50 = 13)
        for price, rows in ((13, ()), (12.5, [{"name": "Transport", "side": "buy", "unit_cost": 0.5}])):
            with self.subTest(price):
                decision = self._computed(self._component(buy_price_unit=price, extra_rows=rows))
                self.assertFalse(decision.has_indifference)
                self.assertIn(ALWAYS_BUY, decision.indifference_note or "")

    def test_whole_indifference_quantity_is_not_raised(self):
        # §11 «rounded up»: 20,000 / (15 - 13) is exactly 10,000, the noise of the floats is not one more unit
        self.assertEqual(self._computed(self._component(buy_price_unit=15)).indifference_qty, 10000.0)

    def test_verdict_and_indifference_agree_with_an_opportunity_cost(self):
        # RN-001: (20,000 + 15,000) / 3 = 11,666.67: at 10,000 units it is «Buy» on both readings
        decision = self._computed(self._component(opportunity_cost=15000))
        self.assertRecordValues(decision, [{"indifference_qty": 11667.0, "verdict": "alternative"}])

    def test_avoidability_proposed_from_the_nature(self):
        # FS-0309 §7.1 step 1: avoidable nature yes, any other (no nature included) no
        decision = self._decision("make_or_buy", alternatives=(), volume=1, product_id=self.products["X"].id, unit_cost_ids=[
            Command.create({"name": name, "unit_cost": 1, "cost_behavior": "fixed", "element_id": element and element.id})
            for name, element in (("a", self.el_technicians), ("b", self.el_supervision), ("c", False))
        ])
        self.assertEqual(decision.unit_cost_ids.sorted("name").mapped("avoidable"), [True, False, False])

    def test_cost_lines_of_the_chart(self):
        # FS-0309 US-02 / §7.1 step 3, for the Direction: 20,000 + 13 Q and 16 Q, crossing between 6,666 and 6,667
        decision = self._as(self.direction, self._computed(self._component()))
        lines = decision.cmc_cost_lines([0, 6666, 6667, 10000])
        self.assertEqual(lines[0], {"quantity": 0, "make": 20000.0, "buy": 0.0})
        self.assertEqual(lines[3], {"quantity": 10000, "make": 150000.0, "buy": 160000.0})
        self.assertGreater(lines[1]["make"], lines[1]["buy"])
        self.assertLess(lines[2]["make"], lines[2]["buy"])

    def test_quantity_beyond_the_practical_capacity(self):
        # FS-0309 §7.2: 10,000 u x 0.25 h = 2,500 h against 2,000: a warning, the figures stay
        analysis = self._capacity(2000, 1500)
        decision = self._computed(self._component(capacity_analysis_id=analysis.id, capacity_per_unit=0.25))
        self.assertIn("500", decision.capacity_warning or "")
        self.assertIn("beyond the practical capacity: add the costs of the additional capacity", decision.capacity_warning)
        self.assertEqual(decision.differential, -10000.0)
        within = self._computed(self._component(capacity_analysis_id=analysis.id, capacity_per_unit=0.2))
        self.assertFalse(within.capacity_warning)

    def test_costs_proposed_by_another_module(self):
        # FS-0309 §7.1 step 1: the standard or the full costing fills the rows, never over the typed ones
        self._hook("_cmc_component_costs", [
            {"name": "Standard materials", "unit_cost": 9.0, "cost_behavior": "variable"},
            {"name": "Standard overheads", "unit_cost": 4.0, "cost_behavior": "fixed", "element_id": self.el_technicians.id},
        ])
        empty = self._component(unit_cost_ids=[Command.create({"name": "Transport", "side": "buy", "unit_cost": 1})])
        self.assertEqual(sorted(empty.unit_cost_ids.mapped("name")), ["Standard materials", "Standard overheads", "Transport"])
        self._computed(empty)
        self._assert_relevant(empty, 130000.0, 170000.0)
        self.assertEqual(len(empty.unit_cost_ids), 3)  # the Compute proposes again and does not double them
        self.assertNotIn("Standard materials", self._component().unit_cost_ids.mapped("name"))

    def test_component_without_costs(self):
        # no cost known is not a cost of zero
        self._assert_refused(UserError, "Enter the internal costs of the component", lambda: self._component(unit_cost_ids=[]))

    def test_rows_are_checked(self):
        for vals in ({"name": "Negative", "unit_cost": -1}, {"name": "Fixed purchase", "unit_cost": 1, "side": "buy", "cost_behavior": "fixed"}):
            with self.subTest(vals["name"]), self.assertRaises(ValidationError):
                self._component(extra_rows=[vals])

    def test_submission_needs_the_qualitative_aspects(self):
        # FS-0309 §11: dependence, quality, know-how
        decision = self._computed(self._component())
        decision.proposed_alternative_id = self._current(decision)
        self._assert_refused(UserError, "Enter the proposed outcome and the qualitative aspects", decision.action_submit)

    def test_document_and_product(self):
        # FS-0309 §8.3 / §6: approved without a center (the object is the component), printed, found from the product
        decision = self._computed(self._component())
        product = self._as(self.analyst, self.products["X"])
        action = product.action_cmc_decisions()
        found = self._as(self.analyst, self.env["cmc.decision"])
        self.assertFalse(found.search(action["domain"]))
        self._approved(decision)
        self._assert_refused(UserError, APPROVED_MSG, lambda: decision.unit_cost_ids[:1].write({"unit_cost": 1}))
        self.assertEqual(found.search(action["domain"]), decision)
        text = self._text(decision)
        for expected in ("H6 X", "Engineer", "180,000.00", "190,000.00", "6,667"):
            with self.subTest(expected):
                self.assertIn(expected, text)

    def test_opened_from_the_product(self):
        # FS-0309 §6: the button prepares the decision, it does not save one
        before = self.env["cmc.decision"].search_count([])
        action = self._as(self.analyst, self.products["X"]).action_cmc_make_or_buy()
        self.assertEqual(action["res_model"], "cmc.decision")
        self.assertEqual(action["context"]["default_product_id"], self.products["X"].id)
        self.assertEqual(action["context"]["default_decision_type"], "make_or_buy")
        self.assertEqual(self.env["cmc.decision"].search_count([]), before)

    def test_messages_in_italian(self):
        # FS-0309 AC-06 / §7.2: the wording of the spec
        for vals, expected in (
            ({"buy_price_unit": 12}, "Il prezzo esterno non supera il costo variabile interno: buy conviene a qualsiasi volume"),
            ({"unit_cost_ids": [Command.create({"name": "Materials", "unit_cost": 13})]}, "Make conviene a qualsiasi volume"),
        ):
            with self.subTest(expected):
                decision = self._italian(self._component(**vals))
                self.assertIn(expected, self._computed(decision).indifference_note or "")

    def test_queries_do_not_grow_with_the_rows(self):
        # AD-114: 60 more cost items cost the queries of 6
        small, big = (
            self._component(propose=False, extra_rows=[{"name": "Item %s" % i, "unit_cost": 0.01} for i in range(count)]) for count in (6, 60)
        )
        self._assert_flat(lambda: self._computed(small), lambda: self._computed(big))
        self.assertEqual(len(big.entry_ids), 66)


@tagged("post_install", "-at_install")
class TestH6Fs0309Security(Fs0309Case):
    def test_only_the_analyst_prepares(self):
        decision = self._component()
        for user in (self.direction, self.responsible, self.outsider):
            with self.subTest(user.login):
                with self.assertRaises(AccessError):
                    self._as(user, decision).action_propose_entries()
                with self.assertRaises(AccessError):
                    self._as(user, decision.unit_cost_ids[:1]).write({"unit_cost": 1})
        self.assertTrue(self._as(self.direction, decision.unit_cost_ids).read(["unit_cost"]))
        with self.assertRaises(AccessError):
            self._as(self.outsider, decision.unit_cost_ids).read(["unit_cost"])
        with self.assertRaises(AccessError):
            self._as(self.outsider, decision).cmc_cost_lines([1])

    def test_another_company(self):
        rows = self._component().unit_cost_ids
        self.assertFalse(self._as(self.analyst_b, rows.browse()).search([("id", "in", rows.ids)]))
        analysis = self._capacity(2000, 1500, company=self.company_b, center=self._center("H6 center B", company=self.company_b))
        with self.assertRaises(UserError):
            self._component(capacity_analysis_id=analysis.id)

    def test_product_form_of_who_has_no_controlling_role(self):
        # the buttons on the product must not reach who cannot open a decision
        for user, visible in ((self.outsider, False), (self.analyst, True)):
            arch = self._as(user, self.env["product.product"]).get_views([(False, "form")])["views"]["form"]["arch"]
            for button in ("action_cmc_make_or_buy", "action_cmc_decisions"):
                with self.subTest(user.login, button=button):
                    self.assertEqual('name="%s"' % button in arch, visible)

    def test_form(self):
        # the Analyst types the cost items in the form
        Decision = self._as(self.analyst, self.env["cmc.decision"]).with_context(default_decision_type="make_or_buy")
        with Form(Decision) as form:
            form.name = "Component X"
            form.product_id = self.products["X"]
            form.volume = 10000
            form.buy_price_unit = 16
            with form.unit_cost_ids.new() as row:
                row.name = "Materials"
                row.unit_cost = 8
        decision = form.record
        self.assertEqual(decision.reference_qty, 10000.0)
        self._computed(decision)
        self.assertEqual(decision.differential, -80000.0)
