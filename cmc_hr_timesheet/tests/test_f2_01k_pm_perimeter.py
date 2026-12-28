"""FS-0111 US-02 / AC-05 - DL-113 / DL-114 (lot D1): the perimeter of the Project manager CdG.

CONTRACT (see ``cmc_base/tests/f2_01k_common.py``)
- ``cmc_hr_timesheet.group_cmc_project_manager`` (NEW, own privilege, not in the CdG chain);
- jobs of the perimeter = ``project.project`` with ``user_id`` = user (``res.users.cmc_perimeter_job_ids``);
- rule on ``account.analytic.line`` for the PM: (no center and no job) OR project in perimeter; a direct access to a
  line of another job says "You have no access to the data of job <code>";
- Responsible + PM = the union of the two perimeters, never another's center (DL-114);
- the rule cache is cleared when ``project.user_id`` changes.

Fixture (FS-0111 §7.1 #5, FS-0107): October 2026, S. Riva PM of C-101 (400 h, 15,000.00 = 400 h x 37.50) and not of
C-102 (200 h, 7,500.00); the timesheets are produced by hr_timesheet itself (hours x employee hourly cost).
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import (
    JOB_MSG,
    MANAGER_FIELD,
    NEUTRAL,
    OCT_FROM,
    OCT_TO,
    PERIMETER_JOBS,
    PROJECT_MANAGER,
    RESPONSIBLE,
    F201kMixin,
)

HOURLY_COST = 37.5
HOURS = {"c101": 400.0, "c102": 200.0}
CHUNK = 50.0


@tagged("post_install", "-at_install")
class TestF201kPmPerimeter(F201kMixin, TransactionCase):
    """FS-0111 US-02: the Project manager sees only his jobs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KJ")
        cls.riva = cls._f2k_user("f2kj_riva", "S. Riva", PROJECT_MANAGER)
        cls.other_pm = cls._f2k_user("f2kj_other_pm", "O. Altro", PROJECT_MANAGER)
        Account = cls.env["account.analytic.account"]
        cls.projects = {}
        for key, code, pm in (("c101", "C-101", cls.riva), ("c102", "C-102", cls.other_pm)):
            account = Account.create({"name": code, "code": code, "plan_id": cls.plan.id, "company_id": cls.company.id})
            cls.projects[key] = cls.env["project.project"].create(
                {"name": code, "account_id": account.id, "company_id": cls.company.id, "user_id": pm.id}
            )
        cls.c101, cls.c102 = cls.projects["c101"], cls.projects["c102"]
        employee = cls.env["hr.employee"].create({"name": "F2KJ Operaio", "hourly_cost": HOURLY_COST, "company_id": cls.company.id})
        vals = []
        for key, hours in HOURS.items():
            for i in range(int(hours // CHUNK)):
                vals.append({"name": "ore", "project_id": cls.projects[key].id, "employee_id": employee.id,
                             "unit_amount": CHUNK, "date": date(2026, 10, 1 + i)})
        cls.timesheets = cls.env["account.analytic.line"].create(vals)

    def _job_lines(self, user, project):
        return self._f2k_lines(user, [("project_id", "=", project.id)])

    def test_fixture_job_figures(self):
        # fixture check (not the feature): hr_timesheet values C-101 at 400 h x 37.50 = 15,000.00
        c101 = self.timesheets.filtered(lambda line: line.project_id == self.c101)
        self.assertAlmostEqual(sum(c101.mapped("unit_amount")), 400.0, places=2)
        self.assertAlmostEqual(-sum(c101.mapped("amount")), 15000.0, places=2)

    # ---- AC-05 -------------------------------------------------------------------------------------

    def test_ac05_pm_sees_his_job(self):
        # AC-05: Riva opens the labour of October: C-101, 400 h, 15,000.00
        self._f2k_require(PROJECT_MANAGER)
        lines = self._f2k_lines(self.riva, [("project_id", "in", (self.c101 | self.c102).ids)])
        self.assertEqual(lines.mapped("project_id"), self.c101)
        self.assertAlmostEqual(sum(lines.mapped("unit_amount")), 400.0, places=2)
        domain = [("project_id", "!=", False), ("date", ">=", OCT_FROM), ("date", "<=", OCT_TO)]
        self.assertAlmostEqual(self._f2k_total(self.riva, domain), 15000.0, places=2)

    def test_ac05_pm_does_not_see_another_job(self):
        # AC-05: «e non C-102»
        self._f2k_require(PROJECT_MANAGER)
        self.assertTrue(self._job_lines(self.other_pm, self.c102), "precondition: the PM of C-102 sees it")
        self.assertFalse(self._job_lines(self.riva, self.c102))

    def test_ac05_direct_link_to_another_job(self):
        # §11: «Non hai accesso ai dati della commessa C-102»
        self._f2k_require(PROJECT_MANAGER)
        line = self.timesheets.filtered(lambda line: line.project_id == self.c102)[:1]
        with self.assertRaisesRegex(UserError, JOB_MSG % "C-102"):  # AccessError is a UserError
            line.with_user(self.riva).read(["unit_amount"])

    def test_pm_perimeter_field(self):
        # §5.4: the computed perimeter lists his jobs
        self._f2k_require(PROJECT_MANAGER, PERIMETER_JOBS)
        self.assertEqual(self.riva.cmc_perimeter_job_ids, self.c101)

    def test_pm_sees_no_center_but_the_neutral_lines(self):
        # DL-114: a PM only sees no center line; the neutral branch (no center, no job) stays visible
        self._f2k_require(PROJECT_MANAGER)
        lines = self._f2k_lines(self.riva)
        self.assertTrue(lines & self.timesheets, "precondition: he reads his job")
        self.assertFalse(lines & self.oct_lines)
        self.assertIn(self.neutral_line, lines)
        self.assertAlmostEqual(-self.neutral_line.amount, NEUTRAL, places=2)

    def test_pm_change_of_project_manager(self):
        # DL-113: C-102 goes to Riva -> he sees it at once (rule cache cleared on project.user_id)
        self._f2k_require(PROJECT_MANAGER)
        self.assertFalse(self._job_lines(self.riva, self.c102), "precondition (cache warm)")
        self.c102.user_id = self.riva
        self.assertAlmostEqual(sum(self._job_lines(self.riva, self.c102).mapped("unit_amount")), 200.0, places=2)

    def test_pm_cannot_change_a_timesheet_line(self):
        # FS-0111 §3: «P» = reads in the perimeter
        self._f2k_require(PROJECT_MANAGER)
        line = self.timesheets.filtered(lambda line: line.project_id == self.c101)[:1]
        self.assertTrue(self._f2k_lines(self.riva, [("id", "=", line.id)]), "precondition: he reads it")
        with self.assertRaises(UserError):  # AccessError is a UserError
            line.with_user(self.riva).write({"unit_amount": 1.0})

    def test_pm_group_outside_the_cdg_chain(self):
        # DL-112: own privilege, implied by no CdG group and implying none
        self._f2k_require(PROJECT_MANAGER)
        group = self.env.ref(PROJECT_MANAGER)
        manager = self.env.ref("cmc_base.group_cmc_manager")
        self.assertNotEqual(group.privilege_id, manager.privilege_id)
        self.assertNotIn(group, manager.all_implied_ids)
        self.assertNotIn(self.env.ref(RESPONSIBLE), group.all_implied_ids)

    # ---- union Responsible + PM (DL-114) -----------------------------------------------------------

    def test_responsible_and_pm_union(self):
        # DL-114: Riva PM of C-101 and manager of MAG sees both, nothing else
        self._f2k_require(PROJECT_MANAGER, MANAGER_FIELD)
        self.riva.group_ids = [Command.link(self.env.ref(RESPONSIBLE).id)]
        self.mag.cmc_manager_id = self.riva
        lines = self._f2k_lines(self.riva, [("id", "in", (self.timesheets | self.oct_lines).ids)])
        self.assertEqual(lines.mapped("project_id"), self.c101)
        self.assertEqual(lines.filtered(lambda line: not line.project_id).mapped("account_id"), self.mag)
        with self.assertRaisesRegex(UserError, JOB_MSG % "C-102"):
            self.timesheets.filtered(lambda line: line.project_id == self.c102)[:1].with_user(self.riva).read(["unit_amount"])
