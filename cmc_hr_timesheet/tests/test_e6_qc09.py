"""Lot E6: QC-09 «Anomalie delle ore» complete (FS-0110 §5.2 QC-09; FS-0107 §2 «controlli», §7.2; contract §5).

QC-09 (warning, not locked, sequence 90) reads the timesheets of the month with aggregates only, per category:
1. hours of employees without a cost centre (projects not ``excluded``);
2. hours at zero cost (employee method only: with the centre rate the hourly cost is not read);
3. hours over the available ones (per employee, beyond the company tolerance; the excess is counted, «+12»);
4. hours of closed months logged after their close whose ``cmc_after_close_month`` is the period (test_e6_late_hours).
amount = sum of the hours of the categories; count = distinct employees; failed when amount > 0. Message exact:
"Timesheet anomalies of October 2026: 16 hours of employees without a cost center; 24 hours at zero cost; 12 hours over the
available ones" (only the non-empty parts, in this order, "; "-joined). The domain opens the timesheet lines concerned.
"""

from odoo.tests.common import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .e6_common import E6Mixin


@tagged("post_install", "-at_install")
class TestE6Qc09(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Qc09")
        cls.anna = cls._employee("A. Bianchi")
        cls._log(cls.anna, cls.c101, 100.0)

    def _anomalies(self):
        """The FS-0107 §7.2 cases: G. Sala without centre (16 h), L. Ferri without cost (24 h), M. Rossi over (180 of 168)."""
        sala = self._employee("G. Sala", center=False)
        ferri = self._employee("L. Ferri", cost=0.0)
        rossi = self._employee("M. Rossi")
        lines = self._log(sala, self.c102, 16.0) | self._log(ferri, self.c101, 24.0)
        lines |= self._log(rossi, self.c101, 150.0) | self._log(rossi, self.internal, 30.0)
        return sala, ferri, rossi, lines

    def test_qc09_definition(self):
        """FS-0110 §5.2: QC-09 «Anomalie delle ore», warning, the Controller may change it (not locked)."""
        definition = self.env["cmc.quality.check"]._cmc_qc_definitions()["QC-09"]
        self.assertEqual(definition["name"], "Timesheet hours anomalies")
        self.assertEqual((definition["severity"], definition["locked"]), ("warning", False))

    def test_qc09_passes_without_anomalies(self):
        """FS-0110 QC-09: A. Bianchi only (centre, cost, 100 of 168 h): passed, 0 hours."""
        self.assertRecordValues(self._qc09(), [{"state": "passed", "amount": 0.0}])

    def test_qc09_three_categories_exact_message(self):
        """FS-0110 QC-09 / FS-0107 §7.2: 16 h without centre + 24 h at zero cost + 12 h over the available → warning, 52 h,
        3 employees, the exact message."""
        self._anomalies()
        result = self._qc09()
        self.assertRecordValues(result, [{"state": "warning", "amount": 52.0, "count": 3}])
        self.assertEqual(
            result.message,
            "Timesheet anomalies of October 2026: 16 hours of employees without a cost center; 24 hours at zero cost; "
            "12 hours over the available ones",
        )

    def test_qc09_opens_the_lines_concerned(self):
        """FS-0110 §5.2 «esiti … si aprono»: the result opens the timesheets of G. Sala, L. Ferri and M. Rossi, not A. Bianchi's."""
        _sala, _ferri, _rossi, lines = self._anomalies()
        result = self._qc09()
        # the stored domain is the one the result's button opens (DL-105, ``domain_literal``)
        found = self.env[result.res_model].sudo().search(safe_eval(result.domain))
        self.assertEqual(found, lines)

    def test_qc09_zero_cost_only_in_employee_method(self):
        """FS-0107 §7.2 «Dipendente senza costo orario (metodo dipendente)»: with the centre rate the 24 h of L. Ferri are valued
        by the rate: QC-09 counts 16 + 12 = 28 h and does not mention the zero cost."""
        self.company.cmc_labour_rate_mode = "center"
        self._anomalies()
        result = self._qc09()
        self.assertAlmostEqual(result.amount, 28.0, 2)
        self.assertNotIn("zero cost", result.message)

    def test_qc09_excluded_projects_are_not_read(self):
        """FS-0107 §5.3 «Escluso: ignorate»: 40 h of G. Sala (no centre) on an excluded project: no anomaly."""
        excluded = self.env["project.project"].create({
            "name": "Escluso", "account_id": self.acc_c102.id, "company_id": self.company.id, "cmc_timesheet_usage": "excluded",
        })
        self._log(self._employee("G. Sala", center=False), excluded, 40.0)
        self.assertEqual(self._qc09().state, "passed")

    def test_qc09_internal_hours_without_centre_count(self):
        """FS-0107 AC-06: internal hours become measures of the employee's centre; without centre they have nowhere to go."""
        self._log(self._employee("G. Sala", center=False), self.internal, 10.0)
        result = self._qc09()
        self.assertAlmostEqual(result.amount, 10.0, 2)
        self.assertIn("10 hours of employees without a cost center", result.message)

    def test_qc09_tolerance_of_the_company(self):
        """FS-0107 §6 tolerance 10 %: M. Rossi's 180 h stay within 184,8: only 16 + 24 = 40 h."""
        self.company.cmc_hours_tolerance = 10.0
        self._anomalies()
        self.assertAlmostEqual(self._qc09().amount, 40.0, 2)

    def test_qc09_run_by_the_analyst_sees_every_employee(self):
        """FS-0107 §3 «Analista CdG lavora le anomalie»: the Analyst (no timesheet rights) runs the checks of the period and
        the figure does not depend on the timesheets he can see: still 52 h."""
        self._anomalies()
        self.assertFalse(self.analyst.has_group("hr_timesheet.group_hr_timesheet_user"))
        self.assertAlmostEqual(self._qc09(user=self.analyst).amount, 52.0, 2)

    def test_qc09_queries_independent_of_the_number_of_employees(self):
        """AD NFR «computed from aggregates»: 30 more employees with anomalies (10 per category) cost no query each."""
        self._anomalies()
        Check = self.env["cmc.quality.check"]
        period = self._period()
        Check._cmc_qc_09(period)
        small = self._count_queries(lambda: Check._cmc_qc_09(period))
        for index in range(10):
            self._log(self._employee("Senza centro %s" % index, center=False), self.c101, 8.0)
            self._log(self._employee("Senza costo %s" % index, cost=0.0), self.c101, 8.0)
            self._log(self._employee("Oltre %s" % index), self.c101, 200.0, chunk=40.0)
        large = self._count_queries(lambda: Check._cmc_qc_09(period))
        self.assertLessEqual(large, small + 3, "per-employee queries in QC-09 (%s -> %s)" % (small, large))
