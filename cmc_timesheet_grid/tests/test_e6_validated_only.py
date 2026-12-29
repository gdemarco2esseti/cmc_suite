"""Lot E6: «Solo ore validate» (FS-0107 §5.2, §7.2 «Solo ore validate (Enterprise) e ore non ancora validate»; contract §1, §3).

Company setting ``cmc_labour_validated_only`` (Boolean, default False), defined here because it only exists with the Enterprise
validation (``timesheet_grid``, field ``account.analytic.line.validated``, set by ``action_validate_timesheet``). On: the job
hours not validated stay out of the transfer and are listed: "38 hours of October 2026 not yet validated". The lines are
validated by a Timesheet Manager through the core action (real producer), the transfer is run by the Analyst.
"""

from datetime import date

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_hr_timesheet.tests.e6_common import NOV, NOV_END, OCT, E6Mixin


@tagged("post_install", "-at_install")
class TestE6ValidatedOnly(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Valid")
        cls.approver = new_test_user(
            cls.env, login="e6_valid_approver", name="E6 Approver", groups="base.group_user,hr_timesheet.group_timesheet_manager",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        cls.anna = cls._employee("A. Bianchi")
        cls.validated = cls._log(cls.anna, cls.c101, 100.0)
        cls.draft = cls._log(cls.anna, cls.c102, 38.0)
        cls.validated.with_user(cls.approver).action_validate_timesheet()

    def test_precondition_core_validation(self):
        self.assertTrue(all(self.validated.mapped("validated")))
        self.assertFalse(any(self.draft.mapped("validated")))

    def test_setting_default_off_and_in_settings(self):
        """FS-0107 §5.2: per company, default off (nothing changes on existing databases), in the settings."""
        self.assertFalse(self.company.cmc_labour_validated_only)
        self.assertIn("cmc_labour_validated_only", self.env["res.config.settings"]._fields)

    def test_off_transfers_every_hour(self):
        """Setting off: C-101 3.200,00 and C-102 1.216,00 (38 h x 32,00), no validation line."""
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 3200.0, 2)
        self.assertAlmostEqual(self._mod(run, self.c102), 1216.0, 2)
        self.assertFalse([w for w in self._warnings(run) if "validated" in w])

    def test_on_leaves_out_and_lists_hours_not_validated(self):
        """FS-0107 §7.2: setting on, the 38 h on C-102 are not validated → not transferred (C-102 nothing, MON relieved of
        3.200,00 only) and listed: "38 hours of October 2026 not yet validated"."""
        self.company.cmc_labour_validated_only = True
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 3200.0, 2)
        self.assertAlmostEqual(self._mod(run, self.c102), 0.0, 2)
        self.assertAlmostEqual(self._relief(run), 3200.0, 2)
        self.assertIn("38 hours of October 2026 not yet validated", self._warnings(run))

    def test_unvalidated_hours_moved_into_the_month_are_listed(self):
        # FS-0107 (lotto E6) DL-217
        self.company.cmc_labour_validated_only = True
        self._close(OCT)
        self.draft.with_user(self.approver).write({"date": date(2026, 11, 2)})
        run = self._run(date_from=NOV, date_to=NOV_END)
        self.assertIn("38 hours of November 2026 not yet validated", self._warnings(run))
        self.assertFalse(run.posted_line_ids)

    def test_validated_after_the_close_is_reported(self):
        # FS-0107 (lotto E6) DL-217
        self.company.cmc_labour_validated_only = True
        self._run()
        self._close(OCT)
        self.draft.with_user(self.approver).action_validate_timesheet()
        self.assertEqual(set(self.draft.mapped("cmc_after_close_month")), {NOV})
        result = self._qc09(NOV)
        # DL-218
        self.assertEqual(result.message, "Timesheet anomalies of November 2026: 38 hours of October 2026 logged, changed or validated "
                         "after its close, not transferred")

    def test_invalidated_after_the_close_is_marked_and_not_reported(self):
        # FS-0107 (lotto E6) DL-217
        self.company.cmc_labour_validated_only = True
        self._run()
        self._close(OCT)
        self.validated.with_user(self.approver).action_invalidate_timesheet()
        self.assertEqual(set(self.validated.mapped("cmc_after_close_month")), {NOV})
        self.assertNotIn("already transferred", self._qc09(NOV).message or "")

    def test_on_validated_later_and_rerun(self):
        """FS-0107 AC-11 «si ricalcola per intero»: once the 38 h are validated, the re-run transfers them too."""
        self.company.cmc_labour_validated_only = True
        run = self._run()
        self.draft.with_user(self.approver).action_validate_timesheet()
        run.with_user(self.analyst).action_reset_to_draft()
        run.with_user(self.analyst).action_compute()
        self.assertAlmostEqual(self._mod(run, self.c102), 1216.0, 2)
        self.assertFalse([w for w in self._warnings(run) if "validated" in w])

    def test_reset_marks_validated_lines_left_in_a_closed_month(self):
        # FS-0107 (lotto E6) DL-218
        run = self._run()
        self._close(OCT)
        line = self.validated[:1]
        line.with_user(self.approver).write({"date": date(2026, 11, 2)})
        self._close(NOV)
        self._period(OCT).with_user(self.manager).action_reopen("moved hours")
        run.with_user(self.analyst).action_reset_to_draft()
        self.assertEqual(line.cmc_after_close_month, date(2026, 12, 1))
