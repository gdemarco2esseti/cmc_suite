"""Screens of lot A5 (FS-0408, FS-0409, FS-0410 US-05): what each role reads, types and opens in the views."""

from odoo.exceptions import AccessError
from odoo.tests import Form, tagged

from .a5_common import A5_DAY, A5_FROM, A5_TO, A5Case, PortfolioCase

RUN, CUSTOMER = "cmc.profit.run", "cmc.profit.customer"


@tagged("post_install", "-at_install")
class TestViewsA5Run(PortfolioCase):
    def _form(self, user, record=None):
        model = record.with_user(user) if record is not None else self.env(user=user)[RUN]
        return Form(model)

    def test_analyst_creates_the_abc_run_in_the_form(self):
        with self._form(self.analyst) as form:
            form.name = "From the form"
            form.date_from, form.date_to = A5_FROM, A5_TO
            form.abc_run_id = self.abc
            form.statement_method = "abc"
            form.full_service_cost = True
            form.sga_rate = 15.0
            form.cost_version_id = self.standard
            form.unit_cost_driver_id = self.units
        run = form.record
        self.assertEqual((run.statement_method, run.threshold_kind, run.sga_rate), ("abc", "median", 15.0))
        run.action_compute()
        view = self._form(self.analyst, run)
        self.assertIn("do not use it", view.full_service_note)
        self.assertEqual(len(view.check_ids), 2)
        self.assertTrue(view.full_service_ids)
        self.assertEqual(view.whale_peak_rank, 6)

    def test_statement_method_is_hidden_without_an_abc_run(self):
        form = self._form(self.analyst)
        with self.assertRaises(AssertionError):
            form.statement_method = "abc"

    def test_only_the_controller_types_the_thresholds(self):
        run = self._portfolio_run()
        with self._form(self.controller, run) as form:
            form.threshold_kind = "fixed"
            form.threshold_margin_pct = 30.0
            form.threshold_cost_pct = 20.0
        self.assertEqual(self._a5_quadrants(run)["passive"], ["C01", "C04"])
        for user in (self.analyst, self.direction):
            form = self._form(user, run)
            with self.subTest(user=user.login), self.assertRaises(AssertionError):
                form.threshold_margin_pct = 1.0

    def test_direction_reads_checks_activities_and_opens_the_quadrant_actions(self):
        run = self._portfolio_run()
        view = self._form(self.direction, run)
        self.assertEqual(len(view.activity_line_ids), 10)
        worst = self._customer(run, self.partners["C10"])
        card = Form(worst.with_user(self.direction))
        self.assertEqual(card.quadrant, "aggressive")
        self.assertIn("discount", card.suggested_actions)
        self.assertEqual(len(card.activity_line_ids), 1)

    def test_whale_payload_of_the_products(self):
        run = self._portfolio_run().with_user(self.direction)
        payload = run.cmc_product_whale_json
        self.assertTrue(payload["rows"])
        self.assertFalse(any(row["arrival"] for row in payload["rows"]))
        self.assertTrue(payload["warning"])
        self.assertTrue(payload["note"])

    def test_product_row_opens_its_activities(self):
        run = self._portfolio_run()
        row = run.product_ids[:1]
        self.assertEqual(row.with_user(self.direction).action_cmc_open_bill()["res_model"], "cmc.abc.flow")


@tagged("post_install", "-at_install")
class TestViewsA5Screens(A5Case):
    """Orders, pricing, thresholds of the company and the menus by role."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.buyer = cls._a5_partner("Screen customer")
        cls.product = cls.env["product.product"].create({"name": "Screen wire", "list_price": 100.0})
        cls.standard = cls._a5_standard({cls.product: 56.0})
        cls._invoice(cls.buyer, [(cls.product, 150, 100.0, 0.0)], A5_DAY)
        cls._a5_activity("ORD", "Handle an order", 3000, layer="distribution")

    def test_order_row_opens_its_activities(self):
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        orders = self.env["sale.order"].sudo().concat(*[self._a5_order(self.buyer, self.product, 1) for _index in range(2)])
        abc = self._a5_abc({"ORD": [(obj, 1) for obj in self._a5_order_objects(orders)]})
        run = self._a5_run(abc, cost_version_id=self.standard.id)
        row = run.order_ids[0].with_user(self.direction)
        action = row.action_cmc_open_bill()
        flows = self._opened(action, self.direction)
        self.assertTrue(flows)
        self.assertEqual(flows.target_object_id, row.cost_object_id)

    def test_pricing_form(self):
        abc = self._a5_abc({"ORD": [(self._a5_customer(self.buyer), 3)]})
        run = self._a5_run(abc, cost_version_id=self.standard.id)
        with Form(self.env(user=self.analyst)["cmc.profit.pricing"]) as form:
            form.name = "Orders"
            form.profit_run_id = run
            form.order_amount = 1000.0
            with form.line_ids.new() as line:
                line.name = "In stock"
                line.activity_ids.add(self.acts["ORD"].activity)
        pricing = form.record
        self.assertEqual(pricing.available_activity_ids, self.acts["ORD"].activity)
        self.assertAlmostEqual(pricing.line_ids.order_cost, 1000.0, places=2)
        self.assertGreater(pricing.line_ids.break_even_amount, 1000.0)
        self.assertEqual(Form(pricing.with_user(self.direction)).name, "Orders")
        with self.assertRaises(AccessError):
            pricing.with_user(self.direction).write({"name": "Changed"})

    def test_company_thresholds_in_the_settings(self):
        form = Form(self.env["res.config.settings"].with_company(self.company))
        form.cmc_profit_threshold_kind = "fixed"
        form.cmc_profit_threshold_margin = 30.0
        form.cmc_profit_threshold_cost = 20.0
        form.save().execute()
        self.assertEqual(self.company.cmc_profit_threshold_kind, "fixed")

    def test_menus_by_role(self):
        Menu = self.env["ir.ui.menu"]
        menus = ["cmc_profitability.menu_cmc_profit_%s" % name for name in ("segment", "order", "pricing")]
        for user, visible in ((self.direction, True), (self.analyst, True), (self.controller, True), (self.responsible, False)):
            ids = Menu.with_user(user)._visible_menu_ids()
            for xmlid in menus:
                with self.subTest(user=user.login, menu=xmlid):
                    self.assertEqual(self.env.ref(xmlid).id in ids, visible)

    def test_sibling_menus_keep_unique_sequences(self):
        section = self.env.ref("cmc_profitability.menu_cmc_sec_profitability")
        sequences = self.env["ir.ui.menu"].sudo().search([("parent_id", "=", section.id)]).mapped("sequence")
        self.assertEqual(len(sequences), len(set(sequences)))

    def test_views_of_every_role_load(self):
        models = (RUN, CUSTOMER, "cmc.profit.product", "cmc.profit.order", "cmc.profit.segment", "cmc.profit.channel")
        for user in (self.analyst, self.controller, self.direction):
            for model in models:
                with self.subTest(user=user.login, model=model):
                    self.env(user=user)[model].get_views([(False, "list"), (False, "search"), (False, "form")])
