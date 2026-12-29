"""Screens of FS-0403: the Controller defines, the Analyst counts, the Responsible reads his quantities. And the shares of one document."""
from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests.common import Form, tagged

from .a_common import JAN_FROM, JAN_TO
from .test_a_fs0403 import Fs0403Case


@tagged("post_install", "-at_install")
class TestFs0403Views(Fs0403Case):
    def test_controller_defines_a_driver_with_its_rule(self):
        self._need("sale.order")
        env = self.env(user=self.controller)
        with Form(env["cmc.cost.driver"]) as form:
            form.name, form.code, form.measure_type, form.cmc_abc_level, form.source = "Orders", "F204FORM", "transaction", "batch", "documents"
            with form.count_rule_ids.new() as rule:
                rule.document_model, rule.date_field, rule.object_path = "sale.order", "date_order", "partner_id"
        self.assertEqual(form.record.count_rule_ids.document_model, "sale.order")

    def test_controller_defines_an_intermediate_object(self):
        with Form(self.env(user=self.controller)["cmc.abc.intermediate"]) as form:
            form.name, form.cost_object_driver_id = "Urgent orders", self.customer_orders
        obj = form.record.cost_object_id
        self.assertEqual((obj.cost_role, obj.cost_object_driver_id), ("intermediate", self.customer_orders))
        with Form(obj.with_user(self.controller)) as cost_object:
            cost_object.parent_id = self.obj_p1

    def test_controller_confirms_another_level_on_the_activity(self):
        machine_hours = self._a_driver("Machine hours", "F204MH", "duration", "unit")
        activity = self._a_activity(self.draft_model, self._a_process(self.draft_model), "Set up the machine", "A-ATT-01", driver=self.setup_hours)
        with Form(activity.with_user(self.controller)) as form:
            form.driver_id = machine_hours
            self.assertTrue(form.level_warning)
            form.level_confirmed = True
        self.assertEqual(activity.driver_id, machine_hours)

    def test_analyst_counts_from_the_dialog_of_the_run(self):
        self._need("sale.order")
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        driver = self._document_driver()
        env = self.env(user=self.analyst, context=dict(self.env.context, default_date_from=JAN_FROM, default_date_to=JAN_TO))
        with Form(env["cmc.abc.count"]) as form:
            form.driver_ids.add(driver)
        count = form.record
        action = count.action_cmc_count()
        self.assertEqual((action["res_id"], action["target"]), (count.id, "new"))
        self.assertEqual(count.line_ids.cost_object_id, customer)

    def test_analyst_opens_the_count_and_not_the_definitions(self):
        menus = self.env["ir.ui.menu"].with_user(self.analyst).load_menus(False)
        self.assertIn(self.env.ref("cmc_abc.menu_cmc_abc_count").id, menus)
        self.assertNotIn(self.env.ref("cmc_abc.menu_cmc_cfg_abc_driver").id, menus)
        dialog = self.env(user=self.analyst)["cmc.abc.count"].default_get(["date_from", "date_to"])
        self.assertEqual(dialog["date_from"], dialog["date_to"].replace(day=1), "opened from the menu: the current month")
        for model in ("cmc.cost.driver", "cmc.abc.intermediate"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                Form(self.env(user=self.analyst)[model])

    def test_responsible_reads_his_quantities_only(self):
        mine, other = self._enter(self.purchase_orders, {self.obj_p1: 5}), self._enter(self.setup_hours, {self.obj_p1: 30})
        env = self.env(user=self.responsible)
        views = env["cmc.measure.quantity"].get_views([(False, "list"), (False, "form")])
        self.assertIn("action_cmc_open_documents", views["views"]["list"]["arch"])
        self.assertFalse(etree.fromstring(views["views"]["list"]["arch"]).xpath("//header/button"), "the count is not his")
        self.assertEqual(env["cmc.measure.quantity"].search([("id", "in", (mine | other).ids)]).ids, mine.ids)
        with self.assertRaises(AccessError):
            env["cmc.abc.count"].create({"date_from": JAN_FROM, "date_to": JAN_TO})

    def test_version_form_shows_the_number_of_drivers(self):
        view = self.env.ref("cmc_abc.view_cmc_abc_model_form", raise_if_not_found=False)
        if not view:
            self.skipTest("the version form is not in this branch yet")
        arch = self.env["cmc.abc.model"].get_view(view.id, "form")["arch"]
        for name in ("driver_count", "driver_warning"):
            self.assertIn('name="%s"' % name, arch)

    def test_shares_of_one_document_add_up_to_it(self):
        # three thirds of one order are one order, not 0.99
        partner = self._a_customer("C08")[0]
        p3 = self.env["product.product"].create({"name": "F2-04 P3"})
        self._a_sale(partner, [self.p1, self.p2, p3])
        driver = self._document_driver(object_path="order_line.product_id")
        self._count(driver)
        self.assertAlmostEqual(sum(self._quantities(driver).values()), 1.0)
        self.assertEqual(sorted(self._quantities(driver).values()), [0.33, 0.33, 0.34])
        # and many of them do not push the cent to the same object every time
        for _i in range(2):
            self._a_sale(partner, [self.p1, self.p2, p3])
        self._count(driver)
        self.assertEqual(sorted(self._quantities(driver).values()), [1.0, 1.0, 1.0])
