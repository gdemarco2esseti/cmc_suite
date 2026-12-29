"""Spec 04 lot A1, screens: the main flows through the forms and the menus, each acting as its role."""

from datetime import date

from odoo.tests import Form
from odoo.tests.common import tagged

from .a_common import AbcModelCase

MENUS = {
    "controller": (
        "menu_cmc_abc_model", "menu_cmc_abc_version_compare", "menu_cmc_abc_campaign", "menu_cmc_cfg_abc_model", "menu_cmc_cfg_abc_process",
        "menu_cmc_cfg_abc_attribute", "menu_cmc_abc_campaign_line",
    ),
    "analyst": ("menu_cmc_abc_model", "menu_cmc_abc_version_compare", "menu_cmc_abc_campaign", "menu_cmc_abc_campaign_line"),
    "direction": ("menu_cmc_abc_model", "menu_cmc_abc_version_compare", "menu_cmc_abc_campaign", "menu_cmc_abc_campaign_line"),
    "responsible": ("menu_cmc_abc_campaign_line",),
}


@tagged("post_install", "-at_install")
class TestA1Views(AbcModelCase):
    def _open(self, menu, user):
        """What the client does on a menu click: run the action, load its views, read the first page."""
        action = menu.sudo().action
        env = self.env(user=user)
        if action._name == "ir.actions.server":
            action = env["ir.actions.server"].browse(action.id).run()
        else:
            action = env["ir.actions.act_window"]._for_xml_id(action.get_external_id()[action.id])
        model = env[action["res_model"]]
        views = model.get_views(action["views"])["views"]
        if "list" in views:
            model.search([], limit=1)
        return action, views

    def test_every_menu_opens_for_its_role(self):
        for role, names in MENUS.items():
            user = getattr(self, role)
            visible = self.env["ir.ui.menu"].with_user(user).load_menus(False)
            for name in names:
                with self.subTest(role=role, menu=name):
                    menu = self.env.ref("cmc_abc.%s" % name)
                    self.assertIn(menu.id, visible)
                    self._open(menu, user)
        reachable = self.env["ir.ui.menu"].with_user(self.responsible).load_menus(False)
        self.assertNotIn(self.env.ref("cmc_abc.menu_cmc_abc_model").id, reachable)

    def test_controller_creates_approves_and_copies_a_version(self):
        with Form(self.env["cmc.abc.model"].with_user(self.controller)) as form:
            form.name = "Model 2"
            form.date_from = date(2028, 1, 1)
            form.date_to = date(2028, 12, 31)
            form.assumptions = "One average salary"
        model = form.record
        with Form(self.env["cmc.abc.activity"].with_user(self.analyst).with_context(default_model_id=model.id)) as form:
            form.name = "Produce"
            form.code = "P-PROD"
            form.node_type = "process"
        process = form.record
        with Form(self.env["cmc.abc.activity"].with_user(self.analyst).with_context(default_model_id=model.id)) as form:
            self.assertEqual(form.model_id, model)
            form.name = "Set up the machine"
            form.code = "A-ATT-01"
            form.process_id = process
            form.center_id = self.press
            form.cost_level = "batch"
            form.driver_id = self.setup_hours
        activity = form.record
        self.assertEqual(activity.parent_id, process)
        model.with_user(self.controller).action_cmc_approve()
        action = model.with_user(self.controller).action_cmc_new_version()
        with Form(self.env["cmc.abc.model"].with_user(self.controller).browse(action["res_id"])) as form:
            self.assertEqual(form.state, "draft")
            self.assertEqual(form.origin_id, model)
            self.assertEqual(len(form.activity_ids), 2)

    def test_controller_confirms_an_oversized_model_on_the_form(self):
        with Form(self.draft_model.with_user(self.controller)) as form:
            form.date_from = date(2029, 1, 1)
            form.date_to = date(2029, 12, 31)
            form.max_activity_count = 0
            form.assumptions = "x"
        self._a_activity(self.draft_model, self._a_process(self.draft_model), "Set up the machine", "A-1", driver=self.setup_hours)
        with Form(self.draft_model.with_user(self.controller)) as form:
            self.assertTrue(form.approval_warning)
            form.approval_confirmed = True
        self.draft_model.with_user(self.controller).action_cmc_approve()
        self.assertEqual(self.draft_model.state, "approved")

    def test_responsible_saves_a_judgement_from_the_menu_list(self):
        process = self._a_process(self.draft_model)
        chase = self._a_activity(self.draft_model, process, "Chase suppliers", "A-ACQ-01", center=self.purchasing, driver=self.purchase_orders)
        with Form(self.env["cmc.abc.campaign"].with_user(self.controller)) as form:
            form.name = "Attributes 2027"
            form.model_id = self.draft_model
        campaign = form.record
        campaign.action_cmc_open()
        menu = self.env.ref("cmc_abc.menu_cmc_abc_campaign_line")
        action, views = self._open(menu, self.responsible)
        self.assertNotIn("last_cost", views["list"]["arch"])
        line = self.env["cmc.abc.campaign.line"].with_user(self.responsible).search([("campaign_id.state", "=", "open")])
        self.assertEqual(line.activity_id, chase)
        spec = {name: {"fields": {"display_name": {}}} for name in ("campaign_id", "center_id", "activity_id", "value_added_id")}
        line.web_save({"value_added_id": self._a_value("VA_CLASS", "VA2").id}, spec)
        self.assertEqual(chase._cmc_attribute_value("VA_CLASS").code, "VA2")
        with Form(campaign.with_user(self.direction)) as form:
            self.assertEqual(len(form.line_ids), 1)

    def test_responsible_reads_the_cost_only_when_the_campaign_is_not_blind(self):
        model = self._a_new_version(self.approved_model)
        copy = self._a_copy_content(self.content, model)
        run = self._a_run(copy)
        self.assertEqual(run.state, "done")
        campaign = self.env["cmc.abc.campaign"].with_user(self.controller).create({"name": "Open", "model_id": model.id, "blind": False})
        campaign.action_cmc_open()
        menu = self.env.ref("cmc_abc.menu_cmc_abc_campaign_line")
        _action, views = self._open(menu, self.responsible)
        self.assertIn("last_cost", views["list"]["arch"])
        line = campaign.line_ids.filtered(lambda ln: ln.activity_id == copy.chase).with_user(self.responsible)
        self.assertAlmostEqual(line.last_cost, 7100.0, places=2)

    def test_run_and_checks_from_the_forms(self):
        run = self._a_run()
        with Form(run.with_user(self.analyst)) as form:
            self.assertEqual(form.model_id, self.approved_model)
            self.assertEqual(len(form.check_ids), 2)  # conservation, and resources = pools + not assigned (FS-0402)
        action = self.env.ref("cmc_abc.action_cmc_abc_run_compare").with_user(self.analyst).with_context(
            active_model="cmc.abc.run", active_ids=(run | self._a_run()).ids).run()
        with Form(self.env[action["res_model"]].with_user(self.analyst).with_context(action["context"])) as form:
            self.assertEqual(form.base_run_id, run)
        form.record.action_compute()
        self.assertEqual(len(form.record.line_ids), 2)
        self.assertAlmostEqual(form.record.base_total, form.record.new_total, places=2)

    def test_version_buttons_open_its_content(self):
        arch = self.env["cmc.abc.model"].with_user(self.analyst).get_view(view_type="form")["arch"]
        self.assertNotIn("action_cmc_approve", arch)
        for xmlid in ("action_cmc_abc_model_activities", "action_cmc_abc_model_resources", "action_cmc_abc_model_runs"):
            self.assertIn(str(self.env.ref("cmc_abc.%s" % xmlid).id), arch)
        resources = self.env["cmc.abc.resource"].with_user(self.controller).with_context(default_model_id=self.draft_model.id)
        with Form(resources) as form:
            form.name = "Press people"
            form.code = "F204R9"
            form.center_id = self.press
        self.assertEqual(form.record.model_id, self.draft_model)
