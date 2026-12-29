"""Screens of FS-0404 / FS-0405: capacity sheets, CAM-I report, the run with its checks, the drill-down to the pools."""
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .test_a_fs0405 import CapacityCase

SHEET = "cmc.abc.capacity.sheet"


@tagged("post_install", "-at_install")
class TestFs0405Views(CapacityCase):
    def _arch(self, model, view_type, user):
        return etree.fromstring(self.env(user=user)[model].get_view(view_type=view_type)["arch"])

    def test_analyst_estimates_from_the_percent_of_theoretical(self):
        desk = self._e_desk(model=self.model)
        with Form(self.env(user=self.analyst)[SHEET]) as form:
            form.model_id, form.activity_id, form.capacity_theoretical, form.practical_percent = self.model, desk.activity, 211200, 75
        self.assertEqual(form.record.capacity_practical, 158400)

    def test_controller_types_the_practical_capacity_with_its_reason(self):
        desk = self._e_desk(model=self.model)
        with Form(self.env(user=self.controller)[SHEET]) as form:
            form.model_id, form.activity_id = self.model, desk.activity
            form.practical_method = "manual"
            form.capacity_practical, form.manual_reason, form.budget_cost, form.capacity_budget = 5000, "Ten people", 280000, 4000
        self.assertRecordValues(form.record, [{"capacity_practical": 5000, "rate_budget": 70.0, "rate_practical": 56.0}])

    def test_controller_names_the_beneficiaries_of_the_peak(self):
        desk = self._e_desk(model=self.model)
        with Form(self.env(user=self.controller)[SHEET]) as form:
            form.model_id, form.activity_id, form.capacity_theoretical = self.model, desk.activity, 1000
            form.extra_reason, form.peak_qty = "peak", 100
            form.peak_object_ids.add(desk.first)
        self.assertEqual(form.record.peak_object_ids, desk.first)

    def test_direction_and_responsible_open_the_sheet_read_only(self):
        desk = self._k1()
        desk.center.cmc_manager_id = self.responsible
        for user in (self.direction, self.responsible):
            with self.subTest(user=user.login):
                self.assertEqual(Form(desk.sheet.with_user(user)).rate_practical, 56.0)
                with self.assertRaises(AccessError):
                    desk.sheet.with_user(user).capacity_normal = 1

    def test_controller_classifies_the_hours_of_the_cam_report(self):
        desk = self._e_desk(cost=175200, model=self.model)
        with Form(self.env(user=self.controller)["cmc.abc.cam.report"]) as form:
            form.resource_id, form.date_from, form.date_to = desk.resource, "2028-01-01", "2028-01-31"
            form.capacity_theoretical = 8760
            for state, reason, hours in (("productive", False, 4800), ("non_productive", "setup", 1200), ("idle", "policy", 2000)):
                with form.line_ids.new() as line:
                    line.state = state
                    if reason:
                        line.reason = reason
                    line.hours = hours
        self.assertRecordValues(form.record, [{"productive_amount": 96000.0, "non_productive_amount": 24000.0, "idle_amount": 40000.0}])
        self.assertIn("760", form.record.unclassified_label)
        self.assertEqual(Form(form.record.with_user(self.direction)).total_cost, 175200.0)

    def test_analyst_opens_a_refused_run_with_its_red_check(self):
        desk = self._k1()
        resource_lines = [(0, 0, {"resource_id": desk.resource.id, "activity_id": desk.activity.id, "percent": 95})]
        run = self._e_compute(self._e_desk_run_vals(desk, (2850, 950), resource_line_ids=resource_lines))
        self.assertEqual(run.state, "draft")
        self.assertIn("error", run.check_ids.mapped("status"))
        arch = self._arch("cmc.abc.run", "form", self.analyst)
        self.assertTrue(arch.xpath("//div[@name='refused_run']"))
        page = arch.xpath("//page[@name='checks']")[0]
        self.assertEqual(page.get("invisible"), "not check_ids")
        self.assertTrue(page.xpath(".//field[@name='message']"))
        self.assertEqual(arch.xpath("//notebook/page")[0].get("name"), "checks")
        self.assertEqual(len(Form(run).check_ids), len(run.check_ids))

    def test_analyst_chooses_the_rate_of_a_version_run(self):
        desk = self._k1()
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_desk_run_vals(desk, (2850, 950)))
        with Form(run) as form:
            form.rate_type, form.upper_levels = "budget", "descend"
        run.action_compute()
        self.assertEqual(run.rate_note, "rate not at practical capacity")
        self.assertAlmostEqual(Form(run).volume_variance, -14000.0)

    def test_direction_drills_from_the_bill_to_the_pool_and_its_entries(self):
        desk = self._k1()
        run = self._k1_run(desk)
        result = self._e_result(run, desk.first).with_user(self.direction)
        action = result.action_cmc_bill_of_activities()
        lines = self._e_opened(action, self.direction)
        line = lines.filtered("activity_id")
        pool_action = line.action_cmc_open_pool()
        # the first view of the action is the one the web client opens
        self.assertEqual(pool_action["view_mode"].split(",")[0], "form")
        pool = self._e_opened(pool_action, self.direction)
        self.assertEqual(Form(pool).rate, 56.0)
        flows = self._e_opened(pool.action_cmc_bill_of_costs(), self.direction)
        entries = self._e_opened(flows.filtered(lambda f: f.stage == "resource").action_cmc_open_entries(), self.direction)
        self.assertAlmostEqual(-sum(entries.mapped("amount")), 273600.0)
        for view_type in ("list", "form", "pivot", "search"):
            self.env(user=self.direction)["cmc.abc.bill.line"].get_view(view_type=view_type)

    def test_responsible_opens_the_pools_of_his_centre(self):
        desk = self._k1()
        run = self._k1_run(desk)
        desk.center.cmc_manager_id = self.responsible
        pool = self.env(user=self.responsible)["cmc.abc.activity.cost"].search([("run_id", "=", run.id)])
        self.assertEqual(Form(pool).responsibility_id, self.sales_direction)
        self.assertTrue(self._e_opened(pool.action_cmc_bill_of_costs(), self.responsible))

    def test_responsible_reaches_his_pools_and_sheets_from_the_menu(self):
        # FS-0404 par. 3, FS-0405 par. 3: read rights without a menu are of no use
        desk = self._k1()
        desk.center.cmc_manager_id = self.responsible
        other = self._e_desk(code="OTH", cost=1000, model=self.model)
        run = self._e_compute({
            **self._e_desk_run_vals(desk, (2850, 950)),
            "resource_line_ids": [Command.create({"resource_id": d.resource.id, "activity_id": d.activity.id, "percent": 100}) for d in (desk, other)],
            "line_ids": [self._e_edge(d.activity, d.first, qty) for d, qty in ((desk, 3800), (other, 10))],
        })
        env = self.env(user=self.responsible)
        visible = env["ir.ui.menu"]._visible_menu_ids()
        for name, model in (("my_pools", "cmc.abc.activity.cost"), ("my_capacity", SHEET)):
            with self.subTest(menu=name):
                menu = self.env.ref("cmc_abc.menu_cmc_abc_%s" % name)
                self.assertIn(menu.id, visible)
                self.assertEqual(menu.action.res_model, model)
                env[model].get_views([(False, "list"), (False, "form"), (False, "search")])
        action = env["ir.actions.act_window"]._for_xml_id("cmc_abc.action_cmc_abc_my_pools")
        rows = env["cmc.abc.activity.cost"].search([*safe_eval(action["domain"]), ("run_id", "=", run.id)])
        self.assertEqual(rows.activity_id, desk.activity)
        rows.web_read({name: {} for name in ("activity_id", "total_cost", "used_qty", "rate", "unused_cost")})

    def test_menus_of_the_capacity_screens(self):
        sheets, cam, cfg = (self.env.ref("cmc_abc.menu_cmc_%s" % name).id for name in
                            ("abc_capacity_sheet", "abc_cam_report", "cfg_abc_capacity_sheet"))
        for user, expected in ((self.responsible, set()), (self.direction, {sheets, cam}), (self.analyst, {sheets, cam}),
                               (self.controller, {sheets, cam, cfg})):
            with self.subTest(user=user.login):
                menus = self.env["ir.ui.menu"].with_user(user).load_menus(False)
                self.assertEqual({sheets, cam, cfg} & set(menus), expected)
        unused = self.env.ref("cmc_abc.action_cmc_abc_unused_capacity")
        self.assertIn("responsibility_id", unused.context)

    def test_controller_sets_the_tolerance_of_the_company(self):
        admin = self._a_user("f204_settings", "cmc_base.group_cmc_manager,base.group_system")
        with Form(self.env(user=admin)["res.config.settings"]) as form:
            form.cmc_abc_tolerance = 0.5
        form.record.execute()
        self.assertEqual(self.company_a.cmc_abc_tolerance, 0.5)
