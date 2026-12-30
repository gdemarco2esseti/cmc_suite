"""FS-0308 - dropping a product, a family, a customer, a channel or a group of markets, from the margins of the period.

Contract: ``h6_common`` §1 and §2. Case of §7: A, B, C, 1st CM 230,000 / 98,000 / 180,000, profit 108,000. The rule under test:
drop only when the avoidable fixed costs exceed the lost contribution margin; the rest stays as unused capacity.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .h3_common import APPROVED_MSG, EVALUATION_MSG
from .h6_common import LOCKED_MSG, H6Case

UNCONFIRMED_MSG = "The source run is not confirmed"
CAUTION_MSG = 'Customer marked "new": evaluate the life cycle before dropping it'


class Fs0308Case(H6Case):
    def _case(self, avoidable=None, **vals):
        """Product B of §7."""
        return self._drop(self._cinquini(), self.products["B"], avoidable=avoidable, **vals)

    def _case_3(self):
        """§7 case 3: fixed costs of B 160,000, starting profit 67,000, avoidable 100,000."""
        return self._drop(self._cinquini(fixed_b=160000), self.products["B"], avoidable=100000)

    def _effect(self, decision, name, amount, effect_type="lost"):
        return decision.env["cmc.decision.drop.effect"].create(
            {"decision_id": decision.id, "name": name, "effect_type": effect_type, "amount": amount}
        )

    def _c5(self, caution=False):
        """Customer C5 of FS-0312, as cmc_profitability will hand it over through the hooks."""
        customer = self.env["res.partner"].create({"name": "C5"})
        self._hook("_cmc_drop_figures", {
            "company": {"cm1": 440000.0, "result": 80000.0},
            "objects": {customer.id: {"revenue": 100000.0, "variable": 70000.0, "fixed": [
                {"key": "distribution", "name": "Distribution", "amount": 35000.0},
                {"key": "service", "name": "Service", "amount": 20000.0},
            ]}},
        })
        if caution:
            self._hook("_cmc_drop_cautions", [{"name": "C5", "label": "new"}])
        return self._drop(False, customer, dimension="customer")


@tagged("post_install", "-at_install")
class TestH6Fs0308Criteria(Fs0308Case):
    def test_ac01_drop_without_avoidable_costs(self):
        # FS-0308 AC-01 / §7.1: from the row B of the margin statement, 0 - 98,000: keep
        run = self._cinquini()
        statement = self._as(self.analyst, self.env["cmc.margin.statement"]).create({"run_id": run.id, "dimension": "product"})
        action = statement.action_cmc_evaluate_drop(["product-%s" % self.products["B"].id])
        self.assertEqual(action["res_model"], "cmc.decision")
        decision = self._as(self.analyst, self.env["cmc.decision"]).browse(action["res_id"])
        self.assertRecordValues(decision, [{"decision_type": "drop_line", "margin_run_id": run.id, "drop_dimension": "product"}])
        self.assertEqual(decision.drop_object_ids.res_id, self.products["B"].id)
        self.assertRecordValues(decision.drop_cost_ids, [
            {"kind": "specific", "amount": 119000.0, "avoidable_amount": 0.0, "idle_amount": 119000.0},
        ])
        self.assertEqual(self._rows(decision), [
            ("ceasing_cost", 202000.0, 0.0), ("ceasing_revenue", 300000.0, 0.0), ("irrelevant", 119000.0, 119000.0),
        ])
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "lost_margin": 98000.0, "differential": -98000.0, "result_with": 108000.0, "result_without": 10000.0,
            "idle_capacity_cost": 119000.0, "verdict": "current",
        }])
        self.assertTrue(decision.verdict_label.startswith("Keep"))
        self._assert_document(decision)

    def test_ac02_controller_declares_the_avoidable_part(self):
        # FS-0308 AC-02: 59,000 - 98,000 = -39,000; 60,000 stays as unused capacity
        decision = self._computed(self._case())
        decision.action_reset_to_draft()
        self._declare(decision, 59000, user=self.controller)
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "differential": -39000.0, "result_without": 69000.0, "idle_capacity_cost": 60000.0, "verdict": "current",
        }])
        self.assertEqual(self._rows(decision), [
            ("ceasing_cost", 59000.0, 0.0), ("ceasing_cost", 202000.0, 0.0), ("ceasing_revenue", 300000.0, 0.0),
            ("irrelevant", 60000.0, 60000.0),
        ])
        self._assert_document(decision)

    def test_ac03_avoidable_costs_above_the_margin(self):
        # FS-0308 AC-03: 100,000 - 98,000 = +2,000: drop
        decision = self._computed(self._case_3())
        self.assertRecordValues(decision, [{
            "result_with": 67000.0, "differential": 2000.0, "result_without": 69000.0, "idle_capacity_cost": 60000.0,
            "verdict": "alternative",
        }])
        self.assertTrue(decision.verdict_label.startswith("Eliminate"))

    def test_ac04_avoidable_above_the_specific_costs(self):
        # FS-0308 AC-04: both figures are in the message, nothing is saved
        decision = self._case()
        with self.assertRaises(ValidationError) as caught:
            self._declare(decision, 130000)
        for text in ("The avoidable costs (130,000)", "cannot exceed the specific fixed costs of the object (119,000)"):
            self.assertIn(text, str(caught.exception))
        self.assertEqual(decision.drop_cost_ids.avoidable_amount, 0.0)

    def test_ac05_with_and_without(self):
        # FS-0308 AC-05 / §8.2, read by the Direction
        decision = self._computed(self._case(avoidable=59000))
        self.assertEqual(self._as(self.direction, decision)._cmc_with_without(), [
            {"key": "cm1", "with": 508000.0, "without": 410000.0},
            {"key": "fixed", "with": 400000.0, "without": 341000.0},
            {"key": "result", "with": 108000.0, "without": 69000.0},
        ])

    def test_ac06_induced_effect(self):
        # FS-0308 AC-06: +2,000 - 5,000 of C bought by the customers of B = -3,000: keep
        decision = self._computed(self._case_3())
        decision.action_reset_to_draft()
        self._effect(decision, "Customers of B who also buy C", 5000)
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "induced_total": -5000.0, "differential": -3000.0, "result_without": 64000.0, "verdict": "current",
        }])
        self.assertIn(("ceasing_revenue", 5000.0, 0.0), self._rows(decision))
        self._assert_document(decision)

    def test_ac07_group_of_markets(self):
        # FS-0308 AC-07: four minor markets, revenue 175,000 at 38%, 90,000 avoidable: 66,500 lost, +23,500: drop
        plan = self.env["account.analytic.plan"].create({"name": "H6 Markets"})
        ObjectType = self.env["cmc.cost.object.type"].with_context(active_test=False)
        market_type = ObjectType.search([("company_id", "=", self.company.id), ("object_type", "=", "channel")])
        vals = {"active": True, "source": "plan", "plan_id": plan.id}
        if market_type:
            market_type.write(vals)
        else:
            market_type = ObjectType.create({"company_id": self.company.id, "object_type": "channel", **vals})
        scheme = self.env["cmc.margin.scheme"].create(
            {"name": "Markets", "company_id": self.company.id, "scheme_type": "evolved", "level_1_type_id": market_type.id}
        )
        markets = self.env["account.analytic.account"].create(
            [{"name": "Market %s" % i, "plan_id": plan.id, "company_id": self.company.id} for i in range(5)]
        )
        figures = [(800000, 200000), (60000, 30000), (50000, 25000), (40000, 20000), (25000, 15000)]
        lines = []
        for market, (revenue, fixed) in zip(markets, figures, strict=True):
            lines += self._object_lines(date(2026, 11, 10), plan._column_name(), market, (100, revenue, revenue * 0.62, fixed))
        decision = self._drop(self._margin_run(lines, scheme=scheme), markets[1:], dimension="channel")
        self.assertEqual(sorted(decision.drop_cost_ids.mapped("amount")), [15000.0, 20000.0, 25000.0, 30000.0])
        for row in decision.drop_cost_ids:
            row.write({"avoidable_amount": row.amount, "avoidable_reason": "The local offices are closed"})
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "lost_margin": 66500.0, "differential": 23500.0, "idle_capacity_cost": 0.0, "verdict": "alternative",
        }])
        self._assert_document(decision)

    def test_ac08_customer_from_the_layered_profitability(self):
        # FS-0308 AC-08: 15,000 - 30,000 = -15,000, 40,000 left idle (the figures come through the hook)
        decision = self._c5()
        by_key = {row.source_key: row for row in decision.drop_cost_ids}
        by_key["distribution"].write({"avoidable_amount": 10000, "avoidable_reason": "Fewer trips"})
        by_key["service"].write({"avoidable_amount": 5000, "avoidable_reason": "Fewer calls"})
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "lost_margin": 30000.0, "differential": -15000.0, "idle_capacity_cost": 40000.0, "result_with": 80000.0,
            "result_without": 65000.0, "verdict": "current",
        }])
        self._assert_document(decision)

    def test_ac09_customer_with_a_caution(self):
        # FS-0308 AC-09: the warning is there from the creation (the label comes through the hook)
        self.assertIn(CAUTION_MSG, self._c5(caution=True).caution_warning or "")


@tagged("post_install", "-at_install")
class TestH6Fs0308Rules(Fs0308Case):
    def test_caution_needs_a_reason_to_submit(self):
        # Architecture of the lot: the warning does not block the analysis, silence about it blocks the submission
        decision = self._complete(self._computed(self._c5(caution=True)))
        for reason in (False, "  "):
            decision.caution_reason = reason
            with self.subTest(reason=reason):
                self._assert_refused(UserError, "Enter the reason for dropping an object marked with a caution", decision.action_submit)
        self.assertEqual(decision.document_state, "draft")
        decision.caution_reason = "Two years without growth"
        decision.action_submit()
        self.assertEqual(decision.document_state, "evaluation")

    def test_no_caution_without_the_profitability_module(self):
        # what this module knows by itself: nothing to warn about, nothing to justify
        self.assertFalse(self._case().caution_warning)

    def test_unconfirmed_source(self):
        # FS-0308 §7.2: a warning, not a block; gone once the Controller has confirmed the run
        run = self._cinquini()
        decision = self._drop(run, self.products["B"])
        self.assertIn(UNCONFIRMED_MSG, decision.source_warning or "")
        self._as(self.controller, run).action_cmc_confirm()
        decision.action_propose_entries()
        self.assertFalse(decision.source_warning)

    def test_source_not_computed(self):
        # the margins of a draft run do not exist: they are not zero
        run = self._cinquini(compute=False)
        self._assert_refused(UserError, "not computed", lambda: self._drop(run, self.products["B"]))

    def test_source_is_frozen_under_a_computed_decision(self):
        # AD-002: the run read by the decision cannot be reopened until the decision is
        decision = self._computed(self._case())
        run = decision.margin_run_id
        with self.assertRaises(UserError):
            run.action_reset_to_draft()
        decision.action_reset_to_draft()
        run.action_reset_to_draft()
        self.assertEqual(run.state, "draft")

    def test_avoidable_costs_need_a_reason(self):
        # FS-0308 §5.1 «changed with a reason»
        decision = self._case()
        for reason in (False, "  "):
            with self.subTest(reason=reason):
                self._assert_refused(
                    ValidationError, "Enter the reason for the avoidable costs", lambda: self._declare(decision, 59000, reason=reason),
                )

    def test_avoidable_costs_are_not_negative(self):
        decision = self._case()
        with self.assertRaises(ValidationError):
            self._declare(decision, -1)

    def test_avoidable_up_to_the_whole_amount(self):
        # FS-0308 §11 «avoidable <= specific»: the boundary is allowed
        decision = self._computed(self._case(avoidable=119000))
        self.assertRecordValues(decision, [{"differential": 21000.0, "idle_capacity_cost": 0.0, "verdict": "alternative"}])

    def test_zero_differential_does_not_drop(self):
        # FS-0308 §11: «eliminate» only above zero
        decision = self._computed(self._case(avoidable=98000))
        self.assertEqual(decision.differential, 0.0)
        self.assertNotEqual(decision.verdict, "alternative")

    def test_induced_effect_needs_a_description(self):
        # FS-0308 §7.2
        decision = self._case()
        for name in (False, "", "  "):
            with self.subTest(name=name):
                self._assert_refused(ValidationError, "Describe the induced effect", lambda: self._effect(decision, name, 5000))

    def test_capacity_put_to_another_use(self):
        # FS-0308 US-04: the margin of the new use is a benefit: -39,000 + 50,000 = +11,000
        decision = self._case(avoidable=59000)
        self._effect(decision, "The line makes more of C", 50000, effect_type="gained")
        self._computed(decision)
        self.assertRecordValues(decision, [{"induced_total": 50000.0, "differential": 11000.0, "verdict": "alternative"}])
        self.assertIn(("source_revenue", 0.0, 50000.0), self._rows(decision))
        self._assert_document(decision)

    def test_common_costs(self):
        # FS-0308 §11: common costs lower the profit, are never proposed, and enter only as an explicit row with a reason
        common = self._cost_line(date(2026, 11, 10), 40000, self.el_common)
        decision = self._drop(self._cinquini(extra=[common]), self.products["B"])
        self.assertEqual(decision.drop_cost_ids.mapped("kind"), ["specific"])
        vals = {"decision_id": decision.id, "kind": "common", "name": "Head office", "amount": 40000, "avoidable_amount": 10000}
        Cost = decision.env["cmc.decision.drop.cost"]
        self._assert_refused(ValidationError, "An avoidable common cost needs a reason", lambda: Cost.create(vals))
        Cost.create({**vals, "avoidable_reason": "One clerk less"})
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "result_with": 68000.0, "differential": -88000.0, "result_without": -20000.0, "idle_capacity_cost": 119000.0,
        }])
        fixed = decision._cmc_with_without()[1]
        self.assertEqual((fixed["with"], fixed["without"]), (440000.0, 430000.0))
        self._assert_document(decision)

    def test_family_takes_the_costs_of_its_own_level(self):
        # FS-0301 levels: dropping F1 (A and B) puts at stake 275,000 of its products and 30,000 of the family
        extra = [self._cost_line(date(2026, 11, 10), 30000, self.el_family, product_id=self.products["A"].id)]
        run = self._cinquini(extra=extra)
        family = self._drop(run, self.family_1, dimension="product_family")
        self.assertEqual(family.drop_cost_ids.amount, 305000.0)
        product = self._drop(run, self.products["A"])
        self.assertEqual(product.drop_cost_ids.amount, 156000.0)
        self._computed(family)
        self.assertRecordValues(family, [{"lost_margin": 328000.0, "result_with": 78000.0, "differential": -328000.0}])

    def test_new_proposal_keeps_what_was_declared(self):
        # §1: proposing again neither doubles the rows nor loses the avoidable amount and its reason
        decision = self._case(avoidable=59000)
        # the entries follow the inputs at the next proposal, not at the declaration
        decision.action_propose_entries()
        before = self._rows(decision)
        self.assertIn(("irrelevant", 60000.0, 60000.0), before)
        decision.action_propose_entries()
        self.assertEqual(self._rows(decision), before)
        self.assertRecordValues(decision.drop_cost_ids, [
            {"amount": 119000.0, "avoidable_amount": 59000.0, "avoidable_reason": "Contracts that can be ended"},
        ])
        self.assertEqual(len(decision.alternative_ids), 2)

    def test_an_object_is_dropped_once(self):
        run, product = self._cinquini(), self.products["B"]
        with self.assertRaises(ValidationError):
            self._drop(run, [product, product])

    def test_engine_rows_are_not_typed(self):
        # the specific costs are those of the run; the entries follow the inputs
        decision = self._case()
        for call in (
            lambda: decision.drop_cost_ids.write({"amount": 1.0}),
            lambda: decision.env["cmc.decision.drop.cost"].create(
                {"decision_id": decision.id, "object_id": decision.drop_object_ids.id, "name": "Typed", "amount": 1.0}),
        ):
            with self.assertRaises(UserError):
                call()
        for call in (
            lambda: decision.entry_ids[:1].write({"name": "Another"}),
            lambda: decision.entry_ids.amount_ids[:1].write({"amount": 1.0}),
            lambda: self._entry(decision, "Typed", [0, 1]),
        ):
            self._assert_refused(UserError, LOCKED_MSG, call)

    def test_proposal_does_not_delete_typed_entries(self):
        decision = self._case(propose=False)
        self._alternative(decision, "Eliminate B")
        entry = self._entry(decision, "Typed by the analyst", [100, 0], self.el_technicians)
        with self.assertRaises(UserError):
            decision.action_propose_entries()
        self.assertTrue(entry.exists())

    def test_reset_clears_the_outputs_and_keeps_the_inputs(self):
        # AD-125
        decision = self._computed(self._case(avoidable=59000))
        decision.action_reset_to_draft()
        self.assertRecordValues(decision, [{
            "differential": 0.0, "lost_margin": 0.0, "result_with": 0.0, "result_without": 0.0, "idle_capacity_cost": 0.0, "verdict": False,
        }])
        self.assertEqual(decision.drop_cost_ids.avoidable_amount, 59000.0)

    def test_group_column_and_unnamed_column_are_not_objects(self):
        statement = self._as(self.analyst, self.env["cmc.margin.statement"]).create({"run_id": self._cinquini().id, "dimension": "product"})
        for key in ("product-0", "product_family-%s" % self.family_1.id, "total"):
            with self.subTest(key), self.assertRaises(UserError):
                statement.action_cmc_evaluate_drop([key])

    def test_document_from_the_proposal_to_the_print(self):
        # FS-0308 §7.1 step 4 / §3: Analyst prepares, Controller declares, Direction approves; the signed figures are printed
        decision = self._case(avoidable=59000)
        # why: the run covers one month; a longer horizon asks two approvals on the amount of the horizon
        decision.horizon_periods = 1
        self._computed(decision)
        self._submitted(decision)
        self._assert_refused(UserError, EVALUATION_MSG, lambda: self._declare(decision, 1))
        results = decision.snapshot["results"]
        self.assertEqual((results["result_with"], results["result_without"], results["idle_capacity_cost"]), (108000.0, 69000.0, 60000.0))
        self._as(self.direction, decision).action_approve("The margin is worth more than the savings")
        self._assert_refused(UserError, APPROVED_MSG, lambda: self._declare(decision, 1))
        self._assert_refused(UserError, APPROVED_MSG, lambda: self._effect(decision, "Late", 1))
        self.products["B"].name = "Renamed product"
        text = self._text(decision)
        for expected in ("H6 B", "108,000.00", "69,000.00", "60,000.00", "Contracts that can be ended"):
            with self.subTest(expected):
                self.assertIn(expected, text)
        self.assertNotIn("Renamed product", text)

    def test_messages_in_italian(self):
        # FS-0308 AC-04 / AC-09 / §7.2: the wording of the spec
        decision = self._italian(self._c5(caution=True))
        decision.action_propose_entries()
        self.assertIn('Cliente marcato "new": valuta il ciclo di vita prima di eliminarlo', decision.caution_warning or "")
        row = decision.drop_cost_ids.filtered(lambda cost: cost.source_key == "distribution")
        with self.assertRaises(ValidationError) as caught:
            row.write({"avoidable_amount": 130000, "avoidable_reason": "x"})
        self.assertIn("I costi evitabili (130.000) non possono superare i fissi specifici dell'oggetto (35.000)", str(caught.exception))
        self._assert_refused(ValidationError, "Descrivi l'effetto indotto", lambda: self._effect(decision, False, 1))

    def test_queries_do_not_grow_with_the_objects(self):
        # AD-114: dropping 60 products costs the queries of 6, proposal and Compute
        products = self.env["product.product"].create(
            [{"name": "Vol %s" % i, "categ_id": self.family_1.id, "company_id": self.company.id} for i in range(66)]
        )
        lines = []
        for product in products:
            lines += self._object_lines(date(2026, 11, 10), "product_id", product, (10, 1000, 600, 50))
        run = self._margin_run(lines)
        small, big = (self._drop(run, records, propose=False) for records in (products[:6], products[6:]))
        self._assert_flat(lambda: self._computed(small), lambda: self._computed(big))
        self.assertRecordValues(big, [{"lost_margin": 24000.0, "idle_capacity_cost": 3000.0}])


@tagged("post_install", "-at_install")
class TestH6Fs0308Security(Fs0308Case):
    def test_only_the_analyst_prepares(self):
        # FS-0308 §3: Direction and Responsible do not open, propose or change an analysis
        decision = self._case()
        run = decision.margin_run_id
        key = "product-%s" % self.products["B"].id
        for user in (self.direction, self.reader, self.responsible, self.outsider):
            with self.subTest(user.login):
                with self.assertRaises(AccessError):
                    self._as(user, decision).action_propose_entries()
                with self.assertRaises(AccessError):
                    self._declare(decision, 59000, user=user)
                with self.assertRaises(AccessError):
                    self._drop(run, self.products["A"], user=user)
        statement = self._as(self.direction, self.env["cmc.margin.statement"]).create({"run_id": run.id, "dimension": "product"})
        with self.assertRaises(AccessError):
            statement.action_cmc_evaluate_drop([key])

    def test_direction_reads_the_analysis(self):
        # US-03: every row the Direction signs is readable; a plain user reads none
        decision = self._case(avoidable=59000)
        self._effect(decision, "Lost sales of C", 5000)
        for records in (decision.drop_object_ids, decision.drop_cost_ids, decision.drop_effect_ids):
            with self.subTest(records._name):
                self.assertTrue(self._as(self.reader, records).read(["display_name"]))
                with self.assertRaises(AccessError):
                    self._as(self.outsider, records).read(["display_name"])

    def test_approval_needs_the_approver_group(self):
        # FS-0308 §3: reading as Direction is not approving
        decision = self._case()
        # why: the run covers one month; a longer horizon asks two approvals on the amount of the horizon
        decision.horizon_periods = 1
        self._submitted(self._computed(decision))
        with self.assertRaises(AccessError):
            self._as(self.reader, decision).action_approve("Fine")
        self._as(self.direction, decision).action_approve("Fine")
        self.assertEqual(decision.document_state, "approved")

    def test_another_company(self):
        # neither the rows nor the run cross the company
        decision = self._case()
        self._effect(decision, "Lost sales of C", 5000)
        for records in (decision.drop_object_ids, decision.drop_cost_ids, decision.drop_effect_ids):
            with self.subTest(records._name):
                self.assertFalse(self._as(self.analyst_b, records.browse()).search([("id", "in", records.ids)]))
        with self.assertRaises(UserError):
            self._as(self.analyst_b, self.env["cmc.decision"]).create({
                "name": "B", "decision_type": "drop_line", "company_id": self.company_b.id, "drop_dimension": "product",
                "margin_run_id": decision.margin_run_id.id,
                "drop_object_ids": [Command.create({"res_model": "product.product", "res_id": self.products["B"].id})],
            }).action_propose_entries()

    def test_form(self):
        # the Analyst types the avoidable part in the form; the Direction gets no button to prepare
        decision = self._case()
        with Form(decision) as form, form.drop_cost_ids.edit(0) as row:
            row.avoidable_amount = 59000
            row.avoidable_reason = "Contracts that can be ended"
        self.assertEqual(decision.drop_cost_ids.idle_amount, 60000.0)
        archs = {
            user: self._as(user, self.env["cmc.decision"]).get_views([(False, "form")])["views"]["form"]["arch"]
            for user in (self.analyst, self.direction)
        }
        self.assertIn('name="action_propose_entries"', archs[self.analyst])
        self.assertNotIn('name="action_propose_entries"', archs[self.direction])
