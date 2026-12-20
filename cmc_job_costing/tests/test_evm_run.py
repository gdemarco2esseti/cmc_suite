"""WP-15 / PRJ-04 + PRJ-03 - EVM status run: EV from task progress, AC from the job cost sheet, PV from the
baseline; indices and EAC variants; S-curve and planned vs actual per month with control limits.

CONTRACT: see ``evm_common`` (``cmc.evm.run``, ``cmc.evm.task.line``, ``cmc.evm.curve``).
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .evm_common import APR, FEB, FEB_END, JAN, JUN, MAR, MAR_END, MAY, EvmCase

APR_END = date(2026, 4, 30)


@tagged("post_install", "-at_install")
class TestEvmRun(EvmCase):
    def test_prj04_indices_at_status_date(self):
        # PRJ-04 (PCM Ch10): BAC 32200, PV 20563.48, EV 16800, AC 17000 at March 31
        # C6 / M64 (changed on purpose): PV by days (was 20650 evenly) -> SV, SPI and the composite EAC move
        _jan, _feb, mar = self._history(self._baseline(risks=False))
        self.assertEqual(mar.state, "done")
        self.assertRecordValues(mar, [{
            "bac": 32200.0, "pv": 20563.48, "ev": 16800.0, "ac": 17000.0, "cv": -200.0, "sv": -3763.48,
            "eac": 32583.33, "etc": 15583.33, "vac": -383.33, "eac_atypical": 32400.0, "eac_composite": 36074.26,
        }])
        self.assertAlmostEqual(mar.cpi, 16800 / 17000, places=3)
        self.assertAlmostEqual(mar.spi, 16800 / 20563.48, places=3)
        self.assertAlmostEqual(mar.tcpi, 15400 / 15200, places=3)

    def test_prj04_indices_of_an_earlier_status(self):
        # PRJ-04: the February report on its own figures (AC = job-to-date of the February job run)
        baseline = self._baseline(risks=False)
        feb = self._evm(baseline, self.job_feb, FEB_END, {self.t1: 100.0, self.t2: 20.0, self.t3: 0.0})
        self.assertRecordValues(feb, [{
            # C6 / M64 (changed on purpose): PV by days 12517.41 (was 12950)
            "pv": 12517.41, "ev": 9870.0, "ac": 11000.0, "cv": -1130.0, "sv": -2647.41,
            "eac": 35886.52, "eac_atypical": 33330.0, "eac_composite": 42561.79,
        }])
        self.assertAlmostEqual(feb.tcpi, 22330 / 21200, places=3)

    def test_prj04_task_lines_ev_from_progress(self):
        # PRJ-04: EV = task BAC x % complete, PV of the task to the status date
        _jan, _feb, mar = self._history(self._baseline(risks=False))
        self.assertRecordValues(mar.task_line_ids.sorted(lambda line: line.task_id.id), [
            {"task_id": self.t1.id, "bac": 5250.0, "percent_complete": 100.0, "pv": 5250.0, "ev": 5250.0, "sv": 0.0},
            # C6 / M64 (changed on purpose): Build PV by days Feb 7267.41 + Mar 8046.07
            {"task_id": self.t2.id, "bac": 23100.0, "percent_complete": 50.0, "pv": 15313.48, "ev": 11550.0, "sv": -3763.48},
            {"task_id": self.t3.id, "bac": 3850.0, "percent_complete": 0.0, "pv": 0.0, "ev": 0.0, "sv": 0.0},
        ])

    def test_prj04_progress_is_snapshotted(self):
        # PRJ-04: a computed status report keeps the progress it measured
        _jan, _feb, mar = self._history(self._baseline(risks=False))
        self._progress({self.t2: 90.0})
        self.assertAlmostEqual(mar.ev, 16800.0, places=2)
        self.assertEqual(mar.task_line_ids.filtered(lambda line: line.task_id == self.t2).percent_complete, 50.0)

    def test_prj04_s_curve_cumulative_pv_ev_ac(self):
        # PRJ-04: one row per baseline month; EV/AC of past months from the earlier status reports
        # FX-012: after the status month EV/AC cumulative are EMPTY (NULL), never 0 - the S-curve must not drop
        _jan, _feb, mar = self._history(self._baseline(risks=False))
        curve = mar.curve_ids.sorted("date")
        self.assertRecordValues(curve[:3], [
            # C6 / M64 (changed on purpose): cumulative PV by days
            {"date": JAN, "pv_cumulative": 2758.47, "ev_cumulative": 2625.0, "ac_cumulative": 3000.0, "is_forecast": False},
            {"date": FEB, "pv_cumulative": 12517.41, "ev_cumulative": 9870.0, "ac_cumulative": 11000.0, "is_forecast": False},
            {"date": MAR, "pv_cumulative": 20563.48, "ev_cumulative": 16800.0, "ac_cumulative": 17000.0, "is_forecast": False},
        ])
        self.assertRecordValues(curve[3:], [
            {"date": APR, "pv_cumulative": 30243.44, "is_forecast": True},
            {"date": MAY, "pv_cumulative": 32200.0, "is_forecast": True},
            {"date": JUN, "pv_cumulative": 32200.0, "is_forecast": True},
        ])
        # the ORM reads a NULL Monetary as 0.0: only the stored value tells "empty" from "zero"
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT date, ev_cumulative IS NULL, ac_cumulative IS NULL FROM cmc_evm_curve WHERE run_id = %s AND is_forecast ORDER BY date",
            [mar.id],
        )
        self.assertEqual(self.env.cr.fetchall(), [(APR, True, True), (MAY, True, True), (JUN, True, True)])

    def test_prj03_planned_vs_actual_per_month_and_control_limits(self):
        # PRJ-03: monthly PV / EV / AC and cost variance; |cv| above the 800 limit is out of control
        _jan, _feb, mar = self._history(self._baseline(risks=False))
        self.assertRecordValues(mar.curve_ids.sorted("date")[:4], [
            # C6 / M64 (changed on purpose): monthly PV by days
            {"date": JAN, "pv": 2758.47, "ev": 2625.0, "ac": 3000.0, "cv": -375.0, "out_of_control": False},
            {"date": FEB, "pv": 9758.94, "ev": 7245.0, "ac": 8000.0, "cv": -755.0, "out_of_control": False},
            {"date": MAR, "pv": 8046.07, "ev": 6930.0, "ac": 6000.0, "cv": 930.0, "out_of_control": True},
            {"date": APR, "pv": 9679.96, "ev": 0.0, "ac": 0.0, "cv": 0.0, "out_of_control": False},
        ])
        self.assertRecordValues(mar, [{"out_of_control_count": 1, "rule_of_seven": False}])

    def test_prj03_no_control_limit_flags_nothing(self):
        # PRJ-03: limit 0 = no control chart band
        baseline = self._baseline(risks=False)
        mar = self._evm(baseline, self.job_mar, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0}, control_limit=0.0)
        self.assertFalse(any(mar.curve_ids.mapped("out_of_control")))
        self.assertEqual(mar.out_of_control_count, 0)

    def test_prj04_first_report_without_history(self):
        # PRJ-04: without earlier reports the past months carry 0 and the status month holds this run
        mar = self._evm(self._baseline(risks=False), self.job_mar, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        self.assertRecordValues(mar.curve_ids.sorted("date")[:3], [
            {"date": JAN, "ev_cumulative": 0.0, "ac_cumulative": 0.0},
            {"date": FEB, "ev_cumulative": 0.0, "ac_cumulative": 0.0},
            {"date": MAR, "ev_cumulative": 16800.0, "ac_cumulative": 17000.0},
        ])

    def test_prj04_reports_of_another_baseline_are_ignored(self):
        # PRJ-04: the S-curve history belongs to the baseline measured, a re-baseline starts its own
        old = self._baseline(risks=False)
        self._evm(old, self.job_feb, FEB_END, {self.t1: 100.0, self.t2: 20.0, self.t3: 0.0})
        new = self._baseline(risks=False)
        mar = self._evm(new, self.job_mar, MAR_END, {self.t1: 100.0, self.t2: 50.0})
        feb_row = mar.curve_ids.filtered(lambda r: r.date == FEB)
        self.assertRecordValues(feb_row, [{"ev_cumulative": 0.0, "ac_cumulative": 0.0}])

    def test_prj04_draft_baseline_refused(self):
        # PRJ-04: EVM measures against an approved reference only
        run = self._evm(self._baseline(approve=False, risks=False), self.job_mar, MAR_END, {self.t1: 100.0}, compute=False)
        with self.assertRaises(UserError):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_prj04_job_run_must_match_the_status_date(self):
        # PRJ-04: AC is the job-to-date cost AT the status date
        run = self._evm(self._baseline(risks=False), self.job_feb, MAR_END, {self.t1: 100.0}, compute=False)
        with self.assertRaises(UserError):
            run.action_compute()

    def test_prj04_job_run_must_be_computed_and_hold_the_project(self):
        # PRJ-04: no computed sheet of the project = no actual cost
        baseline = self._baseline(risks=False)
        draft_job = self.job_mar.copy({"name": "WP15 draft job"})
        run = self._evm(baseline, draft_job, MAR_END, {self.t1: 100.0}, compute=False)
        with self.assertRaises(UserError):
            run.action_compute()
        other_job = self._run(project_ids=[Command.set(self.j1.ids)])  # March job run of another job only
        run = self._evm(baseline, other_job, MAR_END, compute=False)
        with self.assertRaises(UserError):
            run.action_compute()

    def test_prj04_baseline_of_another_project_refused(self):
        # PRJ-04: the baseline measured is the plan of the run's project
        baseline = self._baseline(risks=False)
        with self.assertRaises(ValidationError):
            self._evm(baseline, self.job_mar, MAR_END, compute=False, project_id=self.prj_q.id)

    def test_prj04_baseline_type_required(self):
        # PRJ-04: a budget version is not a project baseline
        budget = self.env["cmc.plan.version"].create(
            {"name": "WP15 budget", "company_id": self.company_a.id, "date_from": JAN, "date_to": JUN}
        )
        with self.assertRaises(ValidationError):
            self._evm(budget, self.job_mar, MAR_END, compute=False)

    def test_prj04_progress_between_zero_and_hundred(self):
        # PRJ-04: % complete is a percent
        for value in (-1.0, 101.0):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.t1.sudo().cmc_progress = value

    def test_prj04_sources_locked_while_report_computed(self):
        # AD-002: neither the job run (AC) nor the baseline (PV/BAC) can be reopened under a computed report
        baseline = self._baseline(risks=False)
        run = self._evm(baseline, self.job_mar, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        with self.assertRaises(UserError):
            self.job_mar.action_reset_to_draft()
        with self.assertRaises(UserError):
            baseline.action_reset_to_draft()
        run.action_reset_to_draft()
        self.assertFalse(run.task_line_ids)
        self.assertFalse(run.curve_ids)
        self.assertEqual(run.ev, 0.0)
        self.job_mar.action_reset_to_draft()
        self.assertEqual(self.job_mar.state, "draft")

    def test_prj04_inputs_locked_when_computed(self):
        # AD-001: a computed status report keeps its inputs
        run = self._evm(self._baseline(risks=False), self.job_mar, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        with self.assertRaises(UserError):
            run.control_limit = 100.0

    # ---- RN-003: the history follows the baseline lineage --------------------------------------------------

    def test_rn003_history_spans_the_rebaseline(self):
        # RN-003: after an April re-baseline the S-curve keeps the Jan-Mar figures measured on its parent;
        # AC is a project fact, so the April 30 report on B' reads AC 17000 at March and April cv = -800
        baseline = self._baseline(risks=False)
        self._history(baseline)
        cr = self.env["cmc.evm.change.request"].create({
            "name": "CR-04 scope growth", "baseline_id": baseline.id, "task_id": self.t2.id,
            "date": date(2026, 4, 10), "cost_impact": 3150.0,
        })
        cr.action_approve()
        rebaseline = cr.new_baseline_id
        rebaseline.action_approve()
        self.assertAlmostEqual(rebaseline.bac, 35350.0, places=2)
        env_a = self._env_a()
        job_apr = env_a["cmc.job.cost.run"].create({
            "name": "WP15 job Apr", "company_id": self.company_a.id, "date_from": APR, "date_to": APR_END,
            "project_ids": [Command.set(self.prj.ids)], "overhead_rate": 0.0, "overhead_base": "hours",
        })
        job_apr.action_compute()
        apr = self._evm(rebaseline, job_apr, APR_END, {self.t1: 100.0, self.t2: 60.0, self.t3: 0.0})
        self.assertRecordValues(apr, [{"bac": 35350.0, "ev": 21000.0, "ac": 22000.0, "out_of_control_count": 1, "rule_of_seven": False}])
        self.assertRecordValues(apr.curve_ids.sorted("date")[:4], [
            {"date": JAN, "ev_cumulative": 2625.0, "ac_cumulative": 3000.0, "ev": 2625.0, "ac": 3000.0, "cv": -375.0, "out_of_control": False},
            {"date": FEB, "ev_cumulative": 9870.0, "ac_cumulative": 11000.0, "ev": 7245.0, "ac": 8000.0, "cv": -755.0, "out_of_control": False},
            {"date": MAR, "ev_cumulative": 16800.0, "ac_cumulative": 17000.0, "ev": 6930.0, "ac": 6000.0, "cv": 930.0, "out_of_control": True},
            {"date": APR, "ev_cumulative": 21000.0, "ac_cumulative": 22000.0, "ev": 4200.0, "ac": 5000.0, "cv": -800.0,
             "out_of_control": False},
        ])
