"""View layer of FS-0303/0304/0305: corrections kept on a sourced mix, printed assumptions, simulation without saving."""

from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from .test_h2_fs0305 import MixCase


@tagged("post_install", "-at_install")
class TestH2Views(MixCase):
    def test_correction_kept_when_the_products_change(self):
        mix = self._sourced_mix(self._alfa_run(), products=("P1", "P2"))
        mix.write({"fixed_cost": 90000.0, "change_reason": "Budget cut"})
        self.assertEqual(mix.source_json["fixed_cost"]["value"], 100000)
        self.assertFalse(mix.kept_warning)
        mix.write({"line_ids": [(0, 0, {"product_id": self.products["P3"].id})]})
        self._assert_figures(mix, fixed_cost=90000, planned_revenue=1220000, volume=23000)
        self.assertEqual(mix.source_json["fixed_cost"]["value"], 170000)
        self.assertIn("90,000.00", mix.kept_warning)
        self.assertIn("170,000.00", mix.kept_warning)
        self.assertEqual(len(mix.change_ids), 1)
        # an explicit reload is the way to drop the correction
        mix.action_load_source()
        self._assert_figures(mix, fixed_cost=170000)
        self.assertFalse(mix.kept_warning)

    def test_printed_analysis_states_the_assumptions(self):
        cvr = self._delta(assumption_note="Orders already in the book")
        html = self.env["ir.actions.report"]._render_qweb_html("cmc_direct_costing.report_cvr_analysis", cvr.ids)[0].decode()
        for assumption in cvr.declared_assumptions:
            self.assertIn(assumption["text"].split("(")[0].strip(), html)
        self.assertIn("Orders already in the book", html)

    def test_direction_simulates_without_saving(self):
        cvr = self._cvr(price_unit=200, variable_unit=100, fixed_cost=50000, volume=1000)
        simulator = self.env["cmc.cvr.simulator"].with_user(self.users["direction"]).create(
            {"analysis_id": cvr.id, "fixed_cost_mode": "percent", "fixed_cost_input": 20, "lever": "price", "target": 50000})
        self._assert_figures(simulator, operating_result=40000, goal_value=210, goal_change_pct=5)
        self._assert_figures(cvr, fixed_cost=50000, price_unit=200)
        with self.assertRaises(AccessError):
            self.env["cmc.cvr.simulator"].with_user(self.users["outsider"]).create({"analysis_id": cvr.id})
