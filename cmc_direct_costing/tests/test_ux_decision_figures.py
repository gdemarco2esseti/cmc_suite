"""RN-159 / RN-160 / RN-161: every figure of a decision is typed, read from the current source or cleared; a cleared one never
enters a result. Order of the cases: offer 35, variable 30, quantity 1,000, displaced margin 20."""

from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .h6_common import H6Case
from .test_f5_decision_review import SourceCase


@tagged("post_install", "-at_install")
class TestClearedFigures(SourceCase):
    def _typed(self, **vals):
        """P1, every figure typed, no run and no capacity analysis."""
        return self._order(**{
            "volume": 1000, "quote_price": 35, "variable_unit": 30, "incremental_cost": 0, "capacity_qty": 12000, "committed_qty": 11500,
            "displaced_mc_unit": 20, "full_cost_unit": 0, "markup_pct": 0, "product_id": self.products["P1"].id, **vals,
        })

    def _switch(self, decision, **vals):
        if decision.state == "done":
            decision.action_reset_to_draft()
        decision.write({"product_id": self.products["X"].id, **vals})
        return decision

    def _stops(self, decision, *named, silent=()):
        with self.assertRaises(UserError) as caught:
            decision.action_compute()
        for label in named:
            self.assertIn(label, str(caught.exception))
        for label in silent:
            self.assertNotIn(label, str(caught.exception))

    def _gives(self, decision, differential, advice):
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": differential, "price_advice": advice}])

    def test_committed_left_after_the_switch(self):
        for typed, differential, advice in ((11500, -5000.0, "reprice"), (None, 5000.0, "accept")):
            with self.subTest(typed=typed):
                decision = self._switch(self._typed(), variable_unit=30, capacity_qty=12000, displaced_mc_unit=20)
                self.assertIn("Committed Volume", decision.cleared_note)
                self.assertNotIn("Unit Variable Cost", decision.cleared_note)
                self._stops(decision, "Committed Volume", silent=("Unit Variable Cost", "Practical Capacity"))
                if typed:
                    decision.committed_qty = typed
                else:
                    self.assertTrue(decision.cleared_can_confirm)
                    self._as(self.analyst, decision).action_confirm_zeros()
                self.assertFalse(decision.cleared_note)
                self._gives(decision, differential, advice)

    def test_no_comparison_nor_print_of_the_old_product(self):
        decision = self._computed(self._typed())
        self.assertTrue(decision.comparison_html and decision._cmc_document())
        decision.action_reset_to_draft()
        self._switch(decision)
        self.assertFalse(decision.comparison_html)
        with self.assertRaisesRegex(UserError, "Compute the decision before printing"):
            decision._cmc_document()

    def test_one_message_names_them_all(self):
        decision = self._switch(self._typed())
        self._stops(decision, "Unit Variable Cost", "Practical Capacity", "Committed Volume", "Unit MC of Displaced Sales")

    def test_capacity_per_unit_of_the_new_product(self):
        analysis = self._capacity(6000, 5500, center=self._center("Assembly"))
        decision = self._typed(capacity_analysis_id=analysis.id, capacity_qty=0, committed_qty=0)
        self._computed(decision)
        self._switch(decision, variable_unit=30, displaced_mc_unit=20)
        self.assertTrue(decision.cleared_unit)
        self._stops(decision, "Capacity per Unit", silent=("Committed Volume",))
        # the zeros button does not take the unit for granted
        self.assertFalse(decision.cleared_can_confirm)
        decision.capacity_per_unit = 2
        self._gives(decision, -10000.0, "reprice")
        self.assertRecordValues(decision, [{"capacity_qty": 3000.0, "committed_qty": 2750.0, "displaced_qty": 750.0, "displaced_cost": 15000.0}])

    def test_capacity_per_unit_one_is_confirmed(self):
        decision = self._typed(capacity_analysis_id=self._capacity(6000, 5500, center=self._center("Pack")).id, capacity_qty=0, committed_qty=0)
        self._switch(decision, variable_unit=30, displaced_mc_unit=20)
        self._as(self.analyst, decision).action_confirm_unit_capacity()
        self._gives(decision, -5000.0, "reprice")
        self.assertRecordValues(decision, [{"capacity_qty": 6000.0, "committed_qty": 5500.0}])

    def test_figures_of_the_offer_check(self):
        decision = self._typed()
        figures = ("variable_unit", "capacity_qty", "committed_qty")
        decision.with_context(cmc_run_state=CMC_RUN_STATE).figure_origins = dict.fromkeys(figures, "offer_check")
        self._switch(decision)
        self._stops(decision, "Unit Variable Cost", "Practical Capacity", "Committed Volume", "Unit MC of Displaced Sales")

    def test_back_to_the_first_product(self):
        decision = self._switch(self._typed())
        decision.product_id = self.products["P1"]
        self._stops(decision, "Unit Variable Cost", "Practical Capacity", "Committed Volume", "Unit MC of Displaced Sales")

    def test_copy_revision_reset_and_recompute(self):
        decision = self._switch(self._typed(), variable_unit=30, capacity_qty=12000, displaced_mc_unit=20)
        same = self._as(self.analyst, decision).copy()
        self._stops(same, "Committed Volume")
        other = self._as(self.analyst, self._typed()).copy({"product_id": self.products["X"].id})
        self._stops(other, "Unit Variable Cost", "Committed Volume")
        decision.committed_qty = 11500
        approved = self._approved(self._computed(decision), self._other(decision))
        revision = self.env["cmc.decision"].browse(self._as(self.analyst, approved).action_create_revision()["res_id"])
        self._gives(revision, -5000.0, "reprice")
        self._switch(revision, variable_unit=30)
        revision.product_id = self.products["P1"]
        self._stops(revision, "Unit Variable Cost", "Practical Capacity", "Committed Volume")

    def test_change_of_run_and_of_capacity_analysis(self):
        decision = self._proposed(quote_price=35)
        self._computed(decision)
        decision.action_reset_to_draft()
        decision.margin_run_id = False
        self._stops(decision, "Unit Variable Cost", silent=("Committed Volume",))
        decision.margin_run_id = self._two_products_run(month=10)
        self._computed(decision)
        decision.action_reset_to_draft()
        decision.capacity_analysis_id = False
        self._stops(decision, "Practical Capacity", "Committed Volume")

    def test_make_or_buy(self):
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", lambda d: [])
        analysis = self._capacity(6000, 5500, center=self._center("Machining"))
        decision = self._decision(
            "make_or_buy", alternatives=(), product_id=self.products["P1"].id, volume=1000, buy_price_unit=10,
            capacity_analysis_id=analysis.id, reference_qty=4000,
            unit_cost_ids=[(0, 0, {"name": "Variable", "unit_cost": 8})],
        )
        self._computed(decision)
        self._switch(decision, unit_cost_ids=[(0, 0, {"name": "Variable", "unit_cost": 8}), (0, 0, {
            "name": "Engineer", "unit_cost": 2, "cost_behavior": "fixed", "avoidable": True})])
        self._stops(decision, "Volume of the Unit Costs", "Capacity per Unit")
        decision.write({"reference_qty": 4000, "capacity_per_unit": 1})
        self._computed(decision)
        self.assertEqual(decision.differential, 6000.0)


@tagged("post_install", "-at_install")
class TestCostSheetReadAgain(SourceCase):
    def setUp(self):
        super().setUp()
        self.sheet = {"variable": 8}
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", lambda d: [
            {"name": "Variable cost", "unit_cost": self.sheet["variable"], "cost_behavior": "variable"},
        ])

    def _make_or_buy(self):
        decision = self._decision("make_or_buy", alternatives=(), product_id=self.products["P1"].id, volume=1000, buy_price_unit=10)
        decision.action_propose_entries()
        return self._computed(decision)

    def test_the_new_sheet_is_read(self):
        decision = self._make_or_buy()
        self.assertRecordValues(decision, [{"differential": -2000.0, "verdict": "current"}])
        approved_source = self._as(self.analyst, decision).copy()
        self.sheet["variable"] = 11
        for record in (decision, approved_source):
            self._computed(record)
            self.assertRecordValues(record, [{"differential": 1000.0, "verdict": "alternative", "unit_cost_warning": False}])

    def test_a_changed_row_stays_and_is_told(self):
        decision = self._make_or_buy()
        decision.action_reset_to_draft()
        decision.unit_cost_ids.unit_cost = 9
        self.sheet["variable"] = 11
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": -1000.0}])
        self.assertIn("11", decision.unit_cost_warning)

    def test_a_sheet_that_is_gone_stops_the_compute(self):
        # RN-162: 8 of the sheet + 2 typed against 9.50: buying is worth +500, without the sheet it would say -7,500
        decision = self._make_or_buy()
        decision.action_reset_to_draft()
        decision.write({"buy_price_unit": 9.5, "unit_cost_ids": [(0, 0, {"name": "Tooling", "unit_cost": 2})]})
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": 500.0}])
        decision.action_reset_to_draft()
        component_costs = self.registry["cmc.decision"]._cmc_component_costs
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", lambda d: [])
        with self.assertRaisesRegex(UserError, "Variable cost"):
            decision.action_compute()
        self.assertEqual(sorted(decision.unit_cost_ids.mapped("unit_cost")), [2.0, 8.0])
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", component_costs)
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": 500.0}])

    def test_a_cost_new_on_the_sheet_is_told(self):
        decision = self._make_or_buy()
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", lambda d: [
            {"name": "Variable cost", "unit_cost": 8, "cost_behavior": "variable"}, {"name": "Fixed cost", "unit_cost": 3, "cost_behavior": "fixed"},
        ])
        self._computed(decision)
        self.assertIn("Fixed cost", decision.unit_cost_warning)

    def test_the_mark_is_the_engines(self):
        decision = self._make_or_buy()
        decision.action_reset_to_draft()
        with self.assertRaises(UserError):
            self._as(self.analyst, decision.unit_cost_ids).write({"proposed_unit_cost": 1})


@tagged("post_install", "-at_install")
class TestExpectedOfTheCheck(H6Case):
    def _expected(self, decision, months=12):
        self._approved(decision, self._other(decision))
        return self._as(self.controller, self.env["cmc.decision.expost"]).create({
            "decision_id": decision.id, "date_from": date(2027, 1, 1), "date_to": date(2027, months, 28), "actual": 0,
            "comment": "x",
        }).expected

    def test_drop_of_a_month_over_a_year(self):
        self.company.cmc_decision_approval_threshold = 10**9
        decision = self._computed(self._drop(self._cinquini(), [self.products["B"]], horizon_periods=12))
        monthly = decision.differential
        self.assertAlmostEqual(self._expected(decision), monthly * 12)


@tagged("post_install", "-at_install")
class TestExpectedOfAnOrder(SourceCase):
    def test_an_order_is_expected_whole(self):
        decision = self._computed(self._proposed(horizon_periods=12))
        self._approved(decision, self._other(decision))
        check = self._as(self.controller, self.env["cmc.decision.expost"]).create({
            "decision_id": decision.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31), "actual": 0, "comment": "x",
        })
        self.assertEqual(check.expected, decision.differential)

    def test_no_check_on_a_mix(self):
        # RN-163: the differential of a mix is always zero, any margin would read as favourable
        decision = self._decision("mix", alternatives=(), resource_available=600, mix_line_ids=[
            (0, 0, {"name": "A", "price_unit": 8, "variable_unit": 6, "no_max_demand": True})], horizon_periods=12)
        self._approved(self._computed(decision), self._other(decision))
        with self.assertRaisesRegex(ValidationError, "not available for a product mix"):
            self._as(self.controller, self.env["cmc.decision.expost"]).create({
                "decision_id": decision.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31), "actual": 300, "comment": "x",
            })


@tagged("post_install", "-at_install")
class TestCapacityOfAnotherMeasure(SourceCase):
    def test_unit_capacity_is_asked_again(self):
        # RN-164: half an hour each on the first analysis, two square metres each on the second
        drivers = self.env["cmc.cost.driver"].create([{"name": name, "code": name, "company_id": self.company.id} for name in ("HRS", "SQM")])
        hours = self._capacity(6000, 5000)
        metres = self._capacity(4000, 3000, center=self.workshop.copy({"name": "Painting"}))
        hours.driver_id, metres.driver_id = drivers
        decision = self._order(
            volume=1000, quote_price=35, variable_unit=30, incremental_cost=0, displaced_mc_unit=20, product_id=self.products["P1"].id,
            capacity_analysis_id=hours.id, capacity_per_unit=0.5, capacity_qty=0, committed_qty=0)
        self._computed(decision).action_reset_to_draft()
        decision.capacity_analysis_id = metres
        with self.assertRaisesRegex(UserError, "Capacity per Unit"):
            decision.action_compute()
        decision.capacity_per_unit = 2
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": -5000.0, "price_advice": "reprice"}])
        # RN-166: the figure belongs to the measure it was typed for, also through «no analysis»
        other_hours = self._capacity(6500, 5000, center=self.workshop.copy({"name": "Welding"}))
        other_hours.driver_id = hours.driver_id
        for steps, kept in (
            ((metres,), False), ((False, metres), False), ((False, hours), False), ((other_hours,), True), ((False,), False),
        ):
            decision.action_reset_to_draft() if decision.state == "done" else None
            decision.write({"capacity_analysis_id": hours.id, "capacity_per_unit": 0.5})
            for analysis in steps:
                decision.capacity_analysis_id = analysis
            self.assertEqual(decision.capacity_per_unit, 0.5 if kept else 1.0, steps)
            self.assertEqual(decision.figure_origins["capacity_per_unit"], "typed" if kept else "cleared", steps)
        decision.capacity_analysis_id = hours
        decision.write({"capacity_analysis_id": metres.id, "capacity_per_unit": 3})
        self.assertEqual(decision.capacity_per_unit, 3.0)


@tagged("post_install", "-at_install")
class TestNothingEntered(SourceCase):
    def test_compute_reads_the_sheet_without_the_proposal_button(self):
        vals = {"product_id": self.products["P1"].id, "volume": 500, "buy_price_unit": 100}
        decision = self._decision("make_or_buy", alternatives=(), **vals)
        with self.assertRaisesRegex(UserError, "internal costs"):
            decision.action_compute()
        costs = [{"name": "Materials", "side": "make", "cost_behavior": "variable", "unit_cost": 60.0}]
        with patch.object(type(self.env["cmc.decision"]), "_cmc_component_costs", lambda decision: [dict(row) for row in costs]):
            self._computed(decision)
        self.assertRecordValues(decision, [{"make_unit_cost": 60.0, "differential": -20000.0}])

    def test_a_figure_never_written_is_asked(self):
        """DL-362: every figure of a verdict is typed, read from a source or a confirmed zero. One row per type of decision."""
        order = {"product_id": self.products["P1"].id, "volume": 1000, "quote_price": 35, "capacity_qty": 12000, "variable_unit": 30, "committed_qty": 10000}
        make = {"product_id": self.products["P1"].id, "volume": 1000, "unit_cost_ids": [
            (0, 0, {"name": "Materials", "side": "make", "cost_behavior": "variable", "unit_cost": 62})]}
        for name, decision_type, vals, asked in (
            ("no purchase price", "make_or_buy", make, "Buy Price"),
            ("internal cost at zero", "make_or_buy", {**make, "buy_price_unit": 70, "unit_cost_ids": [
                (0, 0, {"name": "Materials", "side": "make", "cost_behavior": "variable", "unit_cost": 0})]}, "internal costs"),
            ("no variable cost", "special_order", {**order, "variable_unit": 0}, "Variable Cost"),
            ("no committed volume", "special_order", {**order, "committed_qty": 0}, "Committed"),
            ("no margin of the displaced sales", "special_order", {**order, "committed_qty": 11500}, "Displaced"),
            ("no offered price", "special_order", {**order, "quote_price": 0}, "Price"),
            ("cost of the quote at zero", "quote", {"quote_price": 1000, "line_ids": [(0, 0, {"name": "Materials", "line_type": "cost"})]}, "costs"),
            ("no product in the mix", "mix", {"resource_available": 100}, "products"),
        ):
            with self.subTest(name), self.assertRaisesRegex(UserError, asked):
                self._decision(decision_type, alternatives=(), **vals).action_compute()

    def test_a_confirmed_zero_is_a_figure(self):
        order = self._decision("special_order", alternatives=(), product_id=self.products["P1"].id, volume=1000, quote_price=35, capacity_qty=12000)
        self.assertIn("Still to enter", order.cleared_note)
        order.action_confirm_zeros()
        self.assertFalse(order.cleared_note)
        self._computed(order)
        self.assertEqual(order.differential, 35000.0)

    def test_an_order_above_the_whole_capacity_is_said(self):
        """DL-365: no sale to give up makes room for it."""
        for volume, warned in ((12000, False), (12500, True)):
            order = self._decision("special_order", alternatives=(), product_id=self.products["P1"].id, volume=volume, quote_price=35,
                                   capacity_qty=12000, variable_unit=30, committed_qty=1000, displaced_mc_unit=4)
            self._computed(order)
            self.assertEqual("500" in (order.capacity_warning or ""), warned)

    def test_a_product_of_the_mix_without_variable_cost_is_said(self):
        decision = self._decision("mix", alternatives=(), resource_available=600, mix_line_ids=[
            (0, 0, {"name": "Service", "price_unit": 50, "no_max_demand": True})])
        self._computed(decision)
        self.assertIn("Service", decision.unit_cost_warning)

    def test_an_empty_decision_has_no_verdict(self):
        for decision_type, vals in (("generic", {}), ("replace", {}), ("quote", {"quote_price": 1000})):
            with self.subTest(decision_type=decision_type), self.assertRaises(UserError):
                self._decision(decision_type, alternatives=(), **vals).action_compute()


@tagged("post_install", "-at_install")
class TestAlternativeAddedLater(SourceCase):
    def test_an_empty_alternative_never_wins(self):
        decision = self._decision("generic", alternatives=("Outsource",))
        for name, amounts in (("Wages", (16000, 0)), ("Supplier", (0, 20000)), ("Rent", (35000, 35000))):
            self._entry(decision, name, amounts)
        self._computed(decision)
        self.assertEqual(decision.differential, -4000.0)
        decision.action_reset_to_draft()
        third = self.env["cmc.decision.alternative"].create({"decision_id": decision.id, "name": "Partial outsourcing"})
        with self.assertRaisesRegex(UserError, "Partial outsourcing: Wages"):
            decision.action_compute()
        for entry, amount in zip(decision.entry_ids.sorted("id"), (4000, 9000)):
            entry.write({"amount_ids": [(0, 0, {"alternative_id": third.id, "amount": amount})]})
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": 3000.0, "verdict_label": "Partial outsourcing"}])

    def test_a_cost_only_an_alternative_brings_is_asked_too(self):
        # RN-167: sharing keeps half the wages and pays a service nobody has typed yet
        decision = self._decision("generic", alternatives=("Outsource", "Share"))
        self._entry(decision, "Wages", (16000, 0, 8000))
        service = self._entry(decision, "Service", (0, 20000, 0))
        service.amount_ids.filtered(lambda cell: cell.alternative_id == decision.alternative_ids[-1]).unlink()
        with self.assertRaisesRegex(UserError, "Share: Service"):
            decision.action_compute()
        service.write({"amount_ids": [(0, 0, {"alternative_id": decision.alternative_ids[-1].id, "amount": 10000})]})
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": -2000.0, "verdict": "current"}])


@tagged("post_install", "-at_install")
class TestMixAndQuoteOnTheForm(SourceCase):
    def test_one_resource_is_typed_once(self):
        # the figure of the line is the consumption of the only resource; no maximum = no limit
        decision = self._decision("mix", alternatives=(), mix_resource_ids=[(0, 0, {"name": "Machine hours", "capacity": 600})], mix_line_ids=[
            (0, 0, {"name": "A", "price_unit": 500, "variable_unit": 300, "resource_per_unit": 2, "no_max_demand": True}),
            (0, 0, {"name": "B", "price_unit": 700, "variable_unit": 400, "resource_per_unit": 5, "no_max_demand": True}),
        ])
        self._computed(decision)
        self.assertEqual(decision.mix_total_mc, 60000.0)
        self.assertEqual(decision.mix_consumption_ids.mapped("quantity"), [2.0, 5.0])
        decision.action_reset_to_draft()
        decision.mix_consumption_ids[0].quantity = 3
        self._computed(decision)
        self.assertEqual(decision.mix_total_mc, 40000.0, "a consumption typed afterwards is not overwritten")

    def test_a_product_added_after_the_resource_is_asked(self):
        # RN-165: its column is hidden, the default 1 would make 600 pieces out of 600 hours and win
        decision = self._decision("mix", alternatives=(), mix_resource_ids=[(0, 0, {"name": "Machine hours", "capacity": 600})], mix_line_ids=[
            (0, 0, {"name": "A", "price_unit": 50, "variable_unit": 30, "resource_per_unit": 2, "no_max_demand": True})])
        self._computed(decision)
        self.assertEqual(decision.mix_total_mc, 6000.0)
        decision.action_reset_to_draft()
        decision.mix_line_ids = [(0, 0, {"name": "B", "price_unit": 25, "variable_unit": 10, "no_max_demand": True})]
        with self.assertRaisesRegex(UserError, "Missing consumption of Machine hours for product B"):
            decision.action_compute()
        decision.mix_consumption_ids = [(0, 0, {"mix_line_id": decision.mix_line_ids[-1].id, "resource_id": decision.mix_resource_ids.id, "quantity": 5})]
        self._computed(decision)
        self.assertEqual(decision.mix_total_mc, 6000.0)

    def test_the_figure_of_one_resource_is_not_read_for_another(self):
        decision = self._decision("mix", alternatives=(), mix_resource_ids=[(0, 0, {"name": "Machine hours", "capacity": 600})], mix_line_ids=[
            (0, 0, {"name": "A", "price_unit": 50, "variable_unit": 30, "resource_per_unit": 2, "no_max_demand": True})])
        self._computed(decision).action_reset_to_draft()
        decision.mix_resource_ids = [(5,), (0, 0, {"name": "Paint", "capacity": 100})]
        with self.assertRaisesRegex(UserError, "Missing consumption of Paint for product A"):
            decision.action_compute()

    def test_a_new_product_has_no_limit_until_one_is_typed(self):
        with Form(self._as(self.analyst, self.env["cmc.decision"]).with_context(default_decision_type="mix")) as form:
            form.name = "Mix"
            with form.mix_line_ids.new() as line:
                line.name = "A"
                self.assertTrue(line.no_max_demand)
                line.max_demand = 50
                self.assertFalse(line.no_max_demand)

    def test_the_quote_tells_price_cost_and_margin(self):
        decision = self._decision("quote", alternatives=(), quote_price=75000, target_margin_pct=15, line_ids=[
            (0, 0, {"name": "Materials", "line_type": "cost", "amount_alternative": 40000}),
            (0, 0, {"name": "Labour", "line_type": "cost", "amount_alternative": 30000})])
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "verdict": "current", "verdict_label": "Below the target margin: 6.7% against 15.0%", "verdict_amount": 5000.0}])
        cells = [row["cells"][1] for row in decision._cmc_comparison_blocks()[0]["rows"]]
        self.assertEqual(cells, [decision._cmc_money(amount) for amount in (75000, 40000, 30000, 70000, 5000)])
        # what the approver signs carries the price and the costs too
        self.assertEqual([row[1] for row in decision._cmc_document()["quote"]], [75000.0, 40000.0, 30000.0, 70000.0, 5000.0])
        html = self.env["ir.actions.report"]._render_qweb_html("cmc_direct_costing.report_cmc_decision", decision.ids)[0].decode()
        self.assertIn("Materials", html)
        self.assertIn("75,000.00", html)
        self.assertNotIn("Benefits", html)
        decision.action_reset_to_draft()
        decision.quote_price = 70000
        self._computed(decision)
        self.assertRecordValues(decision, [{"verdict": "current", "verdict_label": "At the full cost, no margin"}])
