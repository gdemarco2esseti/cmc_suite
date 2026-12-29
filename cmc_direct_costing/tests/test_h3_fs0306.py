"""FS-0306 - product mix under constraints: one resource, revenue cap, several resources, integer quantities.

Contract: ``h3_common`` §2. The single-resource decision of ``test_wp10_mix`` keeps its results.
"""

from datetime import date
from itertools import product as cartesian

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .h3_common import DAY, H3Case

UNLIMITED = {"no_max_demand": True}
A = {"name": "A", "price_unit": 800, "variable_unit": 600, **UNLIMITED}
B = {"name": "B", "price_unit": 950, "variable_unit": 700, **UNLIMITED}


class Fs0306Case(H3Case):
    def _mix(self, products, resources, user=None, **vals):
        """`resources`: {name: (capacity, [consumption per product, None = not typed])}."""
        decision = self._as(user or self.analyst, self.env["cmc.decision"]).create({
            "name": "Outboards Q1 2027", "decision_type": "mix", "date": DAY, "company_id": self.company.id,
            "mix_line_ids": [(0, 0, {"sequence": index, **line}) for index, line in enumerate(products)], **vals,
        })
        lines = decision.mix_line_ids.sorted("sequence")
        for name, (capacity, consumptions) in resources.items():
            resource = decision.env["cmc.decision.mix.resource"].create({"decision_id": decision.id, "name": name, "capacity": capacity})
            decision.env["cmc.decision.mix.consumption"].create([
                {"decision_id": decision.id, "mix_line_id": line.id, "resource_id": resource.id, "quantity": quantity}
                for line, quantity in zip(lines, consumptions, strict=True) if quantity is not None
            ])
        return decision

    def _machine(self, a=None, b=None, capacity=600, **vals):
        return self._mix([{**A, **(a or {})}, {**B, **(b or {})}], {"Machine hours": (capacity, [2, 5])}, **vals)

    def _two(self, **vals):
        return self._mix([A, B], {"Machine hours": (600, [2, 5]), "Assembly hours": (150, [1, 0.5])}, **vals)

    def _quantities(self, decision):
        return {row.mix_line_id.name: row.planned_qty for row in decision.mix_result_ids}

    def _resource(self, decision, name):
        return decision.mix_resource_result_ids.filtered(lambda row: row.resource_id.name == name)


@tagged("post_install", "-at_install")
class TestH3Fs0306Criteria(Fs0306Case):
    def test_ac01_one_scarce_resource(self):
        # FS-0306 AC-01: 100 per hour before 50 per hour: A 300, B 0, 60,000
        decision = self._machine()
        decision.action_compute()
        rows = decision.mix_result_ids.sorted("rank")
        self.assertEqual([(row.mix_line_id.name, row.ranking_value, row.planned_qty) for row in rows], [("A", 100.0, 300.0), ("B", 50.0, 0.0)])
        self.assertEqual(decision.mix_total_mc, 60000.0)
        self.assertRecordValues(self._resource(decision, "Machine hours"), [
            {"capacity": 600.0, "used_qty": 600.0, "saturation": 100.0, "shadow_price": 100.0},
        ])

    def test_ac02_comparison_with_the_ranking_by_margin_ratio(self):
        # FS-0306 AC-02 / §8.1: B first (26.3%) makes 120 units and 30,000; the optimum gains 30,000
        decision = self._machine()
        decision.action_compute()
        self.assertRecordValues(decision, [{"mix_pct_mc": 30000.0, "mix_pct_gain": 30000.0}])

    def test_ac03_maximum_demand(self):
        # FS-0306 AC-03: A 200 (400 h), B 40 (200 h), 50,000; one more hour goes to B
        decision = self._machine(a={"no_max_demand": False, "max_demand": 200})
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 200.0, "B": 40.0})
        self.assertEqual(decision.mix_total_mc, 50000.0)
        self.assertEqual(self._resource(decision, "Machine hours").shadow_price, 50.0)

    def test_ac04_minimum_demands_that_fill_the_capacity(self):
        # FS-0306 AC-04: 300 + 300 = 600 h
        decision = self._machine(a={"min_demand": 150}, b={"min_demand": 60})
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 150.0, "B": 60.0})
        self.assertEqual(decision.mix_total_mc, 45000.0)
        self.assertEqual(self._resource(decision, "Machine hours").saturation, 100.0)

    def test_ac05_minimum_demands_beyond_the_capacity(self):
        # FS-0306 AC-05: 420 + 300 = 720 h against 600
        decision = self._machine(a={"min_demand": 210}, b={"min_demand": 60})
        with self.assertRaisesRegex(UserError, r"minimum demands require 720.*Machine hours.*against 600.*no feasible mix"):
            decision.action_compute()
        self.assertEqual(decision.state, "draft")

    def test_ac06_revenue_cap(self):
        # FS-0306 AC-06: 0.50 per euro of revenue before 0.30: 16,000,000 of B, 8,000,000
        decision = self._mix([
            {"name": "A", "price_unit": 10, "variable_unit": 7, **UNLIMITED},
            {"name": "B", "price_unit": 1, "variable_unit": 0.5, **UNLIMITED},
        ], {}, revenue_cap=16000000.0)
        decision.action_compute()
        rows = decision.mix_result_ids.sorted("rank")
        self.assertEqual([(row.mix_line_id.name, row.ranking_value) for row in rows], [("B", 0.5), ("A", 0.3)])
        self.assertEqual(self._quantities(decision), {"A": 0.0, "B": 16000000.0})
        self.assertEqual(decision.mix_total_mc, 8000000.0)
        self.assertRecordValues(decision.mix_resource_result_ids, [{"kind": "revenue", "saturation": 100.0, "shadow_price": 0.5}])

    def test_ac07_two_resources_integer(self):
        # FS-0306 AC-07: A 112, B 75, 41,150; 599 h and 149.5 h; the ranking on one resource stops at 30,000
        decision = self._two(integer_quantities=True)
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 112.0, "B": 75.0})
        self.assertRecordValues(decision, [{"mix_total_mc": 41150.0, "mix_single_mc": 30000.0, "mix_single_gain": 11150.0}])
        machine, assembly = self._resource(decision, "Machine hours"), self._resource(decision, "Assembly hours")
        self.assertEqual((machine.used_qty, assembly.used_qty), (599.0, 149.5))
        self.assertAlmostEqual(machine.saturation, 99.8, places=1)
        self.assertAlmostEqual(assembly.saturation, 99.7, places=1)

    def test_ac08_two_resources_continuous(self):
        # FS-0306 AC-08: A 112.5, B 75, 41,250
        decision = self._two()
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 112.5, "B": 75.0})
        self.assertEqual(decision.mix_total_mc, 41250.0)

    def test_ac09_value_of_one_more_hour(self):
        # FS-0306 AC-09, read by the Direction: 37.50 and 125.00, and 37.50 x 600 + 125 x 150 = 41,250
        decision = self._two()
        decision.action_compute()
        seen = self._as(self.direction, decision)
        machine, assembly = self._resource(seen, "Machine hours"), self._resource(seen, "Assembly hours")
        self.assertAlmostEqual(machine.shadow_price, 37.5, places=4)
        self.assertAlmostEqual(assembly.shadow_price, 125.0, places=4)
        self.assertAlmostEqual(machine.shadow_price * 600 + assembly.shadow_price * 150, seen.mix_total_mc, places=2)

    def _from_practical(self, **vals):
        analysis = self.env["cmc.capacity.analysis"].create({
            "center_id": self.workshop.id, "company_id": self.company.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 3, 31),
            "capacity_theoretical": 750, "practical_method": "manual", "capacity_practical": 600,
        })
        decision = self._mix([A, B], {})
        return decision.env["cmc.decision.mix.resource"].create(
            {"decision_id": decision.id, "name": "Machine hours", "capacity_analysis_id": analysis.id, **vals}
        )

    def test_ac10_capacity_change_needs_a_reason(self):
        # FS-0306 AC-10 / §7.1 step 1: 600 from the practical capacity, 650 only with a reason
        resource = self._from_practical()
        self.assertRecordValues(resource, [{"capacity": 600.0, "capacity_practical": 600.0}])
        with self.assertRaisesRegex(ValidationError, "Enter the reason for the capacity change"):
            resource.capacity = 650.0

    def test_ac10_capacity_change_at_creation(self):
        with self.assertRaisesRegex(ValidationError, "Enter the reason for the capacity change"):
            self._from_practical(capacity=650.0)

    def test_ac10_capacity_change_is_tracked(self):
        # FS-0306 §7.2 «register with the original value»
        resource = self._from_practical()
        resource.write({"capacity": 650.0, "capacity_reason": "Saturday shift agreed"})
        self.assertRecordValues(resource, [{"capacity": 650.0, "capacity_practical": 600.0, "capacity_reason": "Saturday shift agreed"}])
        bodies = " ".join(str(body) for body in resource.decision_id.message_ids.mapped("body"))
        for expected in ("600", "650", "Saturday shift agreed"):
            self.assertIn(expected, bodies)
        with self.assertRaises(UserError):
            resource.write({"capacity_practical": 650.0})


@tagged("post_install", "-at_install")
class TestH3Fs0306Rules(Fs0306Case):
    def test_header_resource_gives_the_same_mix(self):
        # a decision made with the header fields and the same one made with a resource row agree
        lines = [{**A, "resource_per_unit": 2, "no_max_demand": False, "max_demand": 200}, {**B, "resource_per_unit": 5}]
        header, rows = self._mix(lines, {}, resource_available=600.0), self._mix(lines, {"Machine hours": (600, [2, 5])})
        (header | rows).action_compute()
        self.assertEqual(self._quantities(header), {"A": 200.0, "B": 40.0})
        self.assertEqual(self._quantities(header), self._quantities(rows))
        self.assertRecordValues(header | rows, [{"mix_total_mc": 50000.0, "resource_used": 600.0}] * 2)

    def test_typed_zero_demand_excludes_the_product(self):
        # «no limit» is explicit: a maximum demand of 0 is still zero units
        decision = self._machine(a={"no_max_demand": False, "max_demand": 0})
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 0.0, "B": 120.0})

    def test_note_with_several_constraints(self):
        # FS-0306 §11
        several, one = self._two(), self._machine()
        (several | one).action_compute()
        self.assertIn("With several constraints a ranking on one ratio does not guarantee the optimum", several.mix_note or "")
        self.assertNotIn("With several constraints", one.mix_note or "")

    def test_resource_and_revenue_cap_together(self):
        # 600 h and 200,000 of revenue: 2a + 5b <= 600, 800a + 950b <= 200,000 -> a 204.76, b 38.10 is the crossing;
        # on the revenue side A gives 0.25 and B 0.2632 per euro, on the hours A wins: the optimum is the
        # crossing (50,476 against 50,000 of A alone)
        decision = self._machine(revenue_cap=200000.0)
        decision.action_compute()
        quantities = self._quantities(decision)
        b = (600 * 400 - 200000) / (5 * 400 - 950)
        self.assertAlmostEqual(quantities["B"], b, places=2)
        self.assertAlmostEqual(quantities["A"], (600 - 5 * b) / 2, places=2)
        self.assertEqual(set(decision.mix_resource_result_ids.mapped("kind")), {"resource", "revenue"})

    def test_minimum_demand_beyond_the_revenue_cap(self):
        decision = self._machine(a={"min_demand": 200}, revenue_cap=100000.0)
        with self.assertRaisesRegex(UserError, "no feasible mix"):
            decision.action_compute()

    def test_negative_margin_only_for_the_minimum_demand(self):
        # FS-0306 §7.2: a loss-making product is made for its minimum demand and no more, and the note says so
        decision = self._machine(b={"name": "Loser", "variable_unit": 1000, "min_demand": 10})
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 275.0, "Loser": 10.0})
        self.assertEqual(decision.mix_total_mc, 275 * 200 - 10 * 50)
        self.assertIn("Product Loser has a negative contribution margin", decision.mix_note or "")

    def test_missing_consumption(self):
        # FS-0306 §7.2: a consumption nobody typed is not zero
        decision = self._mix([A, B], {"Machine hours": (600, [2, 5]), "Assembly hours": (150, [1, None])})
        with self.assertRaisesRegex(UserError, "Missing consumption of Assembly hours for product B"):
            decision.action_compute()

    def test_typed_zero_consumption_is_a_value(self):
        # B does not go through assembly: 150 of A there, the machine hours left make 60 of B
        decision = self._mix([A, B], {"Machine hours": (600, [2, 5]), "Assembly hours": (150, [1, 0])})
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 150.0, "B": 60.0})

    def test_unlimited_mix_is_refused(self):
        # a profitable product with no limit of demand that uses nothing scarce has no optimum
        decision = self._mix([A, B], {"Machine hours": (600, [0, 5])})
        with self.assertRaises(UserError):
            decision.action_compute()
        self.assertEqual(decision.state, "draft")

    def test_minimum_above_maximum(self):
        with self.assertRaises(ValidationError):
            self._machine(a={"no_max_demand": False, "max_demand": 10, "min_demand": 20})

    def test_integer_optimum_is_not_the_truncated_ranking(self):
        # 10 h: A 100 for 6 h leads the ranking (16.67/h) and leaves 4 h idle; two B (80 for 5 h) are worth 160
        decision = self._mix([
            {"name": "A", "price_unit": 100, "variable_unit": 0, **UNLIMITED},
            {"name": "B", "price_unit": 80, "variable_unit": 0, **UNLIMITED},
        ], {"Hours": (10, [6, 5])}, integer_quantities=True)
        decision.action_compute()
        self.assertEqual(self._quantities(decision), {"A": 0.0, "B": 2.0})
        self.assertEqual(decision.mix_total_mc, 160.0)

    def test_integer_optimum_against_the_enumeration(self):
        # three products, two resources: the whole grid is the oracle
        margins, first, second = (70, 45, 38), (3, 2, 1), (4, 2, 3)
        best = max(
            sum(q * m for q, m in zip(mix, margins, strict=True)) for mix in cartesian(range(16), range(24), range(21))
            if sum(q * c for q, c in zip(mix, first, strict=True)) <= 47 and sum(q * c for q, c in zip(mix, second, strict=True)) <= 61
        )
        decision = self._mix(
            [{"name": "P%s" % index, "price_unit": margin, "variable_unit": 0, **UNLIMITED} for index, margin in enumerate(margins)],
            {"R1": (47, first), "R2": (61, second)}, integer_quantities=True,
        )
        decision.action_compute()
        self.assertEqual((best, decision.mix_total_mc), (1166, 1166.0))

    def test_continuous_optimum_is_certified_by_the_marginal_values(self):
        # 12 products x 3 resources with minimum and maximum demand. No second solver needed: a feasible mix whose
        # marginal values price every product right (no gain left at the maximum, none at the minimum) is the optimum
        margins = [20 + (index * 7) % 23 for index in range(12)]
        use = [[1 + (index * (resource + 2) + resource) % 5 for index in range(12)] for resource in range(3)]
        minimums, maximums, capacities = [2] + [0] * 11, [10 + index % 4 * 5 for index in range(12)], (120, 150, 90)
        decision = self._mix(
            [{"name": "P%s" % i, "price_unit": 100 + margins[i], "variable_unit": 100, "min_demand": minimums[i], "max_demand": maximums[i]}
             for i in range(12)],
            {"R%s" % resource: (capacities[resource], use[resource]) for resource in range(3)},
        )
        decision.action_compute()
        quantities = [self._quantities(decision)["P%s" % index] for index in range(12)]
        prices = [self._resource(decision, "R%s" % resource).shadow_price for resource in range(3)]
        for resource in range(3):
            used = sum(q * c for q, c in zip(quantities, use[resource], strict=True))
            self.assertLessEqual(used, capacities[resource] + 0.2)
            self.assertGreaterEqual(prices[resource], 0.0)
            if used < capacities[resource] - 0.2:
                self.assertAlmostEqual(prices[resource], 0.0, places=3)
        for index, quantity in enumerate(quantities):
            reduced = margins[index] - sum(prices[resource] * use[resource][index] for resource in range(3))
            with self.subTest(product=index):
                self.assertTrue(minimums[index] - 0.01 <= quantity <= maximums[index] + 0.01)
                if quantity < maximums[index] - 0.01:
                    self.assertLessEqual(reduced, 0.01)
                if quantity > minimums[index] + 0.01:
                    self.assertGreaterEqual(reduced, -0.01)

    def test_reset_clears_the_new_outputs(self):
        decision = self._two()
        decision.action_compute()
        decision.action_reset_to_draft()
        self.assertFalse(decision.mix_resource_result_ids)
        self.assertRecordValues(decision, [{"mix_total_mc": 0.0, "mix_pct_mc": 0.0, "mix_single_gain": 0.0, "mix_note": False}])

    def test_computed_mix_is_locked(self):
        decision = self._two()
        decision.action_compute()
        for records, vals in (
            (decision.mix_resource_ids[:1], {"capacity": 1000}), (decision.mix_consumption_ids[:1], {"quantity": 1}),
            (decision.mix_line_ids[:1], {"min_demand": 1}), (decision, {"revenue_cap": 1000}), (decision, {"integer_quantities": True}),
        ):
            with self.subTest(records._name, vals=vals), self.assertRaises(UserError):
                records.write(vals)

    def test_compute_does_not_grow_with_the_products(self):
        # 30 products x 3 resources are read and written in batch, as 3 products are
        def mix(count):
            return self._mix(
                [{"name": "P%s" % index, "price_unit": 30 + index, "variable_unit": 10, "max_demand": 5} for index in range(count)],
                {"R%s" % resource: (10 * count, [1 + (index + resource) % 3 for index in range(count)]) for resource in range(3)},
            )

        small, big = mix(3), mix(30)
        self._assert_flat(small.action_compute, big.action_compute)


@tagged("post_install", "-at_install")
class TestH3Fs0306Security(Fs0306Case):
    def test_results_are_engine_rows(self):
        decision = self._two()
        decision.action_compute()
        for user in (self.analyst, self.controller):
            with self.subTest(user.login), self.assertRaises(UserError):
                self._as(user, decision.mix_resource_result_ids[:1]).write({"shadow_price": 1.0})
        with self.assertRaises(UserError):
            decision.write({"mix_pct_mc": 1.0})

    def test_direction_reads_and_does_not_write(self):
        # FS-0306 §3
        decision = self._two()
        decision.action_compute()
        seen = self._as(self.direction, decision)
        self.assertEqual(seen.mix_total_mc, 41250.0)
        with self.assertRaises(AccessError):
            seen.action_reset_to_draft()
        for records, vals in ((seen.mix_resource_ids[:1], {"name": "X"}), (seen.mix_consumption_ids[:1], {"quantity": 1})):
            with self.subTest(records._name), self.assertRaises(AccessError):
                records.write(vals)

    def test_rows_of_another_company_and_plain_user(self):
        decision = self._two()
        decision.action_compute()
        for records in (decision.mix_resource_ids, decision.mix_consumption_ids, decision.mix_resource_result_ids):
            with self.subTest(records._name):
                self.assertTrue(records)
                self.assertFalse(self._as(self.analyst_b, records.browse()).search([("id", "in", records.ids)]))
                with self.assertRaises(AccessError):
                    self._as(self.outsider, records).read(["display_name"])

    def test_capacity_of_another_company(self):
        center = self._center("H3 Beta center", company=self.company_b)
        analysis = self.env["cmc.capacity.analysis"].with_context(allowed_company_ids=self.company_b.ids).create({
            "center_id": center.id, "company_id": self.company_b.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 3, 31),
            "capacity_theoretical": 750, "practical_method": "manual", "capacity_practical": 600,
        })
        decision = self._mix([A, B], {})
        with self.assertRaises(UserError):
            decision.env["cmc.decision.mix.resource"].create(
                {"decision_id": decision.id, "name": "Machine hours", "capacity_analysis_id": analysis.id}
            )
