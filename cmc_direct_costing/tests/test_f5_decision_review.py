"""Review of the decisions (RN-157, RN-158 and following): figures of the current source, period of the source, approvals, mix gap."""

import random
from datetime import date
from fractions import Fraction
from itertools import product as cartesian

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import BaseCase, Form, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from ..models import cmc_mix_solver as solver
from .h3_common import DAY
from .test_h3_fs0306 import A, B
from .test_h6_fs0310 import Fs0310Case

# variable cost per unit of P1 and X, over 10,000 units each
VARIABLE = {"P1": 28, "X": 30}


class SourceCase(Fs0310Case):
    def _two_products_run(self, month=11, variable=None, compute=True):
        variable = variable or VARIABLE
        day = date(2026, month, 10)
        lines = []
        for code, unit in variable.items():
            lines += self._object_lines(day, "product_id", self.products[code], (10000, 500000, unit * 10000, 60000))
        return self._margin_run(lines, month=month, compute=compute)

    def _proposed(self, **vals):
        """Offer of 1,000 units at 29, inside the capacity: P1 costs 28 a unit, P2 (code X) 30."""
        if "margin_run_id" not in vals:
            vals["margin_run_id"] = self._two_products_run().id
        empty = dict.fromkeys(("variable_unit", "capacity_qty", "committed_qty", "displaced_mc_unit", "full_cost_unit", "markup_pct"), 0)
        vals = {
            **empty, "volume": 1000, "quote_price": 29, "incremental_cost": 0, "product_id": self.products["P1"].id,
            "capacity_analysis_id": vals.get("capacity_analysis_id") or self._capacity(100000, 10000).id, **vals,
        }
        return self._order(**vals)

    def _verdict(self, decision, variable, differential, advice):
        self._computed(decision)
        self.assertRecordValues(decision, [{"variable_unit": variable, "differential": differential, "price_advice": advice}])


@tagged("post_install", "-at_install")
class TestSourceOfTheFigures(SourceCase):
    def test_switch_product_and_back(self):
        decision = self._proposed()
        self._verdict(decision, 28.0, 1000.0, "accept")
        decision.action_reset_to_draft()
        decision.product_id = self.products["X"]
        self.assertFalse(decision.variable_unit)
        decision.action_confirm_unit_capacity()
        self._verdict(decision, 30.0, -1000.0, "reject")
        decision.action_reset_to_draft()
        decision.product_id = self.products["P1"]
        decision.action_confirm_unit_capacity()
        self._verdict(decision, 28.0, 1000.0, "accept")

    def test_switch_in_the_form(self):
        decision = self._proposed()
        with Form(self._as(self.analyst, decision)) as form:
            form.product_id = self.products["X"]
        decision.action_confirm_unit_capacity()
        self._verdict(decision, 30.0, -1000.0, "reject")

    def test_new_decision_in_the_form(self):
        run = self._two_products_run()
        with Form(self._as(self.analyst, self.env["cmc.decision"]).with_context(default_decision_type="special_order")) as form:
            form.name = "Order"
            form.product_id = self.products["P1"]
            form.margin_run_id = run
            form.capacity_analysis_id = self._capacity(100000, 10000)
            form.volume = 1000
            form.quote_price = 29
        decision = form.record
        decision.action_propose_entries()
        self._verdict(decision, 28.0, 1000.0, "accept")
        decision.action_reset_to_draft()
        decision.product_id = self.products["X"]
        decision.action_confirm_unit_capacity()
        self._verdict(decision, 30.0, -1000.0, "reject")

    def test_typed_figures_belong_to_their_product(self):
        decision = self._proposed(variable_unit=25, committed_qty=9000, capacity_per_unit=0.5)
        decision.product_id = self.products["X"]
        self.assertEqual(decision.variable_unit, 0.0)
        with self.assertRaisesRegex(UserError, "Capacity per Unit"):
            decision.action_compute()
        decision.action_confirm_unit_capacity()
        self._verdict(decision, 30.0, -1000.0, "reject")
        self.assertEqual(decision.committed_qty, 10000.0)
        decision.action_reset_to_draft()
        decision.write({"product_id": self.products["P1"].id, "variable_unit": 27, "committed_qty": 8000,
                        "capacity_per_unit": 1})
        self._verdict(decision, 27.0, 2000.0, "accept")
        self.assertEqual(decision.committed_qty, 8000.0)

    def test_change_of_run_keeps_the_typed_figures(self):
        decision = self._proposed()
        other = self._two_products_run(month=10, variable={"P1": 26, "X": 30})
        decision.margin_run_id = other
        self.assertFalse(decision.variable_unit)
        self.assertEqual(decision.capacity_qty, 100000.0)
        self._verdict(decision, 26.0, 3000.0, "accept")
        decision.action_reset_to_draft()
        decision.variable_unit = 25
        decision.margin_run_id = self._two_products_run(month=9, variable={"P1": 27, "X": 30})
        self._verdict(decision, 25.0, 4000.0, "accept")

    def test_no_run_no_variable_cost(self):
        decision = self._proposed()
        decision.margin_run_id = False
        with self.assertRaisesRegex(UserError, "Unit Variable Cost"):
            decision.action_compute()

    def test_change_of_capacity(self):
        decision = self._proposed()
        decision.capacity_analysis_id = self._capacity(20000, 19500, center=self._center("Assembly"))
        self._computed(decision)
        self.assertRecordValues(decision, [{"capacity_qty": 20000.0, "committed_qty": 19500.0, "displaced_qty": 500.0}])
        decision.action_reset_to_draft()
        decision.capacity_per_unit = 0.5
        self._computed(decision)
        self.assertRecordValues(decision, [{"capacity_qty": 40000.0, "committed_qty": 39000.0}])

    def test_a_typed_zero_is_a_value(self):
        decision = self._proposed()
        decision.committed_qty = 0
        self._computed(decision)
        self.assertEqual(decision.committed_qty, 0.0)

    def test_no_full_cost_for_the_new_product(self):
        p1 = self.products["P1"]
        self.patch(self.registry["cmc.decision"], "_cmc_full_cost_unit", lambda d: 42.0 if d.product_id == p1 else 0.0)
        p1.categ_id.with_company(self.company).cmc_target_markup_pct = 15
        self.products["X"].categ_id = self.env["product.category"].create({"name": "No mark-up"})
        decision = self._proposed()
        self.assertRecordValues(decision, [{"full_cost_unit": 42.0, "markup_pct": 15.0}])
        decision.product_id = self.products["X"]
        decision.action_confirm_unit_capacity()
        self._computed(decision)
        self.assertRecordValues(decision, [{"full_cost_unit": 0.0, "markup_pct": 0.0, "has_target_price": False}])
        levels = {level["key"]: level for level in self._levels(decision)}
        self.assertFalse(levels["full"]["available"])
        self.assertFalse(levels["target"]["available"])

    def test_copy_and_revision_keep_the_origin(self):
        decision = self._proposed(committed_qty=9000)
        copy = self._as(self.analyst, decision).copy()
        approved = self._approved(self._computed(decision), self._other(decision))
        revision = self._as(self.analyst, self.env["cmc.decision"]).browse(
            self._as(self.analyst, approved).action_create_revision()["res_id"])
        other = self._two_products_run(month=10, variable={"P1": 26, "X": 30})
        for new in (copy, revision):
            new.margin_run_id = other
            new.action_propose_entries()
            self.assertRecordValues(new, [{"variable_unit": 26.0, "committed_qty": 9000.0}])

    def test_copy_on_another_product(self):
        decision = self._proposed(variable_unit=25)
        copy = self._as(self.analyst, decision).copy({"product_id": self.products["X"].id})
        copy.action_confirm_unit_capacity()
        copy.action_propose_entries()
        self.assertEqual(copy.variable_unit, 30.0)

    def test_the_origin_is_the_engines(self):
        decision = self._proposed()
        forged = {"variable_unit": "typed"}
        with self.assertRaises(UserError):
            self._as(self.analyst, decision).write({"figure_origins": forged})
        with self.assertRaises(UserError):
            self._decision("special_order", figure_origins=forged)
        with self.assertRaises(UserError):
            self._as(self.analyst, self.env["cmc.decision"]).with_context(default_figure_origins=forged).create(
                {"name": "Forged", "company_id": self.company.id})
        decision.action_compute()
        decision.action_reset_to_draft()
        decision.margin_run_id = False
        self.assertFalse(decision.variable_unit, "the reset keeps the origins")


@tagged("post_install", "-at_install")
class TestSourceOfTheUnitCosts(SourceCase):
    def setUp(self):
        super().setUp()
        units = {self.products["P1"]: 8, self.products["X"]: 20}
        self.patch(self.registry["cmc.decision"], "_cmc_component_costs", lambda d: [
            {"name": "Variable cost", "unit_cost": units[d.product_id], "cost_behavior": "variable"},
        ] if d.product_id in units else [])

    def _make_or_buy(self, **vals):
        decision = self._decision(
            "make_or_buy", alternatives=(), product_id=self.products["P1"].id, volume=1000, buy_price_unit=16, **vals)
        decision.action_propose_entries()
        return decision

    def test_switch_product_and_back(self):
        decision = self._make_or_buy(reference_qty=4000)
        self._computed(decision)
        self.assertEqual(decision.differential, -8000.0)
        decision.action_reset_to_draft()
        decision.env["cmc.decision.unit.cost"].create(
            {"decision_id": decision.id, "name": "Transport", "side": "buy", "unit_cost": 1})
        with Form(self._as(self.analyst, decision)) as form:
            form.product_id = self.products["X"]
        self.assertFalse(decision.unit_cost_ids)
        self.assertFalse(decision.reference_qty)
        self._computed(decision)
        self.assertEqual(decision.unit_cost_ids.mapped("unit_cost"), [20.0])
        self.assertRecordValues(decision, [{"differential": 4000.0, "reference_qty": 1000.0}])
        decision.action_reset_to_draft()
        decision.product_id = self.products["P1"]
        self._computed(decision)
        self.assertEqual(decision.differential, -8000.0)

    def test_rows_of_the_same_call_stay(self):
        decision = self._make_or_buy()
        row = decision.unit_cost_ids
        decision.write({"product_id": self.products["X"].id, "unit_cost_ids": [
            Command.update(row.id, {"unit_cost": 12}), Command.create({"name": "Transport", "side": "buy", "unit_cost": 1})]})
        self.assertEqual(sorted(decision.unit_cost_ids.mapped("unit_cost")), [1.0, 12.0])

    def test_no_cost_for_the_new_product(self):
        decision = self._make_or_buy()
        decision.product_id = self.products["A"]
        with self.assertRaisesRegex(UserError, "internal costs"):
            decision.action_compute()


@tagged("post_install", "-at_install")
class TestPeriodOfTheSource(SourceCase):
    WARNING = "The amounts cover 1 month(s), the horizon is 12 month(s)"

    def test_warning_on_screen_document_and_print(self):
        decision = self._drop(self._cinquini(), [self.products["B"]], horizon_periods=12)
        self._computed(decision)
        self.assertIn(self.WARNING, decision.period_warning or "")
        self.assertEqual(decision.differential, -decision.lost_margin, "the figures are not scaled")
        self.assertIn(self.WARNING, self._text(decision))
        self._submitted(decision, self._other(decision))
        self.assertIn(self.WARNING, decision.sudo().snapshot["period_warning"])

    def test_no_warning_on_the_same_period(self):
        decision = self._drop(self._cinquini(), [self.products["B"]], horizon_periods=1)
        self._computed(decision)
        self.assertFalse(decision.period_warning)
        self.assertNotIn("The amounts cover", self._text(decision))

    def test_an_order_happens_once(self):
        # unit figures of one order: neither the warning nor a multiplied amount
        self.company.cmc_decision_approval_threshold = 10000
        decision = self._submitted(self._computed(self._proposed(horizon_periods=12)))
        self.assertFalse(decision.period_warning)
        self.assertEqual(decision.approval_required, 1)

    def test_the_warning_follows_a_horizon_changed_on_a_computed_draft(self):
        decision = self._drop(self._cinquini(), [self.products["B"]], horizon_periods=1)
        self._computed(decision)
        lost = decision.lost_margin
        self._as(self.analyst, decision).horizon_periods = 12
        self.assertIn(self.WARNING, decision.period_warning or "")
        self.assertEqual((decision.state, decision.lost_margin), ("done", lost))

    def test_second_approval_on_the_amount_of_the_horizon(self):
        decision = self._drop(self._cinquini(), [self.products["B"]], horizon_periods=12)
        self._computed(decision)
        self.company.cmc_decision_approval_threshold = abs(decision.differential) * 2
        self._submitted(decision, self._other(decision))
        self.assertEqual(decision.approval_required, 2)

    def test_a_short_horizon_never_lowers_the_amount(self):
        decision = self._drop(self._cinquini(), [self.products["B"]], horizon_periods=1)
        self._computed(decision)
        decision.with_context(cmc_run_state=CMC_RUN_STATE).write({"source_months": 2})
        self.assertEqual(decision._cmc_amount_at_stake(), abs(decision.differential))


@tagged("post_install", "-at_install")
class TestApprovals(SourceCase):
    def test_second_approval_of_a_mix(self):
        self.company.cmc_decision_approval_threshold = 50000
        decision = self._as(self.analyst, self.env["cmc.decision"]).create({
            "name": "Mix", "decision_type": "mix", "date": DAY, "company_id": self.company.id, "center_id": self.workshop.id,
            "horizon_periods": 12, "horizon_start": DAY, "assumptions": "600 machine hours", "resource_available": 600,
            "mix_line_ids": [Command.create(dict(line)) for line in (A, B)],
        })
        self._alternative(decision, "Optimal mix")
        decision.action_compute()
        self.assertGreaterEqual(decision.mix_total_mc, 50000)
        self.assertEqual(self._submitted(decision).approval_required, 2)

    def test_not_enough_approvers(self):
        self.company.cmc_decision_approval_threshold = 1
        self.env.ref("cmc_direct_costing.group_cmc_decision_approver").user_ids = [Command.set(self.direction.ids)]
        decision = self._complete(self._gain(5000))
        with self.assertRaisesRegex(UserError, "2 approvals.* 1 user"):
            decision.action_submit()
        self.assertEqual(decision.document_state, "draft")


class TestMixGap(BaseCase):
    def test_declared_gap_against_brute_force(self):
        # positive margins with a wide common step, one negative margin with a minimum demand off that step
        rng = random.Random(157)
        for case in range(800):
            size = rng.randint(3, 4)
            values = [Fraction(rng.randint(2, 12) * 7) for _j in range(size - 1)]
            values.append(-Fraction(rng.randint(1, 400), 10))
            lower = [Fraction(0)] * (size - 1) + [Fraction(rng.randint(1, 4))]
            upper = [Fraction(rng.randint(2, 9)) for _j in range(size - 1)] + [lower[-1] + 2]
            rows = []
            for _i in range(rng.randint(1, 2)):
                coefs = [Fraction(rng.randint(2, 19)) for _j in range(size)]
                rows.append((coefs, coefs[-1] * lower[-1] + rng.randint(10, 80)))
            limit = rng.randint(1, 6)

            def worth(quantities):
                return sum(v * q for v, q in zip(values, quantities, strict=True))

            best = max(
                worth(mix) for mix in cartesian(*(range(int(low), int(high) + 1) for low, high in zip(lower, upper, strict=True)))
                if all(sum(a * q for a, q in zip(coefs, mix, strict=True)) <= capacity for coefs, capacity in rows)
            )
            found, gap = solver.solve_integer(values, rows, lower, upper, limit)
            self.assertLessEqual(best - worth(found), gap, "case %s" % case)
