"""RN-134 / RN-136b (DL-225): stock consumptions carry a job and are never intragroup."""

from odoo import Command
from odoo.tests.common import new_test_user, tagged

from .e4_common import E4Common


@tagged("post_install", "-at_install")
class TestRonin16Stock(E4Common):
    def _user(self, login, group):
        return new_test_user(
            self.env, login=login, name=login, groups="base.group_user,%s" % group,
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)],
        )

    def _seen(self, user, lines):
        self.env.invalidate_all()
        return self.env(user=user, su=False)["account.analytic.line"].search([("id", "in", lines.ids)])

    def test_pick_on_a_job(self):
        if not self.env.ref("cmc_hr_timesheet.group_cmc_project_manager", raise_if_not_found=False):
            self.skipTest("cmc_hr_timesheet not installed")
        pm101 = self._user("r16_pm101", "cmc_hr_timesheet.group_cmc_project_manager")
        pm102 = self._user("r16_pm102", "cmc_hr_timesheet.group_cmc_project_manager")
        responsible = self._user("r16_resp", "cmc_base.group_cmc_responsible")
        c102 = self.env["account.analytic.account"].create({"name": "C-102", "plan_id": self.plan.id, "company_id": self.company.id})
        for name, account, pm in (("C-101", self.c101, pm101), ("C-102", c102, pm102)):
            self.env["project.project"].sudo().create(
                {"name": name, "account_id": account.id, "company_id": self.company.id, "user_id": pm.id}
            )
        lines = self._lines(self._transfer([(self.mr, 125)], job=c102).move_ids)
        self.assertAlmostEqual(sum(lines.mapped("amount")), -5000.0, 2, msg="precondition: the pick of 5,000 on C-102")
        self.assertFalse(self._seen(responsible, lines))
        self.assertFalse(self._seen(pm101, lines))
        self.assertEqual(self._seen(pm102, lines), lines)

    def test_pick_on_a_job_account_without_project(self):
        responsible = self._user("r16_resp2", "cmc_base.group_cmc_responsible")
        lines = self._lines(self._transfer([(self.mr, 10)], job=self.c101).move_ids)
        self.assertTrue(lines, "precondition: the consumption is booked")
        if "project.project" in self.env:
            self.assertFalse(self.env["project.project"].search([("account_id", "=", self.c101.id)]), "precondition: no project")
        self.assertFalse(self._seen(responsible, lines))
        self.assertFalse(lines.cmc_perimeter_neutral)
        self.assertFalse(lines.search([("id", "in", lines.ids), ("cmc_perimeter_neutral", "=", True)]))

    def test_delivery_to_a_sister_company(self):
        sister = self.env["res.company"].create({"name": "R16 Sorella", "currency_id": self.company.currency_id.id})
        move = self._deliver(self.m1, 10, sister.partner_id).move_ids
        cost = self._lines(move)
        self.assertEqual(cost.partner_id, sister.partner_id, "precondition: the cost line names the sister company")
        self.assertRecordValues(cost, [{"cmc_intragroup": False, "cmc_counterpart_company_id": False}])
        revenue = self.env["account.analytic.line"].create({
            "name": "ricavo", "account_id": self.com.id, "amount": 500.0, "date": self.today, "company_id": self.company.id,
            "partner_id": sister.partner_id.id,
        })
        self.assertRecordValues(revenue, [{"cmc_intragroup": True, "cmc_counterpart_company_id": sister.id}])
