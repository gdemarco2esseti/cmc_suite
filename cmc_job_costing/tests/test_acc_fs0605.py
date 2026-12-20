"""FS-0605 / FS-0606 acceptance (E12, Fase 1 «numeri giusti»): the contingency reserve is inside BAC and PV.

Source: docs/specifiche-2026-12/06_commesse_evm_process_joint.md, §C.1 «Caso guida» (C-27-014), FS-0605 §1
(«Stime + Riserva di contingenza (Σ EMV dei rischi identificati, assegnata ai work package) = LINEA BASE DEI COSTI
= BAC; + Riserva di gestione fuori baseline»), FS-0605 §8 tables «Baseline rev. 0» and «Distribuzione nel tempo»,
AC-02 / AC-03, FS-0606 (status at the end of April: PV 145.000, EV 120.000, AC 136.000); gap_06.

CONTRACT (binding for the developer; amends evm_common "bac = sum of baseline_line_ids.planned_value (... of the
work packages)", "cost_baseline = bac + contingency")
- The EMV of a risk with a work package (``task_id``) is part of that task's budget: the baseline lines of the
  task carry estimate + contingency, phased over the task's months in proportion to the estimate (FS-0605 §8: WP4
  83.000 + 4.500 -> 12.000 / 29.000 / 35.000 / 11.500). So ``bac`` (= sum of the baseline lines) = estimates +
  contingency = ``cost_baseline``; the EVM run BAC, PV, task BAC and EV read it.
- ``management_reserve`` = cost baseline x percent, OUTSIDE bac and PV; ``project_budget`` = bac + management
  reserve.

Oracle C-27-014 (dates moved to 2026, the baseline span of the fixture): estimates by WP and month (one line per
month, material only, so no rate card is involved), sum 194.500; risks R1 30 % x 15.000 on WP4 = 4.500, R2 20 % x
10.000 on WP2 = 2.000, O1 25 % x -4.000 on WP3 = -1.000 -> 5.500; BAC 200.000; management reserve 5 % = 10.000;
budget 210.000. PV cumulative Jan..Jun 20.000 / 55.000 / 100.000 / 145.000 / 180.000 / 200.000.
Status 30/04: progress WP1 100, WP2 80, WP3 100, WP4 32,8, WP5 0 -> EV 23.000 + 50.800 + 17.500 + 28.700 = 120.000;
AC job-to-date 22.000 (fixture) + 114.000 = 136.000. CV -16.000, SV -25.000, CPI 0,8824, SPI 0,8276,
EAC 226.666,67, EAC atypical 216.000, EAC cost-schedule (composite) 245.555,56, TCPI 80.000 / 64.000 = 1,250.
Today (measured 17/12): BAC 194.500 (contingency only in cost_baseline), PV 141.891,43, EV 117.924, CPI 0,8671.
"""

from datetime import date

from odoo import Command
from odoo.tests.common import tagged

from .evm_common import APR, FEB, JAN, JUN, MAR, MAY, EvmCase

APR_END = date(2026, 4, 30)
MONTH_ENDS = {JAN: date(2026, 1, 31), FEB: date(2026, 2, 28), MAR: date(2026, 3, 31), APR: APR_END,
              MAY: date(2026, 5, 31), JUN: date(2026, 6, 30)}
# WP estimates by month (FS-0605 §8: budget WP phasing x estimate / budget WP, re-summing to the estimate)
ESTIMATES = {
    "WP1": {JAN: 15000.0, FEB: 8000.0},
    "WP2": {JAN: 4842.52, FEB: 24212.60, MAR: 24212.60, APR: 8232.28},
    "WP3": {FEB: 2114.29, MAR: 8457.14, APR: 7928.57},
    "WP4": {MAR: 11382.86, APR: 27508.57, MAY: 33200.00, JUN: 10908.57},
    "WP5": {JUN: 8500.0},
}
RISKS = (("R1 rework", "WP4", 30.0, 15000.0), ("R2 steel price", "WP2", 20.0, 10000.0), ("O1 cheaper subcontractor", "WP3", 25.0, -4000.0))
WP_BUDGET = {"WP1": 23000.0, "WP2": 63500.0, "WP3": 17500.0, "WP4": 87500.0, "WP5": 8500.0}


@tagged("post_install", "-at_install")
class TestAccFs0605Contingency(EvmCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        su = cls.su
        cls.wps = {code: su["project.task"].create({"name": code, "project_id": cls.prj.id}) for code in ESTIMATES}
        # AC: the fixture books 22.000 on the job up to April; one more direct cost brings it to 136.000
        cls._direct(su, cls.aa_p, cls.obj_p, 114000.0, cls.mp, day=date(2026, 4, 20))

    def _c27014(self):
        estimates = [
            {"name": "%s %s" % (code, month.month), "task_id": self.wps[code].id, "hours_optimistic": 0, "hours_most_likely": 0,
             "hours_pessimistic": 0, "material_cost": amount, "date_start": month, "date_end": MONTH_ENDS[month]}
            for code, months in ESTIMATES.items() for month, amount in months.items()
        ]
        version = self._baseline(approve=False, risks=False, rate_card=(), estimates=estimates, management_reserve_percent=5.0)
        self.env["cmc.evm.risk"].create([
            {"version_id": version.id, "name": name, "task_id": self.wps[code].id, "probability": probability, "impact": impact}
            for name, code, probability, impact in RISKS
        ])
        version.action_approve()
        return version

    def _status_april(self, version):
        env_a = self._env_a()
        job_apr = env_a["cmc.job.cost.run"].create({
            "name": "C-27-014 job Apr", "company_id": self.company_a.id, "date_from": APR, "date_to": APR_END,
            "project_ids": [Command.set(self.prj.ids)], "overhead_rate": 0.0, "overhead_base": "hours",
        })
        job_apr.action_compute()
        progress = {self.wps["WP1"]: 100.0, self.wps["WP2"]: 80.0, self.wps["WP3"]: 100.0, self.wps["WP4"]: 32.8, self.wps["WP5"]: 0.0}
        return self._evm(version, job_apr, APR_END, progress, control_limit=0.0)

    def test_fs0605_precondition_estimates_and_contingency(self):
        # FS-0605 AC-02 (green today): EMV 4.500 / 2.000 / -1.000, contingency 5.500 on estimates of 194.500
        version = self._c27014()
        self.assertAlmostEqual(version.estimate_expected, 194500.0, places=2)
        self.assertAlmostEqual(version.contingency_reserve, 5500.0, places=2)

    def test_fs0605_ac03_bac_includes_the_contingency(self):
        # FS-0605 AC-03: BAC = estimates 194.500 + contingency 5.500 = 200.000 = cost baseline; management reserve
        # 10.000 outside; job budget 210.000 (today BAC 194.500)
        version = self._c27014()
        self.assertRecordValues(version, [{
            "bac": 200000.0, "contingency_reserve": 5500.0, "cost_baseline": 200000.0,
            "management_reserve": 10000.0, "project_budget": 210000.0,
        }])

    def test_fs0605_contingency_assigned_to_its_work_package(self):
        # FS-0605 §8 «Baseline rev. 0»: budget WP = estimate + its contingency (WP2 63.500, WP3 17.500, WP4 87.500)
        version = self._c27014()
        for code, budget in WP_BUDGET.items():
            with self.subTest(wp=code):
                rows = version.baseline_line_ids.filtered(lambda row, code=code: row.task_id == self.wps[code])
                self.assertAlmostEqual(sum(rows.mapped("planned_value")), budget, delta=0.01)

    def test_fs0605_ac03_cumulative_pv(self):
        # FS-0605 AC-03: PV cumulative Jan..Jun 20.000 / 55.000 / 100.000 / 145.000 / 180.000 / 200.000
        version = self._c27014()
        cumulative = 0.0
        for month, expected in zip((JAN, FEB, MAR, APR, MAY, JUN), (20000, 55000, 100000, 145000, 180000, 200000), strict=True):
            cumulative += sum(version.baseline_line_ids.filtered(lambda row, month=month: row.date == month).mapped("planned_value"))
            with self.subTest(month=month):
                self.assertAlmostEqual(cumulative, expected, delta=0.05)

    def test_fs0606_status_april_bac_pv_ev_ac(self):
        # FS-0606 / §C.1: at 30/04 BAC 200.000, PV 145.000, EV 120.000, AC 136.000; CV -16.000, SV -25.000
        run = self._status_april(self._c27014())
        self.assertAlmostEqual(run.ac, 136000.0, places=2, msg="precondition: AC from the job cost sheet")
        for field, expected in (("bac", 200000.0), ("pv", 145000.0), ("ev", 120000.0), ("cv", -16000.0), ("sv", -25000.0)):
            with self.subTest(field=field):
                self.assertAlmostEqual(run[field], expected, delta=0.05)

    def test_fs0606_status_april_indices_and_forecasts(self):
        # FS-0606: CPI 0,882, SPI 0,828, EAC 226.666,67, atypical 216.000, cost-schedule 245.555,56, TCPI 1,250
        run = self._status_april(self._c27014())
        self.assertAlmostEqual(run.cpi, 0.882, places=3)
        self.assertAlmostEqual(run.spi, 0.828, places=3)
        self.assertAlmostEqual(run.tcpi, 1.25, places=3)
        self.assertAlmostEqual(run.eac, 226666.67, delta=0.5)
        self.assertAlmostEqual(run.eac_atypical, 216000.0, delta=0.5)
        self.assertAlmostEqual(run.eac_composite, 245555.56, delta=0.5)

    def test_fs0606_task_bac_and_ev_carry_the_contingency(self):
        # FS-0606: EV of a WP = its budget (estimate + contingency) x % complete: WP4 87.500 x 32,8 % = 28.700
        run = self._status_april(self._c27014())
        line = run.task_line_ids.filtered(lambda row: row.task_id == self.wps["WP4"])
        self.assertAlmostEqual(line.bac, 87500.0, delta=0.01)
        self.assertAlmostEqual(line.ev, 28700.0, delta=0.01)
