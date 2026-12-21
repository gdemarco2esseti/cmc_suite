"""Lot D1, ronin round 15 - DL-121 / RN-040: the timesheet approver reads every timesheet line."""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import MANAGER_FIELD, RESPONSIBLE, F201kMixin


@tagged("post_install", "-at_install")
class TestF201kRonin15Timesheet(F201kMixin, TransactionCase):
    def test_rn040_responsible_and_approver_reads_a_center_outside_his_perimeter(self):
        # DL-121 accepts it: the core timesheet rules add up to the CdG perimeter (pins the known behaviour)
        self._f2k_setup("F2KT")
        self._f2k_require(MANAGER_FIELD)
        project = self.env["project.project"].create({"name": "VER job", "account_id": self.ver.id, "company_id": self.company.id})
        employee = self.env["hr.employee"].create({"name": "F2KT Operaio", "hourly_cost": 30.0, "company_id": self.company.id})
        line = self.env["account.analytic.line"].create({
            "name": "ore", "project_id": project.id, "employee_id": employee.id, "unit_amount": 8.0, "date": date(2026, 10, 5),
        })
        self.assertEqual(line.account_id, self.ver, "precondition: the timesheet is on a center outside Bianchi's perimeter")
        with self.assertRaises(AccessError):
            line.with_user(self.bianchi).read(["amount"])
        self.bianchi.group_ids = [Command.link(self.env.ref("hr_timesheet.group_hr_timesheet_approver").id)]
        self.assertTrue(self.env.ref(RESPONSIBLE) in self.bianchi.group_ids)
        self.assertEqual(line.with_user(self.bianchi).read(["unit_amount"])[0]["unit_amount"], 8.0)
