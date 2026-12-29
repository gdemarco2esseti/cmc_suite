"""Lot E6: the monthly available hours of an employee (FS-0107 §5.4, AC-09; contract §2).

``hr.employee._cmc_available_hours(month)`` → {employee id: hours}: ``cmc_monthly_hours`` when > 0, else the work hours of the
employee's working calendar in the month minus the public holidays (leaves without resource) — personal time off is NOT
deducted, because hr_timesheet logs it as hours on the Internal project and it would be counted twice. Employees without
calendar and without override are left out (no check). Read per calendar, not per employee (v19 source:
``resource.calendar._work_intervals_batch(start, end)[False]`` subtracts only the global leaves).
"""

from datetime import datetime

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from .e6_common import OCT, E6Mixin


@tagged("post_install", "-at_install")
class TestE6AvailableHours(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Avail")

    def test_ac09_available_hours_from_the_working_calendar(self):
        """FS-0107 §5.4 / AC-09: 21 working days of 8 h in October 2026 (holiday on 02/10) → 168 h."""
        rossi = self._employee("M. Rossi")
        self.assertEqual(rossi._cmc_available_hours(OCT), {rossi.id: 168.0})

    def test_ac09_personal_time_off_is_not_deducted(self):
        """Contract §2: a day of time off of M. Rossi (05/10) leaves 168 h: the time off is logged as timesheet hours."""
        rossi = self._employee("M. Rossi")
        self.env["resource.calendar.leaves"].create({
            "name": "Ferie Rossi", "calendar_id": self.calendar.id, "resource_id": rossi.resource_id.id,
            "date_from": datetime(2026, 10, 5, 0, 0, 0), "date_to": datetime(2026, 10, 5, 23, 59, 59),
        })
        self.assertEqual(rossi._cmc_available_hours(OCT), {rossi.id: 168.0})

    def test_ac09_override_of_the_employee(self):
        """FS-0107 §5.4: «Ore disponibili mensili» typed on the employee (160) wins over the calendar."""
        rossi = self._employee("M. Rossi")
        rossi.cmc_monthly_hours = 160.0
        self.assertEqual(rossi._cmc_available_hours(OCT), {rossi.id: 160.0})

    def test_employee_without_calendar_is_not_checked(self):
        """Contract §2: a fully flexible employee (no calendar, no override) has no available hours: left out."""
        free = self._employee("F. Libero", calendar=False)
        rossi = self._employee("M. Rossi")
        self.assertEqual((free | rossi)._cmc_available_hours(OCT), {rossi.id: 168.0})

    def test_each_employee_reads_his_own_calendar(self):
        """Two calendars: the part-time one (Monday-Friday 8-12, no holiday: 22 days x 4 h = 88 h) and the fixture's."""
        part_time = self.env["resource.calendar"].create({
            "name": "E6 part time", "tz": "UTC", "company_id": self.company.id,
            "attendance_ids": [
                (0, 0, {"name": "m%s" % day, "dayofweek": str(day), "hour_from": 8.0, "hour_to": 12.0, "day_period": "morning"})
                for day in range(5)
            ],
        })
        rossi = self._employee("M. Rossi")
        verdi = self._employee("P. Verdi", calendar=part_time)
        self.assertEqual((rossi | verdi)._cmc_available_hours(OCT), {rossi.id: 168.0, verdi.id: 88.0})

    def test_available_hours_queries_independent_of_the_number_of_employees(self):
        """AD NFR: 3 or 30 employees on the same calendar cost the same queries (one calendar read, not one per employee)."""
        few = self.env["hr.employee"].browse([self._employee("Pochi %s" % i).id for i in range(3)])
        many = self.env["hr.employee"].browse([self._employee("Tanti %s" % i).id for i in range(30)])
        small = self._count_queries(lambda: few._cmc_available_hours(OCT))
        large = self._count_queries(lambda: many._cmc_available_hours(OCT))
        self.assertLessEqual(large, small + 2, "per-employee queries (%s -> %s)" % (small, large))

    # ---- rights (FS-0107 §5.4 «compilata da sistema / Controller / HR») ---------------------------------------------

    def test_hr_officer_without_cdg_cannot_write_monthly_hours(self):
        """Like ``cmc_center_id`` (W1): the field feeds a CdG check, ``groups="cmc_base.group_cmc_user"``; an HR Officer
        without CdG gets an AccessError and the value stays."""
        officer = new_test_user(
            self.env, login="e6_avail_hr", groups="base.group_user,hr.group_hr_user",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        rossi = self._employee("M. Rossi")
        with self.assertRaises(AccessError):
            rossi.with_user(officer).write({"cmc_monthly_hours": 100.0})
        self.assertEqual(rossi.cmc_monthly_hours, 0.0)

    def test_hr_officer_with_cdg_writes_monthly_hours(self):
        hr_cdg = new_test_user(
            self.env, login="e6_avail_hr_cdg", groups="base.group_user,hr.group_hr_user,cmc_base.group_cmc_user",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        rossi = self._employee("M. Rossi")
        rossi.with_user(hr_cdg).write({"cmc_monthly_hours": 150.0})
        self.assertEqual(rossi.cmc_monthly_hours, 150.0)
