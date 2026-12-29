"""RN-134 (DL-225): a line is perimeter-neutral only without a center and without a job."""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_account.tests.f2_01b_common import F201bCommon, OCT_DAY

from .e6_common import E6Mixin

JOB_GROUP = "cmc_hr_timesheet.group_cmc_project_manager"


class Rn134Mixin:
    @classmethod
    def _rn134_user(cls, login, group):
        return new_test_user(
            cls.env, login=login, name=login, groups="base.group_user,%s" % group,
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    @classmethod
    def _rn134_users(cls, tag):
        cls.pm101 = cls._rn134_user("%s_pm101" % tag, JOB_GROUP)
        cls.pm102 = cls._rn134_user("%s_pm102" % tag, JOB_GROUP)
        cls.responsible = cls._rn134_user("%s_resp" % tag, "cmc_base.group_cmc_responsible")

    def _seen(self, user, lines):
        self.env.invalidate_all()
        return self.env(user=user, su=False)["account.analytic.line"].search([("id", "in", lines.ids)])

    def _assert_row(self, lines, responsible, pm101, pm102):
        """One row of the DL-225 table: who sees `lines`; search and compute of the neutral flag agree."""
        self.assertTrue(lines, "precondition: the row has real lines")
        for user, expected in ((self.responsible, responsible), (self.pm101, pm101), (self.pm102, pm102)):
            self.assertEqual(self._seen(user, lines), lines if expected else lines.browse(), user.login)
        self.env.invalidate_all()
        searched = self.env["account.analytic.line"].search([("id", "in", lines.ids), ("cmc_perimeter_neutral", "=", True)])
        self.assertEqual(searched, lines.sudo().filtered("cmc_perimeter_neutral"), "search and compute disagree")


@tagged("post_install", "-at_install")
class TestRn134Transfer(Rn134Mixin, E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("RN134")
        cls._rn134_users("rn134t")
        cls.c101.user_id, cls.c102.user_id = cls.pm101, cls.pm102

    def test_labour_leg_on_c102(self):
        employee = self._employee("RN134 operaio")
        self._log(employee, self.c102, 40.0)
        run = self._run()
        legs = run.posted_line_ids.filtered(lambda line: line.account_id == self.acc_c102)
        self._assert_row(legs, False, False, True)


@tagged("post_install", "-at_install")
class TestRn134Lines(Rn134Mixin, F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._rn134_users("rn134l")
        cls.c102 = cls.env["account.analytic.account"].create(
            {"name": "F2B C-102", "code": "C-102", "plan_id": cls.plan.id, "company_id": cls.company.id}
        )
        Project = cls.env["project.project"].sudo()
        cls.job101, cls.job102 = [
            Project.create({"name": name, "account_id": account.id, "company_id": cls.company.id, "user_id": pm.id})
            for name, account, pm in (("C-101", cls.c101, cls.pm101), ("C-102", cls.c102, cls.pm102))
        ]

    def _line(self, account, **vals):
        return self.env["account.analytic.line"].create({
            "name": "RN134 %s" % account.name, account.plan_id._column_name(): account.id, "amount": -10.0, "date": OCT_DAY,
            "company_id": self.company.id, **vals,
        })

    def _account(self, name, plan=None):
        return self.env["account.analytic.account"].create(
            {"name": name, "plan_id": (plan or self.plan).id, "company_id": self.company.id}
        )

    def test_revenue_distributed_on_c102(self):
        move = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": OCT_DAY, "date": OCT_DAY,
            "invoice_line_ids": [Command.create({
                "name": "RN134", "quantity": 1.0, "price_unit": 900.0, "tax_ids": [Command.clear()],
                "analytic_distribution": {str(self.c102.id): 100.0},
            })],
        })
        move.action_post()
        lines = self._analytic(move)
        self.assertFalse(lines.project_id, "precondition: accounting writes the account, not the project")
        self._assert_row(lines, False, False, True)

    def test_refusal_names_the_job(self):
        line = self._line(self.c102)
        with self.assertRaisesRegex(AccessError, "no access to the data of job C-102"):
            line.with_user(self.pm101).read(["amount"])

    def test_cost_on_a_generic_account(self):
        self._assert_row(self._line(self._account("RN134 generico")), True, True, True)

    def test_archived_project_is_still_a_job(self):
        line = self._line(self.c102)
        self.job102.active = False
        self._assert_row(line, False, False, True)

    def test_job_account_on_another_plan_column(self):
        plan = self.env["account.analytic.plan"].create({"name": "RN134 piano"})
        account = self._account("RN134 commessa piano 2", plan)
        self.env["project.project"].sudo().create(
            {"name": "C-102 bis", "account_id": account.id, "company_id": self.company.id, "user_id": self.pm102.id}
        )
        line = self._line(account)
        self.assertNotEqual(plan._column_name(), "account_id", "precondition: another plan column")
        self._assert_row(line, False, False, True)

    def test_project_moved_to_another_account_resets_the_perimeter(self):
        account = self._account("RN134 nuovo conto")
        line = self._line(account)
        self.assertEqual(self._seen(self.responsible, line), line, "precondition: generic account (cache warm)")
        self.assertEqual(self._seen(self.pm101, self._line(self.c101)).account_id, self.c101, "precondition (cache warm)")
        self.job102.account_id = account
        self._assert_row(line, False, False, True)

    def test_internal_project_on_a_center_gives_no_center_to_the_pm(self):
        # an internal activity is not a job: managing it does not open the lines of its center
        self.env["project.project"].sudo().create(
            {"name": "MON attrezzaggi", "account_id": self.mon.id, "company_id": self.company.id, "user_id": self.pm101.id}
        )
        self.assertFalse(self._seen(self.pm101, self._line(self.mon)))
