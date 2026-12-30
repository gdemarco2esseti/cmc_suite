"""Fix anomalie pre-corso, corsia C6 (cmc_job_costing): baseline rate card, EVM measures, change requests.

CONTRACT (DISPATCH_fix.md par. 1 K8 + par. 3 "C6"; ADR_fix.md AD-121, AD-127, F19, F20, M62-M67, M72, M73)
- F19 / AD-121 (K8): the rate card of a baseline is ``cmc.plan.version.rate_ids`` (cmc_base One2many on
  ``cmc.rate``). A Controlling User fills it on a DRAFT baseline from the form (page "Rate Card": ``rate_ids``
  list with ``holder_ref``, the field ``context`` gives ``default_driver_id`` = ``cmc_rate_driver_id``).
  ``cmc_job_costing`` adds a constraint on ``cmc.rate``: a rate whose origin is a BASELINE version must have a
  CMC cost center as holder (``account.analytic.account`` with ``cmc_center_type``) -> ValidationError
  otherwise (cost object, plain analytic account). Other version types are untouched.
- M63 / AD-121 "valid from": the rate of a month = the LATEST rate of the version with
  ``date <= month_start(month)`` for (center, ``cmc_rate_driver_id``, ``component = total``). An estimate line is
  priced month by month over its phase: hours phased by days (AD-127), each month at its valid rate;
  ``hourly_rate`` = the resulting average (hour cost / hours). No valid rate in some month of the phase ->
  UserError naming the center (still never a silent zero). One search for all the lines (AD-114).
- M64 / AD-127: the PV of an estimate line is phased over its months by DAYS of the phase falling in each month
  (``cmc_utils.prorate`` / ``spread``: the parts re-sum exactly to the rounded ``cost_expected``); with several
  rates in the phase the weight of a month is days x (hours x rate of the month + material), so a dearer month
  carries more PV.
- M65: the PV of the status month counts the days up to the status date:
  task PV = rows before the status month + round(row of the status month x days(1..status day) / days(month)).
- M62: EV reads the progress AT the status date: ``project.task.cmc_progress`` is tracked (``tracking=True``);
  the value at a date = new value of the latest ``mail.tracking.value`` of the field whose message is dated on
  or before the status date (end of day); no such tracking -> the current value (ADR fallback). Read
  set-based: the query count of Compute does not grow with the tracking history.
- M66: ``cmc.plan.version.evm_cost_basis`` Selection ``full`` (default) / ``direct``, an EVM input (locked when
  approved). ``direct`` -> AC = ``prime_cost`` of the job sheet; ``full`` -> AC = ``job_cost`` (unchanged).
- M67: ``cmc.evm.curve.series.value`` ``aggregator = "sum"`` with a ``help`` (one run per job under the
  "latest" filter: summing gives the portfolio curve).
- F20: ``cmc.evm.change.request.action_reject`` is a manager action: ``_cmc_check_manager()`` (AccessError for a
  Controlling User) and ``groups="cmc_base.group_cmc_manager"`` on the Reject button.
- M72: the re-baseline created by a CR is named ``"Rebaseline <n> (<CR name>)"``, n = position in the lineage
  (1 for the first re-baseline). Approving a re-baseline marks its approved ancestors superseded:
  ``cmc.plan.version.cmc_superseded`` Boolean (readonly, copy=False); the ``baseline_id`` domain of
  ``cmc.evm.run`` excludes superseded baselines.
- M73: ``cmc.evm.risk._compute_emv`` never raises (typing 150 shows a value); the constraint still refuses it.
- F03 (B1 mixin): a computed EVM report is deleted only after a reset.

Hand numbers on the ``evm_common`` fixture, PV by days (AD-127): T1 Jan 2758.47 / Feb 2491.53; T2 Feb 7267.41
/ Mar 8046.07 / Apr 7786.52; T3 Apr 1893.44 / May 1956.56.
"""

from datetime import date

from freezegun import freeze_time
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.tests.day_common import CompanyDayMixin

from .evm_common import APR, FEB, FEB_END, JAN, JAN_END, MAR, MAR_END, MAY, EvmCase

JUL = date(2026, 7, 1)
AUG = date(2026, 8, 1)
JUN_END = date(2026, 6, 30)
AUG_END = date(2026, 8, 31)
DEC_END = date(2026, 12, 31)
SERIES = "cmc.evm.curve.series"


@tagged("post_install", "-at_install")
class TestFixCourseC6Evm(CompanyDayMixin, EvmCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="c6_cmc_user", groups="base.group_user,project.group_project_user,cmc_base.group_cmc_user",
            company_id=cls.company_a.id, company_ids=[Command.set(cls.company_a.ids)],
        )
        cls.manager = new_test_user(
            cls.env, login="c6_cmc_manager",
            groups="base.group_user,project.group_project_manager,cmc_base.group_cmc_manager",
            company_id=cls.company_a.id, company_ids=[Command.set(cls.company_a.ids)],
        )

    # ---- helpers ------------------------------------------------------------------------------------

    def _line(self, task, center, hours, start, end, material=0.0, name="C6 line"):
        return {"name": name, "task_id": task.id, "center_id": center.id if center else False, "hours_optimistic": hours,
                "hours_most_likely": hours, "hours_pessimistic": hours, "material_cost": material,
                "date_start": start, "date_end": end}

    def _pv(self, version):
        return {(row.task_id, row.date): row.planned_value for row in version.baseline_line_ids}

    def _cr(self, baseline, env=None, **vals):
        return (env or self._env_a())["cmc.evm.change.request"].create({
            "name": "CR-01 extra welding", "baseline_id": baseline.id, "task_id": self.t2.id,
            "date": date(2026, 4, 10), "cost_impact": 1500.0, **vals,
        })

    def _track_progress(self, when, values):
        """The real producer of the history: a tracked write of the progress, finalized at `when`."""
        with freeze_time(when):
            for task, pct in values.items():
                task.sudo().with_context(tracking_disable=False).write({"cmc_progress": pct})
            # why: tracking values are written by the precommit hook, here dated by the frozen clock
            self.env.cr.flush()

    def _job_run(self, date_from, date_to, project=None, **vals):
        run = self._env_a()["cmc.job.cost.run"].create({
            "name": "C6 job %s" % date_to, "company_id": self.company_a.id, "date_from": date_from, "date_to": date_to,
            "project_ids": [Command.set((project or self.prj).ids)], "overhead_rate": 0.0, "overhead_base": "hours", **vals,
        })
        run.action_compute()
        return run

    # ---- F19 / AD-121: the rate card is entered on the draft baseline -------------------------------

    def test_f19_cmc_user_fills_rate_card_and_plans_without_missing_rate(self):
        # F19 / AD-121: from the form a Controlling User types the rate card of a draft baseline (holder as a
        # reference, origin from the field context); the estimate with hours is then rated, no "No rate on the card"
        env = self._env_a(self.user)
        version = env["cmc.plan.version"].create({
            "name": "C6 baseline by user", "company_id": self.company_a.id, "date_from": JAN, "date_to": JUN_END,
            "version_type": "baseline", "project_id": self.prj.id, "cmc_rate_driver_id": self.hour.id,
        })
        version.write({"rate_ids": [
            Command.create({"holder_ref": "account.analytic.account,%d" % self.z.id, "driver_id": self.hour.id,
                            "date": JAN, "value": 50.0}),
            Command.create({"holder_ref": "account.analytic.account,%d" % self.y.id, "driver_id": self.hour.id,
                            "date": FEB, "value": 80.0}),
        ]})
        self.assertRecordValues(version.rate_ids.sorted("date"), [
            {"origin_model": "cmc.plan.version", "origin_id": version.id, "holder_model": "account.analytic.account",
             "holder_id": self.z.id, "component": "total", "value": 50.0},
            {"origin_model": "cmc.plan.version", "origin_id": version.id, "holder_model": "account.analytic.account",
             "holder_id": self.y.id, "component": "total", "value": 80.0},
        ])
        env["cmc.evm.estimate.line"].create([{**vals, "version_id": version.id} for vals in self._estimate_vals()])
        # Test (T3) is scheduled in April on Z: the January row of Z is valid from January on (M63)
        version.action_cmc_evm_plan()
        self.assertAlmostEqual(version.estimate_expected, 32200.0, places=2)
        test_line = version.estimate_line_ids.filtered(lambda line: line.task_id == self.t3)
        self.assertAlmostEqual(test_line.hourly_rate, 50.0, places=4)

    def test_f19_baseline_form_has_rate_card_page_for_the_user(self):
        # F19 / AD-121: the baseline form shows the rate card (holder reference, unit defaulted to the card unit)
        arch = self.env["cmc.plan.version"].with_user(self.user).get_views([(False, "form")])["views"]["form"]["arch"]
        nodes = etree.fromstring(arch).xpath("//field[@name='rate_ids']")
        self.assertTrue(nodes, "the baseline form has no rate card (rate_ids)")
        self.assertIn("default_driver_id", nodes[0].get("context") or "")
        self.assertIn("cmc_rate_driver_id", nodes[0].get("context") or "")
        self.assertTrue(nodes[0].xpath(".//list//field[@name='holder_ref']"), "the rate card lists the holder reference")
        self.assertTrue(nodes[0].xpath(".//list//field[@name='date']"), "the rate card lists the month")

    def test_f19_baseline_rate_holder_must_be_a_cmc_center(self):
        # F19 / AD-121: the Reference selector shows every analytic account: a baseline rate on a non-center is refused
        version = self._baseline(approve=False, risks=False, estimates=[], rate_card=())
        for holder in (self.obj_p, self.aa_p):  # a cost object; a job analytic account without CMC center type
            with self.subTest(holder=holder._name), self.assertRaises(ValidationError):
                self._env_a(self.user)["cmc.rate"].create({
                    "holder_ref": "%s,%d" % (holder._name, holder.id), "driver_id": self.hour.id, "date": JAN,
                    "value": 10.0, "origin_model": "cmc.plan.version", "origin_id": version.id,
                })

    def test_f19_center_rule_only_on_baselines(self):
        # F19 / AD-121 (guard): a budget version keeps rates on cost objects (the rule is the baseline's)
        budget = self.env["cmc.plan.version"].create(
            {"name": "C6 budget", "company_id": self.company_a.id, "date_from": JAN, "date_to": JUN_END}
        )
        rate = self.env["cmc.rate"].create({
            "holder_ref": "cmc.cost.object,%d" % self.obj_p.id, "driver_id": self.hour.id, "date": JAN, "value": 10.0,
            "origin_model": "cmc.plan.version", "origin_id": budget.id,
        })
        self.assertEqual(rate.holder_ref, self.obj_p)

    # ---- M63: rate "valid from the month", phases priced month by month ------------------------------

    def test_m63_one_january_rate_prices_a_march_june_phase(self):
        # M63 / AD-121: one rate card row in January is valid for a March-June phase (no row per month to type)
        version = self._baseline(approve=False, risks=False, rate_card=((self.z, JAN, 50.0),), estimates=[
            self._line(self.t2, self.z, 100.0, MAR, JUN_END),
        ])
        version.action_cmc_evm_plan()
        self.assertRecordValues(version.estimate_line_ids, [{"hourly_rate": 50.0, "cost_expected": 5000.0}])
        self.assertAlmostEqual(version.bac, 5000.0, places=2)

    def test_m63_phase_across_two_rates_priced_month_by_month(self):
        # M63: Jul 31 h at the January rate 50 + Aug 31 h at the August rate 70 = 3720, average 60, PV 1550 / 2170
        version = self._baseline(approve=False, risks=False, date_to=DEC_END,
                                 rate_card=((self.z, JAN, 50.0), (self.z, AUG, 70.0)),
                                 estimates=[self._line(self.t2, self.z, 62.0, JUL, AUG_END)])
        version.action_cmc_evm_plan()
        self.assertRecordValues(version.estimate_line_ids, [{"hourly_rate": 60.0, "cost_expected": 3720.0}])
        self.assertEqual(self._pv(version), {(self.t2, JUL): 1550.0, (self.t2, AUG): 2170.0})

    def test_m63_latest_rate_before_the_month_wins(self):
        # M63: Jan 50, Feb 80 on Z -> a March line takes the February row, the latest valid one
        version = self._baseline(approve=False, risks=False, rate_card=((self.z, JAN, 50.0), (self.z, FEB, 80.0)),
                                 estimates=[self._line(self.t2, self.z, 10.0, MAR, MAR_END)])
        version.action_cmc_evm_plan()
        self.assertRecordValues(version.estimate_line_ids, [{"hourly_rate": 80.0, "cost_expected": 800.0}])

    def test_m63_no_rate_before_the_phase_names_the_center(self):
        # M63: a rate published after the start of the phase does not cover its first month -> error naming the center
        version = self._baseline(approve=False, risks=False, rate_card=((self.y, MAR, 80.0),),
                                 estimates=[self._line(self.t2, self.y, 10.0, FEB, MAR_END)])
        with self.assertRaises(UserError) as caught:
            version.action_cmc_evm_plan()
        self.assertIn(self.y.name, str(caught.exception))

    # ---- M64 / M65: PV by days --------------------------------------------------------------------------

    def test_m64_pv_phased_by_days(self):
        # M64 / AD-127: Jan 15 - Feb 14 = 17 + 14 days -> material 3100 split 1700 / 1400, not 1550 / 1550
        version = self._baseline(approve=False, risks=False, rate_card=(), estimates=[
            self._line(self.t1, False, 0.0, date(2026, 1, 15), date(2026, 2, 14), material=3100.0),
        ])
        version.action_cmc_evm_plan()
        self.assertEqual(self._pv(version), {(self.t1, JAN): 1700.0, (self.t1, FEB): 1400.0})

    def test_m64_fixture_baseline_phased_by_days(self):
        # M64 / AD-127: the fixture baseline by days of each month; every task total is kept (BAC 32200)
        version = self._baseline(risks=False)
        self.assertEqual(self._pv(version), {
            (self.t1, JAN): 2758.47, (self.t1, FEB): 2491.53,
            (self.t2, FEB): 7267.41, (self.t2, MAR): 8046.07, (self.t2, APR): 7786.52,
            (self.t3, APR): 1893.44, (self.t3, MAY): 1956.56,
        })
        self.assertAlmostEqual(version.bac, 32200.0, places=2)

    def test_m65_status_month_pv_up_to_the_status_date(self):
        # M65: at March 15 the March PV of Build counts 15 / 31 days: 7267.41 + 3893.26; Design 5250 -> PV 16410.67
        baseline = self._baseline(risks=False)
        job_mid = self._job_run(MAR, date(2026, 3, 15))
        run = self._evm(baseline, job_mid, date(2026, 3, 15), {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        self.assertRecordValues(run, [{"pv": 16410.67, "ev": 16800.0, "ac": 17000.0, "sv": 389.33}])
        self.assertRecordValues(run.task_line_ids.sorted(lambda line: line.task_id.id), [
            {"task_id": self.t1.id, "pv": 5250.0},
            {"task_id": self.t2.id, "pv": 11160.67},
            {"task_id": self.t3.id, "pv": 0.0},
        ])

    # ---- M62: progress at the status date ---------------------------------------------------------------

    def test_m62_recomputed_report_reads_progress_at_status_date(self):
        # M62: the progress moved on after March; the March report (computed or recomputed) keeps the March figures
        baseline = self._baseline(risks=False)
        self._track_progress("2026-02-10 12:00:00", {self.t1: 60.0, self.t2: 10.0})
        self._track_progress("2026-03-10 12:00:00", {self.t1: 100.0, self.t2: 50.0})
        self._track_progress("2026-04-20 12:00:00", {self.t2: 90.0})
        mar = self._evm(baseline, self.job_mar, MAR_END)
        self.assertRecordValues(mar, [{"ev": 16800.0}])
        self.assertRecordValues(mar.task_line_ids.sorted(lambda line: line.task_id.id), [
            {"task_id": self.t1.id, "percent_complete": 100.0, "ev": 5250.0},
            {"task_id": self.t2.id, "percent_complete": 50.0, "ev": 11550.0},
            {"task_id": self.t3.id, "percent_complete": 0.0, "ev": 0.0},
        ])
        mar.action_reset_to_draft()
        mar.action_compute()
        self.assertRecordValues(mar, [{"ev": 16800.0}])

    def test_status_date_ends_at_midnight_of_the_company(self):
        # DL-547: progress typed at 00:30 of 1 February and of 1 April in Italy belongs to the next report
        self._set_company_zone(self.company_a)
        baseline = self._baseline(risks=False)
        self._track_progress("2026-01-31 22:30:00", {self.t1: 20.0})
        self._track_progress("2026-01-31 23:30:00", {self.t1: 60.0})
        self._track_progress("2026-03-31 21:30:00", {self.t1: 80.0})
        self._track_progress("2026-03-31 22:30:00", {self.t1: 100.0})
        for job_run, status_date, percent in ((self.job_jan, JAN_END, 20.0), (self.job_mar, MAR_END, 80.0)):
            run = self._evm(baseline, job_run, status_date)
            self.assertEqual(run.task_line_ids.filtered(lambda line: line.task_id == self.t1).percent_complete, percent)

    def test_m62_february_report_after_the_fact(self):
        # M62: a February report computed in April reads the February 10 progress: 5250 x 60 % + 23100 x 10 % = 5460
        baseline = self._baseline(risks=False)
        self._track_progress("2026-02-10 12:00:00", {self.t1: 60.0, self.t2: 10.0})
        self._track_progress("2026-03-10 12:00:00", {self.t1: 100.0, self.t2: 50.0})
        feb = self._evm(baseline, self.job_feb, FEB_END)
        self.assertRecordValues(feb, [{"ev": 5460.0}])

    def test_m62_untracked_progress_falls_back_to_current_value(self):
        # M62 (ADR fallback): a task without any tracked change reads its current progress
        baseline = self._baseline(risks=False)
        self._track_progress("2026-03-10 12:00:00", {self.t1: 100.0})
        self.t3.sudo().with_context(tracking_disable=True).write({"cmc_progress": 40.0})
        mar = self._evm(baseline, self.job_mar, MAR_END)
        t3_line = mar.task_line_ids.filtered(lambda line: line.task_id == self.t3)
        self.assertRecordValues(t3_line, [{"percent_complete": 40.0, "ev": 1540.0}])

    def test_m62_progress_history_read_set_based(self):
        # M62 / AD-114: the tracking history is unbounded; Compute on 40 tasks x 3 changes costs what 4 tasks cost
        def volume(n):
            tasks = self.su["project.task"].create([{"name": "C6 vol %s-%s" % (n, i), "project_id": self.prj.id} for i in range(n)])
            version = self._baseline(risks=False, rate_card=((self.z, JAN, 50.0),), estimates=[
                self._line(task, self.z, 10.0, JAN, MAR_END, name=task.name) for task in tasks
            ])
            for when, pct in (("2026-01-20 12:00:00", 10.0), ("2026-02-20 12:00:00", 30.0), ("2026-03-20 12:00:00", 50.0)):
                self._track_progress(when, dict.fromkeys(tasks, pct))
            return self._evm(version, self.job_mar, MAR_END, compute=False)

        small, big = volume(4), volume(40)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.action_compute()
        self.env.flush_all()
        budget = self.cr.sql_log_count - start + 4
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
        self.assertRecordValues(big, [{"bac": 20000.0, "ev": 10000.0}])

    # ---- M66: AC on the cost basis of the baseline --------------------------------------------------------

    def test_m66_direct_baseline_compares_prime_cost(self):
        # M66: overhead 10 % of prime cost -> job cost 18700, prime 17000; a direct baseline reads AC = 17000
        job = self._job_run(MAR, MAR_END, overhead_rate=0.1, overhead_base="direct_cost")
        self.assertRecordValues(job.sheet_ids, [{"prime_cost": 17000.0, "job_cost": 18700.0}])
        direct = self._baseline(risks=False, evm_cost_basis="direct")
        run = self._evm(direct, job, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        self.assertRecordValues(run, [{"ac": 17000.0, "ev": 16800.0, "cv": -200.0}])

    def test_m66_full_baseline_compares_job_cost(self):
        # M66 (guard): the default basis is the full job cost, as before
        job = self._job_run(MAR, MAR_END, overhead_rate=0.1, overhead_base="direct_cost")
        full = self._baseline(risks=False)
        self.assertEqual(full.evm_cost_basis, "full")
        run = self._evm(full, job, MAR_END, {self.t1: 100.0, self.t2: 50.0, self.t3: 0.0})
        self.assertRecordValues(run, [{"ac": 18700.0}])

    def test_m66_cost_basis_locked_when_approved(self):
        # M66: the basis decides AC: an approved baseline keeps it
        version = self._baseline(risks=False)
        with self.assertRaises(UserError):
            version.evm_cost_basis = "direct"

    # ---- M67: portfolio S-curve ------------------------------------------------------------------------

    def test_m67_portfolio_curve_sums_the_latest_report_of_each_job(self):
        # M67: with the "latest report" filter, one run per job: January PV of P 2758.47 + of Q 500 = 3258.47
        self._history(self._baseline(risks=False))
        q_base = self._env_a()["cmc.plan.version"].create({
            "name": "C6 baseline Q", "company_id": self.company_a.id, "date_from": JAN, "date_to": JUN_END,
            "version_type": "baseline", "project_id": self.prj_q.id, "cmc_rate_driver_id": self.hour.id,
        })
        self.env["cmc.rate"]._cmc_publish(q_base, [{"holder": self.z, "driver": self.hour, "date": JAN, "value": 50.0}])
        self.env["cmc.evm.estimate.line"].create({**self._line(self.tq, self.z, 10.0, JAN, date(2026, 1, 31)), "version_id": q_base.id})
        q_base.action_approve()
        q_job = self._job_run(MAR, MAR_END, project=self.prj_q)
        self._progress({self.tq: 100.0})
        self._env_a()["cmc.evm.run"].create({
            "name": "C6 status Q", "company_id": self.company_a.id, "project_id": self.prj_q.id, "baseline_id": q_base.id,
            "job_run_id": q_job.id, "status_date": MAR_END,
        }).action_compute()
        field = self.env[SERIES]._fields["value"]
        self.assertEqual(field.aggregator, "sum")
        self.assertTrue(field.help, "the sum of the series needs its help (one report per job)")
        self.env.flush_all()
        groups = self.env[SERIES]._read_group(
            [("run_id.is_latest", "=", True), ("month", "=", JAN), ("project_id", "in", (self.prj | self.prj_q).ids)],
            ["series"], ["value:%s" % field.aggregator],
        )
        self.assertAlmostEqual(dict(groups)["pv"], 3258.47, places=2)

    # ---- F20: reject is a manager action ----------------------------------------------------------------

    def test_f20_cmc_user_cannot_reject_a_change_request(self):
        # F20: a rejection is final (no way back to draft): a Controlling User cannot decide it
        cr = self._cr(self._baseline(risks=False), env=self._env_a(self.user))
        with self.assertRaises(AccessError):
            cr.action_reject()
        self.assertEqual(cr.state, "draft")

    def test_f20_manager_rejects_a_change_request(self):
        # F20: the manager, who approves, also rejects
        cr = self._cr(self._baseline(risks=False), env=self._env_a(self.user))
        cr.with_user(self.manager).action_reject()
        self.assertEqual(cr.state, "rejected")

    def test_f20_reject_button_shown_to_the_manager_only(self):
        # F20: the Reject button of the change request form is reserved to the manager group
        Cr = self.env["cmc.evm.change.request"]

        def has_reject(user):
            arch = Cr.with_user(user).get_views([(False, "form")])["views"]["form"]["arch"]
            return bool(etree.fromstring(arch).xpath("//button[@name='action_reject']"))

        self.assertFalse(has_reject(self.user))
        self.assertTrue(has_reject(self.manager))

    # ---- M72: re-baseline name and superseded baseline ------------------------------------------------

    def test_m72_rebaseline_named_after_lineage_and_change_request(self):
        # M72: "WP15 baseline (copy)" says nothing; the re-baseline is "Rebaseline n (CR name)"
        baseline = self._baseline(risks=False)
        first = self._cr(baseline)
        second = self._cr(baseline, name="CR-02 extra test bench", task_id=self.t3.id, cost_impact=800.0)
        first.action_approve()
        second.action_approve()
        self.assertEqual(first.new_baseline_id.name, "Rebaseline 1 (CR-01 extra welding)")
        self.assertEqual(second.new_baseline_id.name, "Rebaseline 2 (CR-02 extra test bench)")

    def test_m72_approved_rebaseline_supersedes_its_parent(self):
        # M72: once the re-baseline is approved the old one is "superseded" and no longer offered to EVM reports
        baseline = self._baseline(risks=False)
        cr = self._cr(baseline)
        cr.action_approve()
        rebaseline = cr.new_baseline_id
        self.assertFalse(baseline.cmc_superseded, "a draft re-baseline supersedes nothing yet")
        rebaseline.action_approve()
        self.assertRecordValues(baseline | rebaseline, [{"cmc_superseded": True}, {"cmc_superseded": False}])
        domain = self.env["cmc.evm.run"]._fields["baseline_id"].domain
        if isinstance(domain, str):
            domain = safe_eval(domain, {"project_id": self.prj.id, "company_id": self.company_a.id})
        elif callable(domain):
            domain = domain(self.env["cmc.evm.run"])
        offered = self.env["cmc.plan.version"].search(list(domain) + [("project_id", "=", self.prj.id)])
        self.assertIn(rebaseline, offered)
        self.assertNotIn(baseline, offered)

    # ---- M73: no validation inside the compute -------------------------------------------------------

    def test_m73_emv_compute_never_raises(self):
        # M73: typing 150 % shows a value; the constraint, not the compute, refuses the save
        draft = self.env["cmc.evm.risk"].new({"name": "C6 typo", "probability": 150.0, "impact": 1000.0})
        self.assertAlmostEqual(draft.emv, 1500.0, places=2)
        version = self._baseline(approve=False, risks=False)
        with self.assertRaises(ValidationError):
            self.env["cmc.evm.risk"].create({"version_id": version.id, "name": "C6 typo", "probability": 150.0, "impact": 1000.0})

    # ---- F03: a computed report is deleted only after a reset --------------------------------------------

    def test_f03_computed_evm_report_needs_reset_before_unlink(self):
        # F03 (B1 mixin) as the manager (the Controlling User has no unlink on runs: A13, not in this lane)
        run = self._evm(self._baseline(risks=False), self.job_mar, MAR_END, {self.t1: 100.0}, env=self._env_a(self.manager))
        with self.assertRaises(UserError):
            run.unlink()
        run.action_reset_to_draft()
        run.unlink()
        self.assertFalse(run.exists())
