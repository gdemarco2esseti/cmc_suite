"""FS-0211 §8.3: from an offer check to the special order analysis (spec 02, lot G4)."""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_full_costing.tests.sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestSpecialOrderLink(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()

    def _check(self, quantity=200):
        run = self._costing()
        run.closing_run_id.with_user(self.users["controller"]).action_cmc_confirm()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        check = self.env["cmc.offer.check"].with_user(self.users["analyst"]).create(
            {"product_id": self.p2.id, "quantity": quantity, "price": 120, "company_id": self.company.id})
        return check

    def _open(self, check):
        return self.env["cmc.decision"].with_user(self.users["analyst"]).browse(check.action_cmc_open_special_order()["res_id"])

    def test_prefilled_special_order(self):
        check = self._check()
        with self.assertRaises(UserError):
            check.action_cmc_open_special_order()
        check.action_check()
        decision = self._open(check)
        self.assertEqual((decision.decision_type, decision.volume, decision.quote_price), ("special_order", 200, 120))
        self.assertEqual((decision.product_id, decision.cost_sheet_run_id), (self.p2, check.result_id.run_id))
        self.assertAlmostEqual(decision.variable_unit, 67.44, 2)
        self.assertAlmostEqual(decision.full_cost_unit, 134.68, 2)
        # MON, 1.2 h a unit: 2,400 practical hours, 2,200 used
        self.assertAlmostEqual(decision.capacity_qty, 2400 / 1.2, 1)
        self.assertAlmostEqual(decision.committed_qty, 2200 / 1.2, 1)
        with self.assertRaises(UserError):  # the margin of the displaced sales is not known: asked (DL-362)
            decision.action_compute()
        decision.action_confirm_zeros()
        decision.action_compute()
        self.assertAlmostEqual(decision.displaced_qty, 200 - 200 / 1.2, 1)
        with self.assertRaises(AccessError):
            check.with_user(self.users["direction"]).action_cmc_open_special_order()

    def test_a_full_center_displaces_the_whole_order(self):
        # RN-154: no free hour is the case the analysis is for
        self.capacity["MON"].capacity_practical = 2200
        check = self._check()
        check.action_check()
        self.assertEqual(check.capacity_ids.filtered(lambda row: row.center_id == self.mon).free, 0)
        decision = self._open(check)
        with self.assertRaises(UserError):  # the margin of the displaced sales is not known: asked (DL-362)
            decision.action_compute()
        decision.action_confirm_zeros()
        decision.action_compute()
        self.assertAlmostEqual(decision.displaced_qty, 200, 2)

    def test_the_customer_of_the_quotation(self):
        check = self._check()
        if "sale_order_id" not in check._fields:
            self.skipTest("cmc_full_costing_sale is not installed")
        customer = self.env["res.partner"].create({"name": "Quoted customer"})
        check.sudo().sale_order_id = self.env["sale.order"].create({"partner_id": customer.id, "company_id": self.company.id})
        check.action_check()
        self.assertEqual(self._open(check).partner_id, customer)

    def test_the_figures_of_the_check_leave_with_the_product(self):
        check = self._check()
        check.action_check()
        decision = self._open(check)
        decision.product_id = self.env["product.product"].create({"name": "Never costed", "company_id": self.company.id})
        self.assertEqual(
            (decision.variable_unit, decision.full_cost_unit, decision.capacity_qty, decision.committed_qty), (0.0, 0.0, 0.0, 0.0))
        self.assertFalse(decision.cost_sheet_run_id)
