"""Lot E6, DL-217: the labour transfer records the hours it read; QC-09 compares them with the hours of today.

Invariant: a line is read by one executed transfer, and every difference between today's hours and the read ones shows in QC-09.
"""

from datetime import date
from importlib.util import module_from_spec, spec_from_file_location

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.misc import file_path
from odoo.tools.safe_eval import safe_eval

from .e6_common import NOV, NOV_END, OCT, OCT_END, E6Mixin

NOV_2 = date(2026, 11, 2)
SEP, SEP_END = date(2026, 9, 1), date(2026, 9, 30)
OCT_20 = date(2026, 10, 20)
NOVEMBER = "Timesheet anomalies of November 2026: "
OCTOBER = "Timesheet anomalies of October 2026: "


@tagged("post_install", "-at_install")
class TestE6Dl217(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Dl217")
        company = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.worker = new_test_user(
            cls.env, login="e6_dl217_worker", name="M. Rossi", groups="base.group_user,hr_timesheet.group_hr_timesheet_user", **company,
        )
        cls.approver = new_test_user(
            cls.env, login="e6_dl217_approver", name="Approver",
            groups="base.group_user,hr_timesheet.group_timesheet_manager,project.group_project_manager", **company,
        )
        cls.rossi = cls._employee("M. Rossi", user_id=cls.worker.id)
        cls.verdi = cls._employee("V. Verdi")
        cls.early = cls._log(cls.rossi, cls.c101, 100.0)
        cls.task = cls.env["project.task"].create({"name": "Task", "project_id": cls.c101.id})
        cls.line = cls.env["account.analytic.line"].create({
            "name": "otto", "project_id": cls.c101.id, "task_id": cls.task.id, "employee_id": cls.rossi.id, "unit_amount": 8.0,
            "date": OCT_20,
        })

    def _october(self, close=True):
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 108 * 32.0, 2, msg="precondition")
        if close:
            self._close(OCT)
        return run

    def _mine(self):
        return self.line.with_user(self.worker)

    def _new(self, hours=8.0, day=OCT_20, project=None):
        return self.env["account.analytic.line"].with_user(self.worker).create(
            {"name": "nuove", "project_id": (project or self.c101).id, "unit_amount": hours, "date": day}
        )

    def _reopen_and_recompute(self, run):
        self._period(OCT).with_user(self.manager).action_reopen("corrections")
        run.with_user(self.analyst).action_reset_to_draft()
        run.with_user(self.analyst).action_compute()

    def _assert_qc(self, month, message, amount):
        result = self._qc09(month)
        self.assertEqual((result.state, result.message), ("warning", message))
        self.assertAlmostEqual(result.amount, amount, 2)

    def _assert_read_once(self):
        groups = self.env["cmc.labour.transfer.read"].sudo()._read_group([("line_id", "!=", False)], ["line_id"], ["__count"])
        self.assertEqual({count for _line, count in groups}, {1})

    def test_reads_follow_the_run(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october(close=False)
        self.assertEqual(run.read_ids.line_id, self.early | self.line)
        self.assertEqual(sum(run.read_ids.mapped("hours")), 108.0)
        self.assertRecordValues(run.read_ids.filtered(lambda r: r.line_id == self.line), [{
            "date": OCT, "hours": 8.0, "project_id": self.c101.id, "employee_id": self.rossi.id, "company_id": self.company.id,
        }])
        run.with_user(self.analyst).action_reset_to_draft()
        self.assertFalse(run.read_ids)

    def test_reads_are_written_by_the_system_only(self):
        # FS-0107 (lotto E6) DL-217
        read = self._october(close=False).read_ids[:1]
        for user in (self.analyst, self.manager):
            mine = read.with_user(user)
            self.assertEqual(mine.hours, read.hours)
            for attempt in (
                lambda: mine.write({"hours": 0.0}), mine.unlink,
                lambda: mine.create({"transfer_id": read.transfer_id.id, "company_id": self.company.id, "date": OCT}),
            ):
                with self.assertRaises(AccessError), self.env.cr.savepoint():
                    attempt()

    def test_wrong_date_corrected_into_an_open_month_is_transferred_there(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        line = self._new()
        line.write({"date": NOV_2})
        november = self._run(date_from=NOV, date_to=NOV_END)
        self.assertAlmostEqual(self._mod(november, self.c101), 256.0, 2)
        self.assertEqual(november.read_ids.line_id, line.sudo())
        self.assertEqual(self._qc09(NOV).state, "passed")
        self._assert_read_once()

    def test_read_line_moved_to_a_later_month_is_not_read_again(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        self._mine().write({"date": NOV_2})
        november = self._run(date_from=NOV, date_to=NOV_END)
        self.assertFalse(november.posted_line_ids)
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now 0 on jobs", 8.0)

    def test_read_line_moved_to_an_earlier_month_is_not_read_again(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        self._mine().write({"date": date(2026, 9, 15)})
        september = self._run(date_from=SEP, date_to=SEP_END)
        self.assertFalse(september.posted_line_ids)
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now 0 on jobs", 8.0)

    def test_moved_out_then_reopened_and_recomputed_is_read_once(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october()
        self._mine().write({"date": NOV_2})
        november = self._run(date_from=NOV, date_to=NOV_END)
        self._reopen_and_recompute(run)
        self.assertAlmostEqual(self._mod(run, self.c101), 3200.0, 2)
        self._assert_qc(NOV, NOVEMBER + "8 hours of November 2026 not transferred", 8.0)
        november.with_user(self.analyst).action_reset_to_draft()
        november.with_user(self.analyst).action_compute()
        self.assertEqual(november.read_ids.line_id, self.line)
        self.assertEqual(self._qc09(NOV).state, "passed")
        self._assert_read_once()

    def test_hours_reduced_or_zeroed_after_the_close_fail_with_true_figures(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        for hours, gap in ((4.0, 4.0), (0.0, 8.0)):
            self._mine().write({"unit_amount": hours})
            self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now %d on jobs" % hours, gap)

    def test_opposite_differences_do_not_cancel_out(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        self._mine().write({"unit_amount": 6.0})
        self.early[:1].with_user(self.worker).write({"unit_amount": 12.0})
        self._assert_qc(
            NOV, NOVEMBER + "8 hours of October 2026 already transferred, now 6 on jobs; "
            "10 hours of October 2026 already transferred, now 12 on jobs", 4.0,
        )

    def test_hours_logged_between_compute_and_close_show_in_the_month(self):
        # FS-0107 (lotto E6) DL-217
        self._october(close=False)
        line = self._new()
        self._assert_qc(OCT, OCTOBER + "8 hours of October 2026 not transferred", 8.0)
        result = self._qc09(OCT)
        self.assertEqual(self.env[result.res_model].sudo().search(safe_eval(result.domain)), line.sudo())

    def test_task_moved_to_another_project(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october()
        self.task.with_user(self.approver).write({"project_id": self.c102.id})
        self.assertRecordValues(self.line, [{"project_id": self.c102.id, "cmc_after_close_month": NOV}])
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now on another project or employee", 8.0)
        self._reopen_and_recompute(run)
        self.assertAlmostEqual(self._mod(run, self.c102), 256.0, 2)
        self.assertEqual(self._qc09(NOV).state, "passed")
        self.assertEqual(self._qc09(OCT).state, "passed")

    def test_employee_changed_after_the_close(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        self.line.with_user(self.approver).write({"employee_id": self.verdi.id})
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now on another project or employee", 8.0)

    def test_reopened_and_recomputed_month_reports_nothing(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october()
        self._mine().write({"unit_amount": 4.0})
        self._new()
        self._reopen_and_recompute(run)
        self.assertEqual(self._qc09(OCT).state, "passed")
        self.assertEqual(self._qc09(NOV).state, "passed")

    def test_read_line_of_a_closed_month_cannot_be_deleted(self):
        # FS-0107 (lotto E6) DL-217
        self._october()
        with self.assertRaisesRegex(UserError, "is closed"), self.env.cr.savepoint():
            self._mine().unlink()
        # moved out of the closed month it stays the figure of that month
        self._mine().write({"date": NOV_2})
        with self.assertRaisesRegex(UserError, "is closed"), self.env.cr.savepoint():
            self._mine().unlink()

    def test_unread_lines_of_a_closed_month_are_deleted(self):
        # FS-0107 (lotto E6) DL-217
        internal = self._new(project=self.internal)
        self._october()
        late = self._new()
        (internal | late).unlink()
        self.assertFalse((internal | late).exists())
        self.assertEqual(self._qc09(NOV).state, "passed")

    def test_read_line_of_an_open_month_is_deleted_and_reported(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october(close=False)
        self._mine().unlink()
        self.assertEqual(len(run.read_ids.filtered(lambda r: not r.line_id)), 1)
        self._assert_qc(OCT, OCTOBER + "8 hours of October 2026 already transferred, now 0 on jobs", 8.0)

    def test_migration_rebuilds_the_reads_of_executed_transfers(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october(close=False)
        keys = ["line_id", "date", "hours", "project_id", "employee_id", "company_id"]
        before = [{key: row[key] for key in keys} for row in run.read_ids.sorted("line_id").read(keys, load=None)]
        self.env.cr.execute("DELETE FROM cmc_labour_transfer_read WHERE transfer_id = %s", [run.id])
        self.env.invalidate_all()
        spec = spec_from_file_location("e6_post_migrate", file_path("cmc_hr_timesheet/migrations/19.0.1.10.0/post-migrate.py"))
        script = module_from_spec(spec)
        spec.loader.exec_module(script)
        for _twice in range(2):
            script.migrate(self.env.cr, "19.0.1.9.0")
            self.env.invalidate_all()
            after = [{key: row[key] for key in keys} for row in run.read_ids.sorted("line_id").read(keys, load=None)]
            self.assertEqual(after, before)

    def test_migration_warns_when_the_hours_differ_from_the_legs(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october(close=False)
        self.env.cr.execute("DELETE FROM cmc_labour_transfer_read WHERE transfer_id = %s", [run.id])
        self.env.invalidate_all()
        self.line.unit_amount = 4.0
        with self.assertLogs("odoo.addons.cmc_hr_timesheet.models.cmc_labour_transfer", "WARNING") as logs:
            self.env["cmc.labour.transfer"]._cmc_rebuild_reads()
        self.assertIn("104.00 hours rebuilt from the timesheets, 108.00 on its posted lines", logs.output[0])

    def test_qc09_and_compute_queries_independent_of_the_lines(self):
        # FS-0107 (lotto E6) DL-217
        run = self._october(close=False)
        Check, period = self.env["cmc.quality.check"], self._period()

        def recompute():
            run.with_user(self.analyst).action_reset_to_draft()
            run.with_user(self.analyst).action_compute()

        def differences():
            self.early[:2].write({"unit_amount": 9.0})
            self._new()
            return self._count_queries(lambda: Check._cmc_qc_09(period))

        recompute()
        computed, checked = self._count_queries(recompute), differences()
        self._log(self.rossi, self.c101, 30.0, chunk=1.0)
        self.early.write({"unit_amount": 7.0})
        self.assertLessEqual(self._count_queries(lambda: Check._cmc_qc_09(period)), checked + 1)
        self.assertLessEqual(self._count_queries(recompute), computed + 1)

    # ---- DL-218 -----------------------------------------------------------------------------------------------------

    def _clear_reads(self, run):
        self.env.cr.execute("DELETE FROM cmc_labour_transfer_read WHERE transfer_id = %s", [run.id])
        self.env.invalidate_all()

    def _rebuild(self):
        self.env["cmc.labour.transfer"]._cmc_rebuild_reads()
        self.env.flush_all()
        self.env.invalidate_all()

    def test_rebuild_leaves_out_lines_logged_after_the_compute(self):
        # FS-0107 (lotto E6) DL-218
        run = self._october(close=False)
        line = self._new()
        self.env.cr.execute("UPDATE account_analytic_line SET create_date = create_date + interval '1 day' WHERE id = %s", [line.id])
        self._clear_reads(run)
        self._rebuild()
        self.assertEqual(run.read_ids.line_id, self.early | self.line)
        self._assert_qc(OCT, OCTOBER + "8 hours of October 2026 not transferred", 8.0)

    def test_rebuild_reads_the_zero_cost_line_of_a_valued_group(self):
        # FS-0107 (lotto E6) DL-218
        free = self._new(hours=2.0)
        free.sudo().amount = 0.0
        run = self._run()
        self.assertIn(free.sudo(), run.read_ids.line_id, "precondition: the group has a cost, the compute reads the line")
        self._clear_reads(run)
        self._rebuild()
        self.assertEqual(run.read_ids.line_id, self.early | self.line | free.sudo())

    def test_rebuild_mismatch_is_in_the_warnings_once(self):
        # FS-0107 (lotto E6) DL-218
        run = self._october(close=False)
        self._clear_reads(run)
        self.line.unit_amount = 4.0
        before = run.compute_warning or ""
        message = "Hours rebuilt at the upgrade: 104, against 108 posted. Check the timesheets of these months."
        with self.assertLogs("odoo.addons.cmc_hr_timesheet.models.cmc_labour_transfer", "WARNING"):
            self._rebuild()
        warning, reads = run.compute_warning, run.read_ids
        self.assertEqual(warning, "\n".join(filter(None, [before, message])))
        self._rebuild()
        self.assertEqual((run.compute_warning, run.read_ids), (warning, reads))

    def test_reset_marks_the_lines_it_leaves_in_a_closed_month(self):
        # FS-0107 (lotto E6) DL-218
        run = self._october()
        self._mine().write({"date": NOV_2})
        self._run(date_from=NOV, date_to=NOV_END)
        self._close(NOV)
        self._reopen_and_recompute(run)
        self.assertEqual(self.line.cmc_after_close_month, date(2026, 12, 1))
        self._assert_qc(
            date(2026, 12, 1), "Timesheet anomalies of December 2026: 8 hours of November 2026 logged, changed or validated "
            "after its close, not transferred", 8.0,
        )

    def test_line_moved_to_another_company_is_reported_by_the_one_that_read_it(self):
        # FS-0107 (lotto E6) DL-218
        self._october()
        other = self.env["res.company"].create({"name": "E6 Dl217 other", "currency_id": self.company.currency_id.id})
        self.approver.company_ids = [(4, other.id)]
        account = self.env["account.analytic.account"].create({"name": "Altra", "plan_id": self.plan.id, "company_id": other.id})
        project = self.env["project.project"].create(
            {"name": "Altra", "account_id": account.id, "company_id": other.id, "cmc_timesheet_usage": "job"}
        )
        self.line.with_user(self.approver).with_context(allowed_company_ids=(self.company | other).ids).write({"project_id": project.id})
        self.assertRecordValues(self.line, [{"company_id": other.id, "cmc_after_close_month": NOV}])
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now 0 on jobs", 8.0)

    def test_project_and_hours_changed_together_are_a_reassignment(self):
        # FS-0107 (lotto E6) DL-218
        self._october()
        self._mine().write({"project_id": self.c102.id, "task_id": False, "unit_amount": 10.0})
        self._assert_qc(NOV, NOVEMBER + "8 hours of October 2026 already transferred, now on another project or employee", 10.0)

    def test_refused_time_off_of_a_closed_month(self):
        # FS-0107 (lotto E6) DL-218
        if "holiday_id" not in self.env["account.analytic.line"]._fields:
            self.skipTest("project_timesheet_holidays is not installed")
        self.company.internal_project_id = self.internal
        self.company.leave_timesheet_task_id = self.env["project.task"].create({"name": "Ferie", "project_id": self.internal.id})
        kind = self.env["hr.leave.type"].create(
            {"name": "Ferie E6", "requires_allocation": False, "company_id": self.company.id, "leave_validation_type": "hr"}
        )
        leaves = self.env["hr.leave"].create([
            {"holiday_status_id": kind.id, "employee_id": self.rossi.id, "request_date_from": day, "request_date_to": day}
            for day in (date(2026, 10, 26), date(2026, 10, 27))
        ])
        leaves.action_approve()
        self.assertTrue(leaves.timesheet_ids, "precondition")
        self._october()
        leaves[0].action_refuse()
        leaves[1]._force_cancel("annullata")
        self.assertFalse(leaves.sudo().timesheet_ids)
        self.assertEqual(self._qc09(NOV).state, "passed")
