"""Lot E6: the anomalies of the labour transfer with the exact messages of FS-0107 §7.2 / §10 / §11 (AC-07, AC-08, AC-09, AC-10).

Contract: docs/plans/2026-12-21-lotto-E6-contract.md §3. English source, Italian in i18n/it.po as the spec words them; one line
of ``compute_warning`` per anomaly. Hours with ``formatLang`` digits 2 and no trailing zeros («24», «7.5»); month «October 2026».
The transfer is run by the Analyst (FS-0107 §3), the hours come from hr_timesheet (real producer).
"""

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .e6_common import OCT, E6Mixin


@tagged("post_install", "-at_install")
class TestE6TransferMessages(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Msg")
        # a regular employee of MON: 100 h on C-101 at 32,00 (the gross the relief stands on)
        cls.anna = cls._employee("A. Bianchi")
        cls._log(cls.anna, cls.c101, 100.0)

    # ---- AC-07 -------------------------------------------------------------------------------------------------------

    def test_ac07_employee_without_hourly_cost_exact_message(self):
        """FS-0107 AC-07: employee method, L. Ferri (MON) has no hourly cost and 24 h on C-101: the 24 h are not
        transferred and the anomalies read "The employee L. Ferri has no hourly cost: 24 hours on C-101 not valued"."""
        ferri = self._employee("L. Ferri", cost=0.0)
        self._log(ferri, self.c101, 24.0)
        run = self._run()
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(self._mod(run, self.c101), 3200.0, 2, msg="only A. Bianchi's 100 h x 32,00")
        self.assertIn("The employee L. Ferri has no hourly cost: 24 hours on C-101 not valued", self._warnings(run))

    def test_ac07_one_line_per_employee_and_job(self):
        """FS-0107 §11: "{n} ore su {commessa}" names one job: 10 h on C-101 and 6 h on C-102 of the same employee give two
        lines, one per job."""
        ferri = self._employee("L. Ferri", cost=0.0)
        self._log(ferri, self.c101, 10.0)
        self._log(ferri, self.c102, 6.0)
        warnings = self._warnings(self._run())
        self.assertIn("The employee L. Ferri has no hourly cost: 10 hours on C-101 not valued", warnings)
        self.assertIn("The employee L. Ferri has no hourly cost: 6 hours on C-102 not valued", warnings)

    def test_ac07_center_method_does_not_read_the_hourly_cost(self):
        """FS-0107 §7.2 «(metodo dipendente)»: with the centre rate (37,50) the hours of L. Ferri are valued by the rate: no
        anomaly about the hourly cost, C-101 receives (100 + 24) x 37,50 = 4.650,00."""
        self.company.cmc_labour_rate_mode = "center"
        rate = self.env["cmc.labour.rate"].create({
            "center_id": self.mon.id, "date": OCT, "company_id": self.company.id, "personnel_cost": 45000.0, "practical_hours": 1200.0,
        })
        rate.with_user(self.manager).action_approve()
        ferri = self._employee("L. Ferri", cost=0.0)
        self._log(ferri, self.c101, 24.0)
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 4650.0, 2)
        self.assertFalse([w for w in self._warnings(run) if "hourly cost" in w], "no hourly-cost anomaly in centre mode")

    # ---- AC-10 -------------------------------------------------------------------------------------------------------

    def test_ac10_employee_without_center_exact_message(self):
        """FS-0107 AC-10: G. Sala has no cost centre and 16 h on C-102: not transferred (C-102 receives nothing), the anomalies
        read "The employee G. Sala has no cost center: their hours cannot be taken off any center"."""
        sala = self._employee("G. Sala", center=False)
        self._log(sala, self.c102, 16.0)
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c102), 0.0, 2)
        self.assertAlmostEqual(self._relief(run), 3200.0, 2, msg="MON relieved of A. Bianchi's hours only")
        self.assertIn("The employee G. Sala has no cost center: their hours cannot be taken off any center", self._warnings(run))

    # ---- AC-08 -------------------------------------------------------------------------------------------------------

    def test_ac08_missing_approved_rate_exact_message(self):
        """FS-0107 AC-08 / §11: centre method, the October rate of MON only proposed: the Analyst's transfer is refused with
        "The approved labour rate of MON for October 2026 is missing" (centre code, month «MMMM y»)."""
        self.company.cmc_labour_rate_mode = "center"
        self.env["cmc.labour.rate"].create({
            "center_id": self.mon.id, "date": OCT, "company_id": self.company.id, "personnel_cost": 45000.0, "practical_hours": 1200.0,
        })
        run = self.env["cmc.labour.transfer"].with_user(self.analyst).create(
            {"name": "Manodopera ottobre", "company_id": self.company.id, "date_from": OCT, "date_to": OCT.replace(day=31)}
        )
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(caught.exception.args[0], "The approved labour rate of MON for October 2026 is missing")

    # ---- AC-09 -------------------------------------------------------------------------------------------------------

    def test_ac09_hours_over_available_warn_and_still_transfer(self):
        """FS-0107 AC-09: M. Rossi has 168 available hours in October (calendar of the fixture) and logs 180 (150 on C-101,
        30 internal): the anomalies read "M. Rossi: 180 hours logged in October 2026 against 168 available (+12)" and his 150
        job hours are transferred (C-101 = (100 + 150) x 32,00 = 8.000,00)."""
        rossi = self._employee("M. Rossi")
        self._log(rossi, self.c101, 150.0)
        self._log(rossi, self.internal, 30.0)
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 8000.0, 2)
        self.assertIn("M. Rossi: 180 hours logged in October 2026 against 168 available (+12)", self._warnings(run))

    def test_ac09_within_available_no_warning(self):
        """FS-0107 AC-09 (negative): A. Bianchi logs 100 h of 168: no «available» line."""
        self.assertFalse([w for w in self._warnings(self._run()) if "available" in w])

    def test_ac09_excluded_projects_do_not_count(self):
        """FS-0107 §5.3 «Escluso: non letto»: 160 h on C-101 + 20 h on an excluded project = 160 logged hours, under 168."""
        rossi = self._employee("M. Rossi")
        excluded = self.env["project.project"].create({
            "name": "Escluso", "account_id": self.acc_c102.id, "company_id": self.company.id, "cmc_timesheet_usage": "excluded",
        })
        self._log(rossi, self.c101, 160.0)
        self._log(rossi, excluded, 20.0)
        self.assertFalse([w for w in self._warnings(self._run()) if "M. Rossi" in w])

    def test_ac09_tolerance_of_the_company(self):
        """FS-0107 §6 «tolleranza delle ore oltre il disponibile (default 0%)»: at 10 % the limit is 184,8 h, 180 h warn no more."""
        self.assertEqual(self.company.cmc_hours_tolerance, 0.0, "default 0 %")
        self.company.cmc_hours_tolerance = 10.0
        rossi = self._employee("M. Rossi")
        self._log(rossi, self.c101, 180.0)
        self.assertFalse([w for w in self._warnings(self._run()) if "M. Rossi" in w])

    def test_ac09_monthly_hours_of_the_employee_override_the_calendar(self):
        """FS-0107 §5.4 «Ore disponibili mensili, default dal calendario»: set to 170 on M. Rossi, 180 h → "+10"."""
        rossi = self._employee("M. Rossi")
        rossi.cmc_monthly_hours = 170.0
        self._log(rossi, self.c101, 180.0)
        self.assertIn("M. Rossi: 180 hours logged in October 2026 against 170 available (+10)", self._warnings(self._run()))

    # ---- cost of access ----------------------------------------------------------------------------------------------

    def test_transfer_queries_independent_of_the_number_of_employees(self):
        """AD NFR «readers of timesheets: query count independent of lines»: the anomalies are read per employee; 30 more
        employees (10 without centre, 10 at zero cost, 10 over the available hours) must not cost a query each."""

        def run_once():
            return self._count_queries(lambda: self._run().with_user(self.analyst).action_reset_to_draft())

        run_once()  # warm the caches of the first run (sequences, ACL, the catalogue of natures)
        small = run_once()
        for index in range(10):
            self._log(self._employee("Senza centro %s" % index, center=False), self.c101, 8.0)
            self._log(self._employee("Senza costo %s" % index, cost=0.0), self.c101, 8.0)
            self._log(self._employee("Oltre %s" % index), self.c101, 200.0, chunk=40.0)
        large = run_once()
        self.assertLessEqual(large, small + 6, "30 more employees must not cost per-employee queries (%s -> %s)" % (small, large))
