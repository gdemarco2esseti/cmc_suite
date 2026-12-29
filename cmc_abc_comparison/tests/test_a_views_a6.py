"""Screens of FS-0411 per role, plus the two points of the lot: closed months and hours transferred to jobs."""

from datetime import date

from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from .test_a_fs0411 import TRIMAKE, ComparisonCase, TrimakeCase


@tagged("post_install", "-at_install")
class TestA6Screens(TrimakeCase):
    def _views(self, user, xmlid, **context):
        action = self.env.ref(xmlid)
        views = [(view_id or False, mode) for view_id, mode in action.sudo().views]
        if (False, "search") not in views:
            views.append((False, "search"))
        model = self.env(user=user, context=dict(self.env.context, **context))[action.sudo().res_model]
        return {mode: etree.fromstring(view["arch"]) for mode, view in model.get_views(views)["views"].items()}

    def _fields_of(self, record, arch):
        names = [node.get("name") for node in arch.iter("field") if not any(parent.tag == "field" for parent in node.iterancestors())]
        return record.web_read(dict.fromkeys(names, {}))

    def test_screens_of_the_comparison(self):
        comparison = self._c_comparison()
        for user in (self.analyst, self.controller, self.direction):
            with self.subTest(user=user.login):
                arches = self._views(user, "cmc_abc_comparison.action_cmc_abc_comparison")
                self.assertEqual(set(arches), {"list", "form", "search"})
                self.assertTrue(self._fields_of(comparison.with_user(user), arches["form"]))

    def test_buttons_per_role(self):
        for user, expected in (
            (self.direction, set()), (self.analyst, {"action_compute", "action_reset_to_draft"}),
            (self.controller, {"action_compute", "action_reset_to_draft", "action_cmc_confirm", "action_cmc_unconfirm"}),
        ):
            with self.subTest(user=user.login):
                form = self._views(user, "cmc_abc_comparison.action_cmc_abc_comparison")["form"]
                self.assertEqual({node.get("name") for node in form.xpath("//header/button")}, expected)

    def test_matrix(self):
        comparison = self._c_comparison()
        arches = self._views(self.direction, "cmc_abc_comparison.action_cmc_abc_comparison_matrix", active_id=comparison.id)
        self.assertEqual(arches["kanban"].get("default_group_by"), "quadrant")
        groups = self.env(user=self.direction, context=dict(self.env.context, read_group_expand=True))["cmc.abc.comparison.line"].web_read_group(
            [("comparison_id", "=", comparison.id)], ["quadrant"], ["__count"])["groups"]
        # the four quadrants are columns, the empty ones included
        self.assertEqual(len(groups), 4)

    def test_main_cause_first(self):
        line = self._c_line(self._c_comparison(), self.x).with_user(self.direction)
        line.env.invalidate_all()  # read as the form does, in the order of the model
        self.assertEqual(line.detail_ids[0].activity_id, line.main_activity_id)
        self.assertEqual(line.detail_ids.filtered("is_main_cause"), line.detail_ids[0])

    def test_responsible_list(self):
        self._c_comparison()
        chief = self.users["chief"]
        arches = self._views(chief, "cmc_abc_comparison.action_cmc_abc_comparison_line")
        self.assertFalse(arches["form"].xpath("//header/button"))
        lines = self.env(user=chief)["cmc.abc.comparison.line"].search([])
        self.assertEqual(len(lines), 3)
        self.assertTrue(self._fields_of(lines, arches["list"]))
        self.assertTrue(self._fields_of(lines[:1], arches["form"]))
        detail = arches["form"].xpath("//field[@name='detail_ids']//field")
        self.assertTrue(lines.detail_ids.web_read(dict.fromkeys([node.get("name") for node in detail], {"fields": {"display_name": {}}})))
        grouped = self.env(user=chief)["cmc.abc.comparison.line"].web_read_group([], ["comparison_name"], ["__count"])
        self.assertEqual(len(grouped["groups"]), 1)

    def test_settings(self):
        admin = self.env.ref("base.user_admin")
        admin.group_ids += self.env.ref("cmc_base.group_cmc_manager")
        arch = etree.fromstring(self.env["res.config.settings"].with_user(admin).get_view(view_type="form")["arch"])
        self.assertTrue(arch.xpath("//field[@name='cmc_quadrant_volume']"))
        self.assertTrue(arch.xpath("//field[@name='cmc_quadrant_complexity']"))

    def test_closed_month(self):
        # DL-369: the comparison writes no fact of the period and reads two confirmed runs
        self.env["cmc.control.period"].create({"company_id": self.e_company.id, "date": date(2027, 12, 1)}).with_user(self.controller).action_close()
        comparison = self._c_comparison(user=self.analyst)
        comparison = comparison.with_user(self.controller)
        self.assertEqual(comparison.state, "done")
        comparison.action_cmc_confirm()
        comparison.action_cmc_unconfirm()
        comparison.action_reset_to_draft()
        self.assertEqual(comparison.state, "draft")

    def test_responsible_cannot_open_the_comparisons(self):
        with self.assertRaises(AccessError):
            self.env(user=self.users["chief"])["cmc.abc.comparison"].search([])


@tagged("post_install", "-at_install")
class TestA6JobHours(ComparisonCase):
    """A full costing without cost sheets after a labour transfer: the hours left the centers for a job that only ABC reads."""

    def test_hours_transferred_to_jobs(self):
        if "cmc.labour.transfer" not in self.env:
            self.skipTest("cmc_hr_timesheet not installed")
        shop = self._c_shop(2027, TRIMAKE, code="J")
        company = self.e_company
        company.cmc_labour_rate_mode = "employee"
        account = self.env["account.analytic.account"].create({"name": "Job J-1", "plan_id": self.e_plan.id, "company_id": company.id})
        project = self.env["project.project"].create({"name": "J-1", "account_id": account.id, "company_id": company.id, "cmc_timesheet_usage": "job"})
        employee = self.env["hr.employee"].create({"name": "Worker J", "company_id": company.id, "hourly_cost": 30, "cmc_center_id": shop.plant.id})
        self.env["account.analytic.line"].create({
            "name": "job hours", "project_id": project.id, "employee_id": employee.id, "unit_amount": 100, "date": date(2027, 3, 1), "company_id": company.id,
        })
        transfer = self.env(user=self.analyst)["cmc.labour.transfer"].create({"name": "Transfer 2027", "company_id": company.id, **shop.span})
        transfer.action_compute()
        costing = self._c_costing(
            shop, base="single", single_driver_id=shop.drivers["hours"].id,
            line_ids=[
                Command.create({"product_id": shop.products[name].id, "center_id": shop.plant.id, "driver_id": shop.drivers["hours"].id, "driver_qty": row["hours"]})
                for name, row in TRIMAKE.items()
            ],
        )
        self.assertFalse(costing._cmc_is_sheet())
        comparison = self._c_comparison(costing, self._c_abc(shop))
        self._c_assert_item(comparison, "jobs", 3000, 3000)
        self._c_assert_item(comparison, "other_objects", 0, 0)
        # 654,500 of overhead and 260,500 of materials and labour: the transfer moves cost, it adds none
        self._c_assert_item(comparison, "total", 915000, 915000)
        self.assertAlmostEqual(comparison.unexplained_difference, 0, places=2)
