"""Lot E6: hours logged in a closed month (ADR invariant contract «timesheet»: «Late hours in a closed month are not transferred,
QC-09 reports them»; AD-206 «operational sources never block operations»; FS-0107 §11 «Periodo chiuso → trasferimento non
rieseguibile»; contract §6).

A core timesheet (``project_id`` set, no suite run link) is no figure of the suite (AD-135: out of the cost base). So the
closed-month guard (DL-007) does not refuse it to the employee, and the line keeps its date — an employee's timesheet is never
moved. It gets ``cmc_after_close_month`` (Date, stored, readonly, set by the system when the line is created, or its
hours/date/project/employee change, while its month is closed): the first open month at that moment, where AD-206 would have
landed it — QC-09 of that month reports it, once. The transfer of the closed month cannot be re-run; the next month's transfer does not read
it.
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .e6_common import NOV, NOV_END, OCT, E6Mixin

OCT_20 = date(2026, 10, 20)
NOV_DAYS = [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)]


@tagged("post_install", "-at_install")
class TestE6LateHours(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Late")
        cls.worker = new_test_user(
            cls.env, login="e6_late_worker", name="M. Rossi", groups="base.group_user,hr_timesheet.group_hr_timesheet_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        cls.rossi = cls._employee("M. Rossi", user_id=cls.worker.id)
        cls.early = cls._log(cls.rossi, cls.c101, 100.0)

    def _october_closed(self):
        """October transferred (100 h x 32,00 = 3.200,00 on C-101) and closed by the Controller."""
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 3200.0, 2, msg="precondition")
        self._close(OCT)
        return run

    def test_employee_logs_hours_in_a_closed_month_without_error(self):
        """AD-206: the employee (timesheet user, no CdG group) logs 8 h on C-101 dated 20/10 after October was closed: no
        controlling error, the line keeps its date 20/10 and is marked as landed in November (the first open month)."""
        self._october_closed()
        line = self.env["account.analytic.line"].with_user(self.worker).create(
            {"name": "ore tardive", "project_id": self.c101.id, "unit_amount": 8.0, "date": OCT_20}
        )
        self.assertRecordValues(line.sudo(), [{"date": OCT_20, "employee_id": self.rossi.id, "cmc_after_close_month": NOV}])

    def test_employee_corrects_hours_of_a_closed_month_without_error(self):
        """AD-206: the employee corrects one of his October lines (10 → 6 h) after the close: no error, the line is marked."""
        self._october_closed()
        line = self.early[:1]
        line.with_user(self.worker).write({"unit_amount": 6.0})
        self.assertRecordValues(line.sudo(), [{"unit_amount": 6.0, "cmc_after_close_month": NOV}])

    def test_hours_of_an_open_month_are_not_marked(self):
        """Contract §6: lines of open months are never marked (nor are lines written before the close)."""
        self._october_closed()
        self.assertFalse(any(self.early.sudo().mapped("cmc_after_close_month")))
        line = self._log(self.rossi, self.c101, 8.0, days=NOV_DAYS, user=self.worker)
        self.assertFalse(line.sudo().cmc_after_close_month)

    def test_late_hours_are_never_transferred(self):
        """ADR «timesheet»: the 8 late hours of October stay out of every transfer: October's legs are unchanged and cannot be
        recomputed (FS-0107 §11 «Periodo chiuso → trasferimento non rieseguibile»), November transfers its own 16 h only."""
        october = self._october_closed()
        legs = october.posted_line_ids.sorted("id").read(["amount", "date", "account_id"])
        self.env["account.analytic.line"].with_user(self.worker).create(
            {"name": "ore tardive", "project_id": self.c101.id, "unit_amount": 8.0, "date": OCT_20}
        )
        self._log(self.rossi, self.c101, 16.0, chunk=8.0, days=NOV_DAYS)
        with self.assertRaises(UserError):
            october.with_user(self.analyst).action_reset_to_draft()
        self.assertEqual(october.posted_line_ids.sorted("id").read(["amount", "date", "account_id"]), legs, "October is frozen (I1)")
        november = self._run(date_from=NOV, date_to=NOV_END)
        self.assertAlmostEqual(self._mod(november, self.c101), 512.0, 2, msg="16 h x 32,00, the 8 late hours left out")

    def test_qc09_of_the_next_open_month_reports_the_late_hours(self):
        """ADR «timesheet» / FS-0110 QC-09: November's QC-09 reads "8 hours of October 2026 logged, changed or validated
        after its close, not transferred" (DL-218) among the anomalies, and opens the late line."""
        self._october_closed()
        late = self.env["account.analytic.line"].with_user(self.worker).create(
            {"name": "ore tardive", "project_id": self.c101.id, "unit_amount": 8.0, "date": OCT_20}
        )
        result = self._qc09(NOV)
        self.assertEqual(result.state, "warning")
        self.assertAlmostEqual(result.amount, 8.0, 2)
        # DL-218
        self.assertEqual(result.message, "Timesheet anomalies of November 2026: 8 hours of October 2026 logged, changed or validated "
                         "after its close, not transferred")
        self.assertIn(late.id, self.env[result.res_model].sudo().search(safe_eval(result.domain)).ids)

    def test_qc09_of_a_later_month_does_not_repeat_them(self):
        """Contract §5/§6: the late hours are reported in the month they landed in (November), once: with November closed too,
        December's QC-09 does not repeat them."""
        self._october_closed()
        self.env["account.analytic.line"].with_user(self.worker).create(
            {"name": "ore tardive", "project_id": self.c101.id, "unit_amount": 8.0, "date": OCT_20}
        )
        self.assertEqual(self._qc09(NOV).state, "warning", "precondition")
        self._close(NOV)
        self.assertEqual(self._qc09(date(2026, 12, 1)).state, "passed")
