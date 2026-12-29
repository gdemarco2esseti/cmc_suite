"""FS-0302, the rows and checks added while building it: internal margin, variable costs of the centers, print."""

from odoo.tests.common import tagged

from .h5_common import MARCH
from .test_h5_fs0302 import BetaCase


@tagged("post_install", "-at_install")
class TestFs0302Bridge(BetaCase):
    def test_internal_margin_has_its_row(self):
        # services charged above their cost, 500 of it still in stock: the income statement takes it out of the full result
        valuation = self.env.registry["cmc.inventory.valuation"]
        original = valuation._cmc_period_costs
        # why a patch: only the figure the valuation freezes is forced, the income statement reading it is the real one
        self.patch(valuation, "_cmc_period_costs", lambda records: {**original(records), "internal_margin": 500.0})
        run = self._beta_march()
        self._assert_figures(run, direct_result=10000, full_result=29500, suspended_fixed=20000, internal_margin=500, unexplained_difference=0)
        self._assert_totals(self._beta_rows(run), internal_margin=500, full_result=29500, unexplained_difference=0)

    def test_no_internal_margin_no_row(self):
        self.assertNotIn("internal_margin", self._beta_rows(self._beta_march()))

    def test_variable_cost_of_a_center_is_not_a_difference_of_the_product(self):
        # 4,000 of variable cost booked on the center, no product: direct costing keeps it there, full costing puts it on the units
        self._beta_book(MARCH, (10000, 8000))
        self._beta_line(MARCH, -4000.0, self.beta.plant, cmc_behavior="variable", cmc_cost_element_id=self.beta.natures["materials"].id)
        self._beta_valuation(self._beta_costing(MARCH))
        self._beta_margin(MARCH)
        run = self._beta_reconciliation(MARCH)
        self._assert_figures(run, direct_result=6800, full_result=26800, suspended_fixed=20000, unexplained_difference=0)
        self._assert_figures(run.line_ids, difference=0)

    def test_print_renders_the_reconciliation_statement(self):
        statement = self._beta_statement(self._beta_march())
        action = statement.action_print()
        html = self.env["ir.actions.report"]._render_qweb_html(action["report_name"], statement.ids)[0].decode()
        self.assertIn("Full costing result", html)
