"""Acceptance FS-0305 - multi-product cost-volume-profit analysis with a declared mix.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0305 §6, §7, §8, §10, §11. Contract and cases: ``h2_common.py``.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .h2_common import MAR
from .test_h2_fs0303 import CvrCase


class MixCase(CvrCase):
    def _line(self, analysis, name):
        return analysis.line_ids.filtered(lambda line: line.product_id == self.products[name])

    def _assert_lines(self, analysis, **expected):
        """`expected` = {product: {field: figure}}."""
        for name, figures in expected.items():
            with self.subTest(product=name):
                self._assert_figures(self._line(analysis, name), **figures)

    def _sourced_mix(self, run, products=("P1", "P2", "P3"), **vals):
        """The user names the products only."""
        return self.env["cmc.cvr.analysis"].with_user(self.users["analyst"]).create({
            "name": "Mix from the run", "company_id": self.alfa.id, "is_multiproduct": True, "source_type": "margin_run", "margin_run_id": run.id,
            "line_ids": [(0, 0, {"product_id": self.products[name].id}) for name in products], **vals})


@tagged("post_install", "-at_install")
class TestFs0305Acceptance(MixCase):
    def test_ac01_revenue_mix(self):
        # FS-0305 AC-01 / RF-DEC-014: 693,000 / 0.33
        mix = self._mix()
        mix.action_recompute()
        self.assertAlmostEqual(mix.mc_ratio, 0.33, places=4)
        self._assert_figures(mix, bep_revenue=2100000)
        self._assert_lines(mix, A={"pv_ratio": 0.25}, B={"pv_ratio": 0.4}, C={"pv_ratio": 0.6})

    def test_ac02_break_even_by_product(self):
        # FS-0305 AC-02 / US-03
        mix = self._mix()
        self._assert_lines(
            mix, A={"bep_revenue": 1260000, "bep_qty": 63000}, B={"bep_revenue": 630000, "bep_qty": 63000}, C={"bep_revenue": 210000, "bep_qty": 42000})
        self.assertAlmostEqual(sum(mix.line_ids.mapped("bep_revenue")), 2100000, places=2)

    def test_ac03_quantity_mix(self):
        # FS-0305 AC-03 / RF-DEC-015: the same 60/30/10, another basis, another break-even
        mix = self._mix(mix_basis="quantity")
        mix.action_recompute()
        self._assert_figures(mix, mix_mc_unit=4.5, bep_units=154000, bep_qty=154000, bep_revenue=2387000)
        self._assert_lines(mix, A={"bep_qty": 92400}, B={"bep_qty": 46200}, C={"bep_qty": 15400})

    def test_ac04_margin_at_break_even_is_the_fixed_cost(self):
        # FS-0305 AC-04 / §8.3: 92,400 x 5 + 46,200 x 4 + 15,400 x 3
        mix = self._mix(mix_basis="quantity")
        self.assertAlmostEqual(sum(line.bep_qty * line.mc_unit for line in mix.line_ids), 693000, places=2)

    def test_ac05_profit_graph(self):
        # FS-0305 AC-05 / RF-DEC-016: by descending P/V, C then B then A, from the fixed costs; read by the Direction
        points = self._as(self._mix(), "direction").graph_json["points"]
        self.assertEqual(len(points), 4)
        for point, (label, revenue, result) in zip(
            points, ((None, 0, -693000), ("C", 500000, -393000), ("B", 2000000, 207000), ("A", 5000000, 957000)), strict=True):
            self._assert_figures(point, revenue=revenue, result=result)
            if label:
                self.assertEqual(point["label"], self.products[label].display_name)

    def test_ac06_alternative_mix(self):
        # FS-0305 AC-06 / RF-DEC-017: same revenue, 125,000 less
        mix = self._mix(alt=(70, 25, 5))
        mix.action_recompute()
        self.assertAlmostEqual(mix.alt_mc_ratio, 0.305, places=4)
        self._assert_figures(mix, alt_bep_revenue=2272131.15, alt_operating_result=832000, alt_delta_result=-125000)
        # the base does not move
        self._assert_figures(mix, bep_revenue=2100000, operating_result=957000)

    def test_ac07_basis_not_stated(self):
        # FS-0305 AC-07 / US-06: refused, and no figure left on screen
        mix = self._mix(mix_basis=False)
        self._assert_refused(UserError, mix.action_recompute, "by revenue or by quantity", "the two break-evens are different")
        self.assertFalse(mix.has_breakeven)
        self._assert_figures(mix, bep_revenue=0, bep_units=0)

    def test_ac08_shares_not_adding_up(self):
        # FS-0305 AC-08 / US-06
        mix = self._mix(shares=(60, 30, 5))
        self._assert_refused(UserError, mix.action_recompute, "The mix shares add up to 95.0%", "100%")
        self.assertFalse(mix.has_breakeven)
        self._assert_figures(mix, bep_revenue=0, bep_units=0)

    def test_ac09_safety_and_leverage(self):
        # FS-0305 AC-09: 2,900,000 / 5,000,000 and 1,650,000 / 957,000
        self._assert_figures(self._mix(), operating_result=957000, margin_of_safety=2900000, mos_ratio=58, operating_leverage=1.72)

    def test_ac10_constant_mix_is_declared(self):
        # FS-0305 AC-10 / §11: next to the assumptions of the single product
        texts = self._assumptions(self._as(self._mix(), "direction"))
        self.assertLessEqual({"short_run", "linearity", "production_equals_sales", "single_driver", "constant_mix"}, set(texts))
        for text in ("constant", "revenue", "60/30/10", "unit margins"):
            self.assertIn(text, texts["constant_mix"])
        self.assertIn("quantity", self._assumptions(self._mix(mix_basis="quantity"))["constant_mix"])


@tagged("post_install", "-at_install")
class TestFs0305Rules(MixCase):
    def test_tolerance_on_the_shares(self):
        # FS-0305 §11: 0.01 % is accepted, 0.02 % is not, and the message does not say «100.0%: must be 100%»
        self._mix(shares=(33.33, 33.33, 33.33)).action_recompute()
        self._assert_refused(UserError, self._mix(shares=(33.33, 33.33, 33.32)).action_recompute, "99.98%")

    def test_alternative_shares_not_adding_up(self):
        # FS-0305 §11: the rule holds for the scenario of mix too
        self._assert_refused(UserError, self._mix(alt=(70, 25, 0)).action_recompute, "95.0%")

    def test_without_an_alternative_mix(self):
        mix = self._mix()
        mix.action_recompute()
        self._assert_figures(mix, alt_bep_revenue=0, alt_operating_result=0, alt_delta_result=0)

    def test_product_with_a_negative_margin(self):
        # FS-0305 §7.2: computed all the same, 693,000 / 0.25, and the product is named
        mix = self._mix(products={"A": (20.0, 15.0), "B": (10.0, 6.0), "C": (5.0, 6.0)})
        mix.action_recompute()
        self._assert_figures(mix, bep_revenue=2772000)
        self.assertIn("negative contribution margin", mix.mix_warning or "")
        self.assertIn(self.products["C"].display_name, mix.mix_warning)
        self.assertFalse(self._mix().mix_warning)

    def test_average_margin_not_positive(self):
        # FS-0305 §7.2
        mix = self._mix(products={"A": (20.0, 22.0), "B": (10.0, 10.0), "C": (5.0, 5.0)})
        self._assert_refused(UserError, mix.action_recompute, "The weighted average margin is null or negative")
        self.assertFalse(mix.has_breakeven)

    def test_line_figures_come_from_the_exact_break_even(self):
        # FS-0305 §8.3: 79,524.5901... units; from the quantity rounded at two decimals product A would be some cents off
        mix = self._mix(shares=(70, 25, 5))
        self._assert_figures(mix, bep_revenue=2272131.15)
        self._assert_lines(mix, A={"bep_revenue": 1590491.80}, B={"bep_revenue": 568032.79}, C={"bep_revenue": 113606.56})

    def test_lines_add_up_to_the_cent(self):
        # FS-0305 §8.3: 100.01 split in two halves
        mix = self._mix(shares=(50, 50), products={"A": (10.0, 0.0), "B": (10.0, 0.0)}, fixed_cost=100.01)
        self._assert_figures(mix, bep_revenue=100.01)
        self.assertAlmostEqual(sum(mix.line_ids.mapped("bep_revenue")), 100.01, places=2)

    def test_quantity_mix_at_the_planned_volume(self):
        # FS-0305 §5.1: 200,000 units x 4.5 - 693,000; the alternative mix keeps the revenue of 3,100,000 (US-05)
        mix = self._mix(mix_basis="quantity", volume=200000, planned_revenue=0, alt=(50, 30, 20))
        self._assert_figures(
            mix, operating_result=207000, margin_of_safety=713000, mos_ratio=23, alt_bep_revenue=2256279.07, alt_operating_result=259142.86,
            alt_delta_result=52142.86)

    def test_basis_proposed_by_the_company(self):
        # FS-0305 §6: revenue unless the Controller decides otherwise
        self.assertEqual(self.alfa.cmc_cvr_mix_basis, "revenue")
        self.assertIn("cmc_cvr_mix_basis", self.env["res.config.settings"]._fields)
        self.assertEqual(self._cvr(is_multiproduct=True).mix_basis, "revenue")
        self.alfa.cmc_cvr_mix_basis = "quantity"
        self.assertEqual(self._cvr(is_multiproduct=True).mix_basis, "quantity")

    def test_analysis_with_quantities_keeps_its_figures(self):
        # contract: no declared share, the mix is the one of the quantities, in both bases (test_wp10_cvr)
        lines = [(0, 0, {"qty": 600, "price_unit": 10, "variable_unit": 6}), (0, 0, {"qty": 400, "price_unit": 20, "variable_unit": 12})]
        for basis in ("revenue", "quantity"):
            with self.subTest(basis=basis):
                mix = self._cvr(is_multiproduct=True, mix_basis=basis, fixed_cost=56000, line_ids=lines)
                mix.action_recompute()
                self._assert_figures(mix, bep_qty=10000, bep_revenue=140000)
                self.assertEqual([round(line.mix_share, 4) for line in mix.line_ids.sorted("id")], [0.6, 0.4])

    def test_mix_from_the_source(self):
        # FS-0305 §6 / §7.1 step 1: Alfa, 500,000 + 320,000 + 400,000 of revenue, fixed costs of the three products 170,000
        run = self._alfa_run()
        mix = self._sourced_mix(run)
        self.assertEqual(mix.mix_basis, "revenue")
        self._assert_lines(
            mix, P1={"price_unit": 50, "variable_unit": 30, "mix_pct": 40.98}, P2={"price_unit": 40, "variable_unit": 28, "mix_pct": 26.23},
            P3={"price_unit": 80, "variable_unit": 50, "mix_pct": 32.79})
        self._assert_figures(mix, fixed_cost=170000, planned_revenue=1220000, volume=23000)
        mix.action_recompute()
        self.assertAlmostEqual(mix.operating_result, 276000, delta=0.05)
        self.assertAlmostEqual(mix.bep_revenue, 465022.42, delta=0.05)
        self.assertIn(run.name, mix.source_json["fixed_cost"]["source"])

    def test_change_of_basis_reads_the_shares_again(self):
        # FS-0305 §6: 10,000 + 8,000 + 5,000 units; the result does not depend on the basis
        mix = self._sourced_mix(self._alfa_run())
        mix.mix_basis = "quantity"
        self._assert_lines(mix, P1={"mix_pct": 43.48}, P2={"mix_pct": 34.78}, P3={"mix_pct": 21.74})
        self.assertAlmostEqual(mix.operating_result, 276000, delta=0.05)

    def test_change_of_a_line_read_from_the_source(self):
        # FS-0303 §11 on the lines: a reason for the price and the variable cost, logged with the product
        mix = self._sourced_mix(self._alfa_run())
        line = self._line(mix, "P1")
        change = {"line_ids": [(1, line.id, {"price_unit": 55.0})]}
        refused = "Enter the reason for the change of the parameter"
        self._assert_refused(UserError, lambda: mix.write(change), refused)
        self._assert_refused(UserError, lambda: line.write({"price_unit": 55.0}), refused)
        mix.write({**change, "change_reason": "Listino 2027"})
        self.assertRecordValues(mix.change_ids, [{
            "parameter": "price_unit", "product_id": self.products["P1"].id, "original_value": 50.0, "new_value": 55.0, "reason": "Listino 2027"}])

    def test_declared_mix_on_a_source_needs_no_reason(self):
        # FS-0305 §7.1 step 3: the user types the shares; they are a choice, not a parameter read
        mix = self._sourced_mix(self._alfa_run())
        mix.write({"mix_basis": "quantity", "line_ids": [
            (1, self._line(mix, name).id, {"mix_pct": share}) for name, share in (("P1", 60), ("P2", 30), ("P3", 10))]})
        self._assert_lines(mix, P1={"mix_pct": 60}, P2={"mix_pct": 30}, P3={"mix_pct": 10})
        self._assert_figures(mix, mix_mc_unit=18.6)
        self.assertFalse(mix.change_ids)

    def test_queries_do_not_grow_with_the_products(self):
        # access cost: 60 products read from the run and calculated cost the queries of 4
        names = ["V%s" % index for index in range(60)]
        self.addCleanup(lambda: [self.products.pop(name) for name in names])
        for name in names:
            self.products[name] = self._cvr_product(name)
            keys = {"product": name, "center": "F1", "date": MAR["date_from"]}
            self._alfa_revenue(1000, quantity=10, **keys)
            self._alfa_cost("materials", 600, "variable", **keys)
            self._alfa_cost("moulds", 100, "fixed", **keys)
        run = self._alfa_run(**MAR)

        def analyse(products):
            mix = self._sourced_mix(run, products)
            mix.action_recompute()
            return mix

        mix = self._assert_same_queries(lambda: analyse(names[:4]), lambda: analyse(names))
        self.assertEqual(len(mix.line_ids), 60)
        self._assert_figures(mix, fixed_cost=6000)
        self.assertAlmostEqual(mix.bep_revenue, 15000, delta=0.05)


@tagged("post_install", "-at_install")
class TestFs0305Security(MixCase):
    def test_direction_reads_the_mix(self):
        # FS-0305 §3: reads and compares, the mix is set by the Analyst
        mix = self._as(self._mix(alt=(70, 25, 5)), "direction")
        self._assert_figures(mix, alt_operating_result=832000)
        self.assertEqual(sorted(mix.line_ids.mapped("mix_pct")), [10, 30, 60])
        for call in (lambda: mix.write({"mix_basis": "quantity"}), lambda: mix.line_ids[:1].write({"alt_mix_pct": 1})):
            with self.assertRaises(AccessError):
                call()

    def test_responsible_reads_the_lines_of_his_centers(self):
        # FS-0303 §3 applied to the lines
        mine, other = self._mix(center_id=self.centers["F2"].id), self._mix(center_id=self.centers["F1"].id)
        Line = self.env["cmc.cvr.line"].with_user(self.users["responsible"])
        self.assertEqual(Line.search([("id", "in", (mine | other).line_ids.ids)]), mine.line_ids)

    def test_plain_user_has_no_access(self):
        with self.assertRaises(AccessError):
            self._as(self._mix().line_ids, "outsider").read(["mix_pct"])
