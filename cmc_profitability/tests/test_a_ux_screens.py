"""Defects of the user test on the profitability screens: who gets a button, rows without a value, segments and orders with data."""
from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests.common import Form, tagged

from .a5_common import A5_DAY, A5Case

BUTTONS = tuple('name="action_cmc_direct_costing_%s"' % name for name in ("product", "customer", "segment"))


@tagged("post_install", "-at_install")
class TestUxProfitability(A5Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = cls._a5_partner("UX customer")
        cls.product = cls.env["product.product"].create({"name": "UX wire", "list_price": 100.0})
        cls.standard = cls._a5_standard({cls.product: 56.0})
        cls._invoice(cls.buyer, [(cls.product, 150, 100.0, 0.0)], A5_DAY)
        cls._a5_activity("ORD", "Handle an order", 3000, layer="distribution")
        cls._a5_activity("SEG", "Serve the season", 1000)
        cls.seasonal = cls._a5_value("customer_segment", "UX seasonal", "UXSEA")
        cls.buyer.cmc_attribute_value_ids = [Command.link(cls.seasonal.id)]

    def _run(self, targets=None, **vals):
        abc = self._a5_abc({
            "ORD": targets or [(self._a5_customer(self.buyer), 3)], "SEG": [(self._a5_value_object(self.seasonal), 1)]})
        return self._a5_run(abc, cost_version_id=self.standard.id, **vals)

    def test_segment_and_order_rows_open_for_direction(self):
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        order = self._a5_order(self.buyer, self.product, 10)
        run = self._run([(self._a5_order_objects(order), 1)])
        self.assertTrue(run.segment_ids and run.order_ids)
        env = self.env(user=self.direction)
        for model in ("cmc.profit.segment", "cmc.profit.order"):
            with self.subTest(model=model):
                spec = env[model].get_views([(False, "list")])
                names = dict.fromkeys(spec["models"][model]["fields"], {})
                rows = env[model].web_search_read([("run_id", "=", run.id)], names)["records"]
                self.assertTrue(rows)
                Form(env[model].browse(rows[0]["id"]))
                # closed to the Responsible, who reads only the rows of his perimeter (the menu is hidden with the right)
                self.assertFalse(self.env(user=self.responsible)[model].has_access("read"))

    def test_direct_costing_buttons_for_who_can_open_them(self):
        for user, shown in ((self.analyst, True), (self.controller, True), (self.direction, False)):
            arch = self.env(user=user)["cmc.profit.run"].get_view(view_type="form")["arch"]
            with self.subTest(user=user.login):
                self.assertEqual([button in arch for button in BUTTONS], [shown] * 3)

    def test_no_documents_button_without_the_right_to_read_them(self):
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        order = self._a5_order(self.buyer, self.product, 1)
        run = self._run([(self._a5_order_objects(order), 1)])
        line = run.activity_line_ids.filtered(lambda row: row.activity_id == self.acts["ORD"].activity)
        self.assertFalse(line.with_user(self.direction).can_open)
        self.direction.group_ids = [Command.link(self.env.ref("sales_team.group_sale_salesman_all_leads").id)]
        line.invalidate_recordset(["can_open"])
        self.assertTrue(line.with_user(self.direction).can_open)
        self.assertEqual(line.with_user(self.direction).action_cmc_open_documents()["domain"], [("id", "in", order.ids)])

    def test_rows_without_a_value_say_not_assigned(self):
        run = self._run()
        self.assertEqual(run.agent_ids.filtered(lambda row: not row.salesperson_id).mapped("agent_label")[:1], ["Not assigned"])

    def test_negative_order_amount_is_refused(self):
        run = self._run()
        with self._refused(ValidationError, "cannot be negative"):
            self.env(user=self.analyst)["cmc.profit.pricing"].create({
                "name": "UX", "company_id": self.company.id, "profit_run_id": run.id, "order_amount": -1.0})

    def test_price_above_the_list_is_a_surcharge(self):
        self.product.list_price = 60.0
        row = self._run().customer_ids.filtered(lambda r: r.partner_id == self.buyer)
        self.assertRecordValues(row, [{"list_amount": 9000.0, "revenue": 15000.0, "discount_amount": 6000.0, "surcharge_over_list": 6000.0}])
        self.product.list_price = 120.0
        row = self._run().customer_ids.filtered(lambda r: r.partner_id == self.buyer)
        self.assertRecordValues(row, [{"discount_amount": -3000.0, "surcharge_over_list": 0.0}])

    def test_reports_open_on_one_run(self):
        self._run()
        last = self._run()
        actions = self.env["ir.actions.act_window"].search([("res_model", "=like", "cmc.profit.%"), ("context", "ilike", "'group_by': ['run_id'")])
        self.assertGreater(len(actions), 8)
        for action in actions:
            self.assertIn("search_default_reference_run", action.context, action.name)
            search = self.env[action.res_model].get_view(view_type="search")["arch"]
            self.assertIn('name="reference_run"', search, action.name)
        for user in (self.responsible, self.analyst, self.direction):
            rows = self.env(user=user)["cmc.profit.customer"].search([("cmc_in_reference_run", "=", True)])
            self.assertLessEqual(rows.sudo().run_id, last, user.login)
        self.assertEqual(self.env(user=self.analyst)["cmc.profit.run"]._cmc_reference_run(), last)
        # with two companies, one run of each: the first one may have none
        empty = self.env["res.company"].create({"name": "UX holding"})
        both = self.env["cmc.profit.customer"].with_context(allowed_company_ids=[empty.id, last.company_id.id])
        self.assertEqual(both.search([("cmc_in_reference_run", "=", True)]).run_id, last)
