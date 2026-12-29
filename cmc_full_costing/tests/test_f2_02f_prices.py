"""Acceptance FS-0211: cost-plus prices and offer check (spec 02, lot G4)."""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestPrices(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()

    def _confirmed(self, **vals):
        run = self._costing(**vals)
        run.closing_run_id.with_user(self.users["controller"]).action_cmc_confirm()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        return run

    def _prices(self, level, markup, **vals):
        policy = self.env["cmc.price.policy"].with_user(self.users["controller"]).create({
            "name": "Standard line", "product_ids": [(6, 0, (self.p1 | self.p2).ids)], "level": level, "markup_percent": markup, "company_id": self.company.id, **vals})
        policy.with_user(self.users["analyst"]).action_compute_prices()
        return policy.line_ids.sorted("product_id")

    def _check(self, quantity, price, product=None):
        check = self.env["cmc.offer.check"].with_user(self.users["analyst"]).create({
            "product_id": (product or self.p2).id, "quantity": quantity, "price": price, "company_id": self.company.id})
        check.action_check()
        return check

    def test_cost_plus(self):
        self._confirmed()
        lines = self._prices("full", 20)
        self.assertEqual(lines.mapped("price"), [76.27, 161.62])
        self.assertEqual(lines[0].volume_note, "Reference volume 2000 units, practical capacity")
        self.assertFalse(any(lines.mapped("warning")))
        self.assertEqual(self._prices("industrial", 40).mapped("price"), [74.15, 155.43])

    def test_actual_capacity_spiral(self):
        run = self._confirmed(capacity_reference="actual")
        line = self._prices("industrial", 40, costing_run_id=run.id)[1]
        self.assertEqual((line.price, line.reference_price), (162.75, 155.43))
        self.assertIn("with falling volumes the price would rise", line.warning)

    def test_policy_rights(self):
        self._confirmed()
        lines = self._prices("full", 20)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            lines.policy_id.with_user(self.users["analyst"]).markup_percent = 5
        with self.assertRaises(AccessError):
            lines.policy_id.with_user(self.users["direction"]).action_compute_prices()

    def test_offer_yellow_and_capacity(self):
        self._confirmed()
        check = self._check(200, 120)
        self.assertEqual([round(level.difference, 4) for level in check.level_ids], [52.5567, 8.9759, -14.6843, -18.4694])
        self.assertEqual((check.outcome, check.contribution), ("yellow", 10511.34))
        rows = {row.center_id: (row.required, row.free, row.missing) for row in check.capacity_ids}
        self.assertEqual({center: tuple(round(value, 4) for value in row) for center, row in rows.items()}, {self.tag: (120, 200, 0), self.mon: (240, 200, 40)})
        self.assertIn("does not cover the full cost", check.message)
        self.assertIn("has not enough free capacity", check.message)
        check.price = 140
        self.assertFalse(check.outcome or check.level_ids)

    def test_offer_green(self):
        self._confirmed()
        check = self._check(100, 140)
        full = check.level_ids.filtered(lambda level: level.level == "full")
        self.assertEqual((check.outcome, round(full.difference, 4), full.total), ("green", 5.3157, 531.57))

    def test_offer_red(self):
        self._confirmed()
        check = self._check(100, 60)
        self.assertEqual(check.outcome, "red")
        self.assertIn("the order reduces the result by 744.33", check.message)
        self.assertNotIn("744", check.outcome_message)

    def test_offer_without_a_confirmed_sheet(self):
        self._costing()
        with self.assertRaisesRegex(UserError, "P2 has no confirmed cost sheet: compute the full costing"):
            self._check(1, 100)
