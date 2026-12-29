"""Acceptance FS-0211 US-05: the check of a quotation, seen by a salesperson (spec 02, lot G4)."""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_full_costing.tests.sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestQuotationCheck(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()
        common = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.seller = new_test_user(
            cls.env, "sheet_seller", "base.group_user,sales_team.group_sale_salesman,cmc_full_costing_sale.group_cmc_offer_outcome", **common)
        cls.plain_seller = new_test_user(cls.env, "sheet_plain_seller", "base.group_user,sales_team.group_sale_salesman", **common)
        cls.customer = cls.env["res.partner"].create({"name": "Customer"})

    def _confirm_costing(self):
        run = self._costing()
        run.closing_run_id.with_user(self.users["controller"]).action_cmc_confirm()
        run.with_user(self.users["controller"]).action_cmc_confirm()

    def _quotation(self, *lines, user=None):
        return self.env["sale.order"].with_user(user or self.seller).create({
            "partner_id": self.customer.id, "company_id": self.company.id,
            "order_line": [(0, 0, {"product_id": product.id, "product_uom_qty": quantity, "price_unit": price, "tax_ids": False}) for product, quantity, price in lines]})

    def test_salesperson_sees_the_outcome_only(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 200, 120))
        order.action_cmc_check_offer()
        self.assertEqual(order.cmc_offer_outcome, "yellow")
        self.assertIn("does not cover the full cost", order.cmc_offer_message)
        self.assertNotRegex(order.cmc_offer_message, r"\d{2,}")
        for reading in (lambda: order.cmc_offer_check_ids, lambda: self.env["cmc.offer.check"].with_user(self.seller).search([])):
            with self.assertRaises(AccessError):
                reading()
        check = order.with_user(self.users["controller"]).sudo().cmc_offer_check_ids
        self.assertEqual((check.contribution, check.outcome), (10511.34, "yellow"))

    def test_check_does_not_stop_the_confirmation(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 60))
        order.action_cmc_check_offer()
        self.assertEqual(order.cmc_offer_outcome, "red")
        self.assertNotIn("744", order.cmc_offer_message)
        order.action_confirm()
        self.assertEqual(order.state, "sale")

    def test_a_changed_price_drops_the_outcome(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 140))
        order.action_cmc_check_offer()
        self.assertEqual(order.cmc_offer_outcome, "green")
        order.order_line.price_unit = 100
        self.assertFalse(order.cmc_offer_outcome)

    def test_the_outcome_cannot_be_typed(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 60))
        order.action_cmc_check_offer()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            order.cmc_offer_outcome = "green"
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env["sale.order"].with_user(self.seller).with_context(default_cmc_offer_outcome="green").create({"partner_id": self.customer.id})
        check = order.sudo().cmc_offer_check_ids.sudo(False).with_user(self.users["analyst"])
        for vals in ({"outcome": "green"}, {"contribution": 1}, {"sale_order_id": False}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                check.write(vals)
        with self.assertRaises(AccessError):
            check.level_ids[0].unit_cost = 1

    def test_a_new_line_drops_the_outcome(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 140))
        order.action_cmc_check_offer()
        order.order_line = [(0, 0, {"product_id": self.p1.id, "product_uom_qty": 1, "price_unit": 1})]
        self.assertFalse(order.cmc_offer_outcome)

    def test_another_pricelist_drops_the_outcome(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 140))
        order.action_cmc_check_offer()
        order.pricelist_id = self.env["product.pricelist"].sudo().create({"name": "Other", "company_id": self.company.id})
        self.assertFalse(order.cmc_offer_outcome)

    def test_only_a_quotation(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 1, 140))
        order.action_cmc_check_offer()
        order.action_confirm()
        # RN-155: a line added later (a down payment) keeps the outcome the order was confirmed with
        order.order_line = [(0, 0, {"product_id": self.p1.id, "product_uom_qty": 1, "price_unit": 1})]
        self.assertEqual(order.cmc_offer_outcome, "green")
        with self.assertRaisesRegex(UserError, "Only a quotation can be checked"):
            order.action_cmc_check_offer()

    def test_discount_and_lines_together(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 100, 160), (self.p1, 100, 80))
        order.order_line[0].discount = 25
        order.action_cmc_check_offer()
        checks = order.sudo().cmc_offer_check_ids.sorted("product_id")
        self.assertEqual([(check.price, check.outcome) for check in checks], [(80.0, "green"), (120.0, "yellow")])
        self.assertEqual(order.cmc_offer_outcome, "yellow")
        # 100 x 1.2 h of P2 and 100 x 0.5 h of P1 on the same 200 free hours
        self.assertEqual([round(row.required, 4) for row in checks.capacity_ids if row.center_id == self.mon], [170.0, 170.0])

    def test_who_may_not_check(self):
        self._confirm_costing()
        order = self._quotation((self.p2, 1, 120), user=self.plain_seller)
        with self.assertRaises(AccessError):
            order.action_cmc_check_offer()

    def test_no_confirmed_sheet(self):
        self._costing()
        with self.assertRaisesRegex(UserError, "P2 has no confirmed cost sheet"):
            self._quotation((self.p2, 1, 120)).action_cmc_check_offer()
