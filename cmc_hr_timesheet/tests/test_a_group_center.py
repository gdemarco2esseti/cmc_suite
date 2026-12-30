"""DL-383: the group of the hours logged on a project is the center of the employee."""

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestGroupCenter(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plan = cls.env["account.analytic.plan"].create({"name": "DL-383 centers"})
        cls.buying, cls.other = cls.env["account.analytic.account"].create([
            {"name": name, "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.env.company.id} for name in ("Buying", "Other")])
        cls.project = cls.env["project.project"].create({"name": "DL-383", "allow_timesheets": True})
        cls.employee = cls.env["hr.employee"].create({"name": "DL-383 buyer", "cmc_center_id": cls.buying.id})

    def _line(self):
        return self.env["account.analytic.line"].create({
            "name": "Work", "project_id": self.project.id, "employee_id": self.employee.id, "unit_amount": 2})

    def test_project_hours_belong_to_the_center_of_the_employee(self):
        Line = self.env["account.analytic.line"]
        line = self._line()
        self.assertEqual(line._cmc_group_center()[line.id], self.buying)
        self.assertIn(line, Line.search(Line._cmc_group_center_domain(self.buying)))
        self.assertNotIn(line, Line.search(Line._cmc_group_center_domain(self.other)))

    def test_hours_of_an_excluded_project_belong_to_no_group(self):
        self.project.cmc_timesheet_usage = "excluded"
        line = self._line()
        self.assertFalse(line._cmc_group_center()[line.id])
