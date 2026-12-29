"""FS-0309 / FS-0310: the confirmed cost sheet fills the component costs and the full cost of a decision."""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_full_costing.tests.sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestDecisionCostSheet(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()

    def _decision(self, decision_type, **vals):
        return self.env["cmc.decision"].with_user(self.users["analyst"]).create({
            "name": "P2", "decision_type": decision_type, "company_id": self.company.id, "product_id": self.p2.id, "volume": 500, **vals,
        })

    def _confirmed_sheet(self):
        run = self._costing()
        run.closing_run_id.with_user(self.users["controller"]).action_cmc_confirm()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        return self._sheet(run, self.p2)

    def test_make_or_buy_reads_the_sheet(self):
        sheet = self._confirmed_sheet()
        decision = self._decision("make_or_buy", buy_price_unit=90)
        decision.action_propose_entries()
        rows = {row.cost_behavior: row for row in decision.unit_cost_ids}
        self.assertAlmostEqual(rows["variable"].unit_cost, sheet.unit_variable, 2)
        self.assertAlmostEqual(rows["fixed"].unit_cost, sheet.unit_industrial - sheet.unit_variable, 2)
        # the fixed costs are those of the volume of the sheet, not of the 500 asked
        self.assertEqual(decision.reference_qty, sheet.produced_qty)

    def test_no_sheet_no_cost(self):
        with self.assertRaises(UserError):
            self._decision("make_or_buy", buy_price_unit=90).action_propose_entries()

    def test_special_order_reads_the_full_cost(self):
        sheet = self._confirmed_sheet()
        decision = self._decision("special_order", quote_price=120, variable_unit=67, capacity_qty=2000, committed_qty=100)
        decision.action_propose_entries()
        self.assertAlmostEqual(decision.full_cost_unit, sheet.unit_full, 2)

    def test_the_sheet_read_is_a_used_source(self):
        sheet = self._confirmed_sheet()
        make = self._decision("make_or_buy", buy_price_unit=90)
        order = self._decision("special_order", quote_price=120, variable_unit=67, capacity_qty=2000, committed_qty=100)
        for decision in make | order:
            decision.action_propose_entries()
            self.assertEqual(decision.cost_sheet_run_id, sheet.run_id)
            decision.action_compute()
            self.assertIn(sheet.run_id, decision._cmc_origins())
        sheet.run_id.with_user(self.users["controller"]).action_cmc_unconfirm()
        with self.assertRaises(UserError):
            sheet.run_id.with_user(self.users["controller"]).action_reset_to_draft()

    def test_a_typed_full_cost_reads_no_sheet(self):
        self._confirmed_sheet()
        order = self._decision("special_order", quote_price=120, variable_unit=67, capacity_qty=2000, committed_qty=100, full_cost_unit=100)
        order.action_propose_entries()
        order.action_compute()
        self.assertFalse(order.cost_sheet_run_id)
        self.assertFalse(order._cmc_origins())

    def test_the_sheet_recorded_is_not_written_by_hand(self):
        sheet = self._confirmed_sheet()
        decision = self._decision("special_order", quote_price=120, variable_unit=67, capacity_qty=2000, committed_qty=100)
        with self.assertRaisesRegex(UserError, "written by Compute only"):
            decision.write({"cost_sheet_run_id": sheet.run_id.id})

    def test_another_product_drops_the_figures_of_the_sheet(self):
        sheet = self._confirmed_sheet()
        order = self._decision("special_order", quote_price=120, variable_unit=67, capacity_qty=2000, committed_qty=100)
        order.action_propose_entries()
        self.assertEqual(order.cost_sheet_run_id, sheet.run_id)
        order.product_id = self.env["product.product"].create({"name": "Never costed", "company_id": self.company.id})
        self.assertFalse(order.cost_sheet_run_id)
        self.assertEqual((order.full_cost_unit, order.variable_unit, order.capacity_qty), (0.0, 0.0, 0.0))
