"""Lot F, piece F5 - FS-0108 §6: «Consumptions by job», the stock lines booked on a job, grouped by job.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5. Action ``cmc_stock.action_cmc_stock_consumption_job`` and menu
``cmc_stock.menu_cmc_stock_consumption_job`` under Cost Recording for the CdG users. A job is an analytic account that is not a
center, on any plan (``stock.picking.cmc_job_id`` has no limit); the consumptions of the centers stay in «Stock Consumptions».
"""

from lxml import etree

from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from .e4_common import E4Common


@tagged("post_install", "-at_install")
class TestF5JobConsumption(E4Common):
    def setUp(self):
        super().setUp()
        self.to_job = self._lines(self._transfer([(self.r1, 2.0)], job=self.c101).move_ids)
        self.to_center = self._lines(self._transfer([(self.r1, 3.0)], center=self.man).move_ids)
        self.assertEqual((self.to_job.account_id, self.to_center.account_id), (self.c101, self.man), "precondition")

    def _action(self):
        action = self.env.ref("cmc_stock.action_cmc_stock_consumption_job", raise_if_not_found=False)
        self.assertTrue(action, "the action «Consumptions by job» is missing")
        return action

    def _shown(self, user):
        Line = self.env["account.analytic.line"].with_user(user)
        return Line.search(safe_eval(self._action().domain, {"uid": user.id}))

    def test_jobs_and_not_centers(self):
        """FS-0108 §6: the pick for the job is there, the pick for the center and a cost of the job without a stock move are not."""
        invoice_line = self.env["account.analytic.line"].create({
            "name": "F5 service on the job", "account_id": self.c101.id, "amount": -50.0, "date": self.today, "company_id": self.company.id,
        })
        shown = self._shown(self.analyst)
        self.assertIn(self.to_job, shown)
        self.assertNotIn(self.to_center, shown)
        self.assertNotIn(invoice_line, shown)

    def test_job_of_another_plan(self):
        """A job may live on the projects' plan: its consumption has no account on the plan of the centers and is a job all the same."""
        plan = self.env["account.analytic.plan"].create({"name": "F5 Jobs"})
        job = self.env["account.analytic.account"].create({"name": "F5 J-7", "plan_id": plan.id, "company_id": self.company.id})
        line = self._lines(self._transfer([(self.r1, 1.0)], job=job).move_ids)
        self.assertEqual(line[plan._column_name()], job, "precondition")
        self.assertIn(line, self._shown(self.analyst))

    def test_opens_grouped_by_job(self):
        """FS-0108 §6: the list opens grouped by job, by a group_by of the action or by a default filter of its search view."""
        action = self._action()
        self.assertEqual(action.res_model, "account.analytic.line")
        context = safe_eval(action.context or "{}", {"uid": self.analyst.id})
        group_by = context.get("group_by") or []
        found = [group_by] if isinstance(group_by, str) else list(group_by)
        arch = self.env["account.analytic.line"].with_user(self.analyst).get_views(
            [(action.search_view_id.id, "search")]
        )["views"]["search"]["arch"]
        for key, value in context.items():
            if value and key.startswith("search_default_"):
                name = key.removeprefix("search_default_")
                found += [
                    safe_eval(node.get("context"), {"uid": self.analyst.id}).get("group_by")
                    for node in etree.fromstring(arch).iter("filter") if node.get("name") == name and node.get("context")
                ]
        self.assertIn("account_id", found)

    def test_group_rows_show_the_cost(self):
        """Grouped by job, the group row has the cost of the picks of the job."""
        cost = -sum(self.to_job.mapped("amount"))
        self.assertTrue(cost, "precondition")
        result = self.env["account.analytic.line"].with_user(self.analyst).web_read_group(
            safe_eval(self._action().domain, {"uid": self.analyst.id}) + [("account_id", "=", self.c101.id)],
            ["account_id"], ["cmc_cost_amount:sum"],
        )
        self.assertEqual([group["cmc_cost_amount:sum"] for group in result["groups"]], [cost])

    def test_menu_for_the_controlling_groups(self):
        """The entry is under Cost Recording, for Analyst and Controller; the warehouse does not see it."""
        menu = self.env.ref("cmc_stock.menu_cmc_stock_consumption_job", raise_if_not_found=False)
        self.assertTrue(menu, "the menu «Consumptions by job» is missing")
        self.assertEqual(menu.action, self._action())
        self.assertIn(str(self.env.ref("cmc_base.menu_cmc_tab_recording").id), (menu.parent_path or "").split("/"))
        self.assertIn(self.env.ref("cmc_base.group_cmc_user"), menu.group_ids)
        for user, visible in ((self.analyst, True), (self.controller, True), (self.warehouse_user, False), (self.stock_manager, False)):
            with self.subTest(user=user.name):
                self.assertEqual(menu.id in self.env["ir.ui.menu"].with_user(user)._visible_menu_ids(), visible)
