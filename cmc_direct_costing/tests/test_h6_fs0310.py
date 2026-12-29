"""FS-0310 - special order, minimum price, three price levels, share of the sales below the full cost.

Contract: ``h6_common`` §1 and §4; the engine figures with typed inputs are already in ``test_acc_fs0310``. Here the same order goes
through the document, its inputs come from the margin run and from the capacity analysis, and the messages are those of the
spec. P1: 10,000 units at 50, variable 30, practical capacity 12,000; order at 36 with 3,000 of dedicated set-up.
"""

from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .h3_common import APPROVED_MSG, DAY
from .h6_common import H6Case

NOT_FULL_COST = "The price covers the relevant costs but not the full cost: acceptable only as an incremental order, not as a list price"


class Fs0310Case(H6Case):
    def _order(self, propose=True, **vals):
        """The order of 1,500 units with every figure typed."""
        vals = {
            "volume": 1500, "quote_price": 36, "variable_unit": 30, "incremental_cost": 3000, "capacity_qty": 12000, "committed_qty": 10000,
            "displaced_mc_unit": 20, "full_cost_unit": 42, "markup_pct": 15, "center_id": False, "product_id": self.products["P1"].id, **vals,
        }
        decision = self._decision("special_order", alternatives=(), **vals)
        if propose:
            decision.action_propose_entries()
        return decision

    def _sourced(self, **vals):
        """The same order with only what the Analyst types: the rest comes from the run and from the capacity."""
        run = self._margin_run(self._object_lines(date(2026, 11, 10), "product_id", self.products["P1"], (10000, 500000, 300000, 60000)))
        empty = dict.fromkeys(("variable_unit", "capacity_qty", "committed_qty", "displaced_mc_unit", "full_cost_unit", "markup_pct"), 0)
        # one analysis per center and period: created only when the test brings none
        if "capacity_analysis_id" not in vals:
            vals["capacity_analysis_id"] = self._capacity(12000, 10000).id
        return self._order(**{**empty, "margin_run_id": run.id, **vals})

    def _levels(self, decision, user=None):
        return self._as(user or self.direction, decision)._cmc_price_levels()

    def _accepted(self, volume, price, **vals):
        """An order approved with «accept» as its outcome, through the whole workflow."""
        decision = self._computed(self._order(volume=volume, quote_price=price, capacity_qty=100000, **vals))
        return self._approved(decision, self._other(decision))

    def _submit_order(self, accept=True, **vals):
        decision = self._computed(self._order(**{"period_revenue": 1250000, **vals}))
        return self._submitted(decision, self._other(decision) if accept else self._current(decision))

    def _notified(self, decision, text):
        messages = self.env["mail.message"].search([("model", "=", "cmc.decision"), ("res_id", "=", decision.id)])
        return messages.filtered(lambda message: text in str(message.body)).notified_partner_ids


@tagged("post_install", "-at_install")
class TestH6Fs0310Criteria(Fs0310Case):
    def test_ac01_order_within_the_capacity(self):
        # FS-0310 AC-01 / §7.1 step 1: 30, 20, 12,000 and 10,000 are proposed; 1,500 x 6 - 3,000 = +6,000: accept
        decision = self._sourced()
        self.assertRecordValues(decision, [{"variable_unit": 30.0, "displaced_mc_unit": 20.0, "capacity_qty": 12000.0, "committed_qty": 10000.0}])
        self._computed(decision)
        self.assertRecordValues(decision, [{"differential": 6000.0, "displaced_qty": 0.0, "verdict": "alternative", "price_advice": "accept"}])
        self.assertEqual(self._rows(decision), [
            ("source_cost", 0.0, 3000.0), ("source_cost", 0.0, 45000.0), ("source_revenue", 0.0, 54000.0),
        ])
        self._assert_document(decision)

    def test_ac02_minimum_price(self):
        # FS-0310 AC-02: 30 + 3,000 / 1,500
        self.assertAlmostEqual(self._computed(self._sourced()).min_price, 32.0, places=2)

    def test_ac03_order_beyond_the_capacity(self):
        # FS-0310 AC-03: the same order at 3,000 units: 1,000 displaced x 20, -5,000, minimum 37.67: reject or reprice
        decision = self._computed(self._sourced())
        decision.action_reset_to_draft()
        decision.volume = 3000
        self._computed(decision)
        self.assertRecordValues(decision, [{
            "displaced_qty": 1000.0, "displaced_cost": 20000.0, "differential": -5000.0, "verdict": "current", "price_advice": "reprice",
        }])
        self.assertAlmostEqual(decision.min_price, 37.67, places=2)
        self.assertIn(("opportunity_cost", 0.0, 20000.0), self._rows(decision))
        self._assert_document(decision)

    def test_ac04_three_price_levels(self):
        # FS-0310 AC-04, read by the Direction: 32.00, 42.00, 42 x 1.15 = 48.30, the offer in between; 42 comes from the full costing
        self._hook("_cmc_full_cost_unit", 42.0)
        decision = self._computed(self._sourced(markup_pct=15))
        levels = self._levels(decision)
        self.assertEqual([level["key"] for level in levels], ["min", "offered", "full", "target"])
        for level, price in zip(levels, (32.0, 36.0, 42.0, 48.3), strict=True):
            with self.subTest(level["key"]):
                self.assertTrue(level["available"])
                self.assertAlmostEqual(level["price"], price, places=2)

    def test_ac05_price_between_minimum_and_full_cost(self):
        # FS-0310 AC-05
        decision = self._computed(self._order())
        self.assertIn(NOT_FULL_COST, decision.price_warning or "")
        self.assertEqual(decision.price_advice, "accept")

    def test_ac06_price_below_the_variable_cost(self):
        # FS-0310 AC-06: 29 against 30: reject, whatever the quantity
        decision = self._computed(self._order(quote_price=29))
        self.assertIn(
            "The offered price (29.00) does not cover the variable cost (30.00): every unit sold reduces the profit", decision.price_warning or "",
        )
        self.assertRecordValues(decision, [{"price_advice": "reject", "verdict": "current"}])

    def test_ac07_share_of_the_sales_below_the_full_cost(self):
        # FS-0310 AC-07: 96,000 approved + 54,000 of this order on 1,250,000 = 12% against 10%: the Controller is told
        self.assertEqual(self.company.cmc_below_full_cost_threshold, 10.0)
        self._accepted(2400, 40)
        decision = self._submit_order()
        message = "The sales below the full cost reach 12% of the revenue of the period (threshold 10%)"
        self.assertRecordValues(decision, [{"document_state": "evaluation", "below_cost_share": 12.0}])
        self.assertIn(message, decision.below_cost_warning or "")
        # the message has no figure: center managers read the chatter, the share is of the whole company
        self.assertFalse(self._notified(decision, "12%"))
        notified = self._notified(decision, "The sales below the full cost exceed the threshold of the company")
        self.assertIn(self.controller.partner_id, notified)
        self.assertNotIn(self.controller_b.partner_id, notified)

    def test_ac08_full_cost_not_available(self):
        # FS-0310 AC-08: no full costing: two levels are missing, not zero; the minimum stays
        decision = self._computed(self._sourced(markup_pct=15))
        levels = {level["key"]: level for level in self._levels(decision)}
        for key in ("full", "target"):
            with self.subTest(key):
                self.assertFalse(levels[key]["available"])
                self.assertIs(levels[key]["price"], False)
        self.assertAlmostEqual(levels["min"]["price"], 32.0, places=2)
        self.assertFalse(decision.price_warning)
        self._submitted(decision, self._other(decision))
        self.assertIn("Not available", self._text(decision))


@tagged("post_install", "-at_install")
class TestH6Fs0310Rules(Fs0310Case):
    # ---- proposal ----------------------------------------------------------------------

    def test_typed_values_are_kept(self):
        # §4: the proposal fills the gaps, the Analyst knows better about the rest
        decision = self._sourced(variable_unit=31, committed_qty=9000)
        self.assertRecordValues(decision, [{"variable_unit": 31.0, "displaced_mc_unit": 20.0, "capacity_qty": 12000.0, "committed_qty": 9000.0}])

    def test_capacity_in_hours(self):
        # the capacity is measured in the driver of the center: 6,000 h at 0.5 h a unit are 12,000 units
        decision = self._sourced(capacity_analysis_id=self._capacity(6000, 5000).id, capacity_per_unit=0.5)
        self.assertRecordValues(decision, [{"capacity_qty": 12000.0, "committed_qty": 10000.0}])

    def test_markup_of_the_product_family(self):
        # FS-0310 §6: default mark-up per family, inherited by the sub-families; a typed one wins
        self.family_2.with_company(self.company).cmc_target_markup_pct = 15
        self.products["P1"].categ_id = self.env["product.category"].create({"name": "H6 F2 child", "parent_id": self.family_2.id})
        self.assertEqual(self._sourced(full_cost_unit=42).markup_pct, 15.0)
        self.assertEqual(self._order(markup_pct=20).markup_pct, 20.0)

    def test_order_opened_from_an_offer_check(self):
        # cmc_full_costing_decision creates the order without proposing: it computes as today and becomes a document afterwards
        decision = self._computed(self._order(propose=False))
        self.assertEqual(decision.differential, 6000.0)
        self.assertFalse(decision.entry_ids)
        decision.action_reset_to_draft()
        decision.action_propose_entries()
        self._computed(decision)
        self._assert_document(decision)

    # ---- advice and warnings -----------------------------------------------------------

    def test_price_equal_to_the_variable_cost(self):
        # FS-0310 §7.2 «price <= v»: the boundary is refused as well
        self.assertEqual(self._computed(self._order(quote_price=30)).price_advice, "reject")

    def test_price_at_the_minimum(self):
        # at 32.00 the order earns nothing: not to be accepted as it is
        decision = self._computed(self._order(quote_price=32))
        self.assertEqual(decision.differential, 0.0)
        self.assertEqual(decision.price_advice, "reprice")

    def test_price_at_the_full_cost(self):
        self.assertFalse(self._computed(self._order(quote_price=42)).price_warning)

    def test_price_below_the_minimum_does_not_cover_the_relevant_costs(self):
        # FS-0310 §7.2: «covers the relevant costs» is said from the minimum up; at 31 it would be false
        decision = self._computed(self._order(quote_price=31))
        self.assertEqual(decision.price_advice, "reprice")
        self.assertNotIn("covers the relevant costs", decision.price_warning or "")

    # ---- share below the full cost -----------------------------------------------------

    def test_threshold_is_exceeded_not_reached(self):
        # FS-0310 §7.2 «> threshold»: 71,000 + 54,000 on 1,250,000 is exactly 10%
        self._accepted(1775, 40)
        decision = self._submit_order()
        self.assertEqual(decision.below_cost_share, 10.0)
        self.assertFalse(decision.below_cost_warning)
        self.company.cmc_below_full_cost_threshold = 9
        self.assertIn("threshold 9%", self._submit_order().below_cost_warning or "")

    def test_what_does_not_count_in_the_share(self):
        # accepted, below the full cost, this month, this company: everything else stays out
        self._accepted(2400, 50)
        self._accepted(2400, 40, date=date(2026, 12, 10))
        self._accepted(2400, 40, full_cost_unit=0)
        refused = self._computed(self._order(volume=2400, quote_price=40, capacity_qty=100000))
        self._approved(refused, self._current(refused))
        waiting = self._computed(self._order(volume=2400, quote_price=40, capacity_qty=100000))
        self._submitted(waiting, self._other(waiting))
        self.direction_b.group_ids |= self.env.ref("cmc_direct_costing.group_cmc_decision_approver")
        other_company = self._computed(self._order(
            user=self.analyst_b, company_id=self.company_b.id, product_id=False,
            center_id=self._center("H6 center B", company=self.company_b).id, volume=2400, quote_price=40, capacity_qty=100000,
        ))
        self._submitted(other_company, self._other(other_company))
        self._as(self.direction_b, other_company).action_approve("Fine")
        decision = self._submit_order()
        self.assertAlmostEqual(decision.below_cost_share, 4.32, places=2)
        self.assertFalse(decision.below_cost_warning)

    def test_archived_order_still_counts(self):
        # filing the document does not cancel the sale
        self._accepted(2400, 40).action_archive_decision()
        self.assertEqual(self._submit_order().below_cost_share, 12.0)

    def test_revised_order_counts_once(self):
        # 150,000 revised at the same price is 12%, not 24%; once approved, the next order adds to the revision only
        original = self._accepted(4000, 37.5, period_revenue=1250000)
        revision = self._as(self.analyst, self.env["cmc.decision"]).browse(original.action_create_revision()["res_id"])
        self._computed(revision)
        self._submitted(revision, self._other(revision))
        self.assertEqual(revision.below_cost_share, 12.0)
        self._as(self.direction, revision).action_approve("Same terms, new dates")
        self.assertAlmostEqual(self._submit_order().below_cost_share, 16.32, places=2)

    def test_order_not_accepted_or_without_revenue(self):
        # an order proposed for rejection adds no sale; without the revenue of the period there is no share
        self._accepted(2400, 40)
        refused, unknown = self._submit_order(accept=False), self._submit_order(period_revenue=0)
        self.assertAlmostEqual(refused.below_cost_share, 7.68, places=2)
        for decision in (refused, unknown):
            self.assertFalse(decision.below_cost_warning)
        self.assertEqual(unknown.below_cost_share, 0.0)

    def test_back_to_draft_clears_the_share(self):
        self._accepted(2400, 40)
        decision = self._submit_order()
        decision.action_back_to_draft()
        self.assertRecordValues(decision, [{"below_cost_share": 0.0, "below_cost_warning": False}])

    def test_threshold_in_the_settings(self):
        # FS-0310 §6: the parameter is reachable
        settings = self.env["res.config.settings"].create({"cmc_below_full_cost_threshold": 8})
        settings.execute()
        self.assertEqual(self.company.cmc_below_full_cost_threshold, 8.0)

    # ---- document ----------------------------------------------------------------------

    def test_document_and_print(self):
        # FS-0310 §3: approved by the Direction; the levels printed are those signed
        decision = self._computed(self._order())
        self._approved(decision, self._other(decision))
        results = decision.snapshot["results"]
        self.assertEqual((results["min_price"], results["target_price"]), (32.0, 48.3))
        self._assert_refused(UserError, APPROVED_MSG, lambda: decision.write({"quote_price": 40}))
        text = self._text(decision)
        for expected in ("H6 P1", "32.00", "36.00", "42.00", "48.30", NOT_FULL_COST):
            with self.subTest(expected):
                self.assertIn(expected, text)

    def test_messages_in_italian(self):
        # FS-0310 AC-05 / AC-06 / AC-07: the wording of the spec, with the Italian decimals
        for vals, expected in (
            ({}, "Il prezzo copre i costi rilevanti ma non il costo pieno: accettabile solo come ordine incrementale, non come prezzo di listino"),
            ({"quote_price": 29}, "Il prezzo offerto (29,00) non copre il costo variabile (30,00): ogni unità venduta riduce l'utile"),
        ):
            with self.subTest(expected):
                self.assertIn(expected, self._computed(self._italian(self._order(**vals))).price_warning or "")
        self._accepted(2400, 40)
        decision = self._computed(self._italian(self._order(period_revenue=1250000)))
        self._submitted(decision, self._other(decision))
        self.assertIn(
            "Le vendite sotto il costo pieno raggiungono il 12% del fatturato del periodo (soglia 10%)", decision.below_cost_warning or "",
        )

    def test_queries_do_not_grow_with_the_accepted_orders(self):
        # the share reads the orders of the month in one go: 12 more of them cost the same submission
        for _index in range(2):
            self._accepted(100, 40)
        small, big = (self._complete(self._computed(self._order(period_revenue=1250000))) for _index in range(2))
        for decision in (small, big):
            decision.proposed_alternative_id = self._other(decision)
        budget = self._queries(small.action_submit)
        for _index in range(12):
            self._accepted(100, 40)
        self.assertLessEqual(self._queries(big.action_submit), budget + 5)


@tagged("post_install", "-at_install")
class TestH6Fs0310Security(Fs0310Case):
    def test_only_the_analyst_prepares(self):
        # FS-0310 §3: the Direction consults the levels and prepares nothing
        decision = self._computed(self._order())
        self.assertTrue(self._levels(decision, user=self.reader))
        decision.action_reset_to_draft()
        for user in (self.direction, self.responsible, self.outsider):
            with self.subTest(user.login), self.assertRaises(AccessError):
                self._as(user, decision).action_propose_entries()
        with self.assertRaises(AccessError):
            self._levels(decision, user=self.outsider)

    def test_outputs_are_not_typed(self):
        # the share and the advice are written by the engine, not even by the Controller
        decision = self._order()
        for fname, value in (("price_advice", "accept"), ("below_cost_share", 1.0), ("below_cost_warning", "x")):
            with self.subTest(fname), self.assertRaises(UserError):
                self._as(self.controller, decision).write({fname: value})

    def test_another_company(self):
        # neither the run nor the capacity of another company feed the order
        run = self._margin_run(self._object_lines(date(2026, 11, 10), "product_id", self.products["P1"], (10000, 500000, 300000, 60000)))
        for vals in ({"margin_run_id": run.id}, {"capacity_analysis_id": self._capacity(12000, 10000).id}):
            with self.subTest(list(vals)), self.assertRaises(UserError):
                self._as(self.analyst_b, self.env["cmc.decision"]).create({
                    "name": "B", "decision_type": "special_order", "date": DAY, "company_id": self.company_b.id, "volume": 1, **vals,
                }).action_propose_entries()

    def test_form(self):
        # the Analyst fills the order in the form
        Decision = self._as(self.analyst, self.env["cmc.decision"]).with_context(default_decision_type="special_order")
        customer = self.env["res.partner"].create({"name": "Gamma"})
        with Form(Decision) as form:
            form.name = "Order of Gamma"
            form.product_id = self.products["P1"]
            form.partner_id = customer
            form.volume = 1500
            form.quote_price = 36
            form.variable_unit = 30
            form.incremental_cost = 3000
            form.capacity_qty = 12000
            form.committed_qty = 10000
            form.period_revenue = 1250000
        self._computed(form.record)
        self.assertEqual(form.record.differential, 6000.0)
