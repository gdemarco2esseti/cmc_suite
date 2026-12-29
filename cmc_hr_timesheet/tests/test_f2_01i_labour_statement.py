"""Lot C1 in cmc_hr_timesheet: row L of the statement, QC-05 and QC-09 (FS-0110 §5.1 row L, §5.2; DL-102, DL-103, DL-104).

CONTRACT (FS-0108, lotto E5: row L and QC-05 are built by cmc_account from the one transfer predicate, AD-202/AD-203; the labour
transfer only adds its legs to the predicate)
- row L (section 'cost', code 'L'): the transfer legs of the window (here ``cmc.labour.transfer.posted_line_ids``), informative,
  sum 0.00; it opens the legs. The legs are claimed by L, so they never fall in the row OTHER.
- QC-05 (sum of the transfer legs of the period != 0, blocking, locked; message "The internal transfers of ...") and, from this
  module, QC-09 (timesheet hours at zero cost in the period, warning, amount = hours).

A far month (March 2031) keeps the demo timesheets of the main company out of the figures (as in test_timesheet_mod).
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

DAY, FIRST, LAST = date(2031, 3, 15), date(2031, 3, 1), date(2031, 3, 31)


@tagged("post_install", "-at_install")
class TestF201iLabourStatement(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.AL = cls.env["account.analytic.line"]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.home = cls.env["account.analytic.account"].create(
            {"name": "F2I Reparto di Mario", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.emp = cls.env["hr.employee"].create({"name": "F2I Mario", "hourly_cost": 30.0, "company_id": cls.company.id})
        cls.emp.cmc_center_id = cls.home
        cls.job_account = cls.env["account.analytic.account"].create(
            {"name": "F2I Commessa di Mario", "plan_id": cls.plan.id, "company_id": cls.company.id}
        )
        cls.job = cls.env["project.project"].create(
            {"name": "F2I Commessa Mario", "account_id": cls.job_account.id, "cmc_timesheet_usage": "job", "company_id": cls.company.id}
        )
        cls.company.cmc_labour_rate_mode = "employee"
        # the gross cost of the center, so the relief has something to relieve
        cls.AL.create({"name": "F2I paghe Mario", "date": DAY, "amount": -1000.0, "account_id": cls.home.id, "cmc_behavior": "fixed"})

    def _transfer(self):
        self.AL.create({"name": "work", "project_id": self.job.id, "employee_id": self.emp.id, "unit_amount": 2.0, "date": DAY})
        run = self.env["cmc.labour.transfer"].create(
            {"name": "F2I Mario marzo", "company_id": self.company.id, "date_from": FIRST, "date_to": LAST}
        )
        run.action_compute()
        self.assertTrue(run.posted_line_ids, "precondition: the transfer posted its legs")
        return run

    def _statement(self):
        statement = self.env["cmc.coge.statement"].create({"company_id": self.company.id, "date_from": FIRST, "date_to": LAST})
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _lines(statement, code):
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def _open(self, lines):
        records = None
        for line in lines:
            action = line.action_open_lines()
            # why sudo: what the domain selects is checked
            found = self.env[action["res_model"]].sudo().search(action["domain"])
            records = found if records is None else records | found
        return records if records is not None else self.AL.browse()

    def _period(self):
        Period = self.env["cmc.control.period"]
        period = Period.search([("company_id", "=", self.company.id), ("version_id", "=", False), ("date", "=", FIRST)])
        return period or Period.create({"company_id": self.company.id, "date": FIRST})

    def _result(self, period, code):
        period.action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == code)
        self.assertEqual(len(result), 1, "one result of %s" % code)
        return result

    # ---- row L ---------------------------------------------------------------------------------------------------------

    def test_row_l_labour_transfer_sums_to_zero_and_opens_the_legs(self):
        # FS-0110 §5.1 row L / §8.1 «manodopera ±22.500,00 … 0,00» (here ±60.00): informative, sum 0.00, opens the legs
        run = self._transfer()
        statement = self._statement()
        rows = self._lines(statement, "L")
        self.assertTrue(rows, "the statement has the row L")
        self.assertEqual(round(sum(rows.mapped("amount")), 2), 0.00, "sum 0.00")
        self.assertEqual(self._open(rows), run.posted_line_ids, "L opens the legs of the transfer")

    def test_row_other_does_not_hold_the_legs(self):
        # DL-104 «niente conta due volte»: the legs claimed by L are not in the row OTHER
        run = self._transfer()
        statement = self._statement()
        self.assertFalse(self._open(self._lines(statement, "OTHER")) & run.posted_line_ids, "the legs are not in OTHER")

    # ---- QC-05 ---------------------------------------------------------------------------------------------------------

    def test_qc05_passes_when_transfer_sums_to_zero(self):
        self._transfer()
        self.assertRecordValues(self._result(self._period(), "QC-05"), [{"state": "passed", "amount": 0.0}])

    def test_qc05_blocking_when_a_leg_is_missing(self):
        # FS-0110 §5.2 QC-05: a leg of 10.00 without its counter-leg: the transfers of March sum to 10.00: blocking
        run = self._transfer()
        # a leg without counter-leg: what a broken transfer leaves (written by hand on purpose, no producer writes it); the
        # run sentinel lets the test write a relocation line, as only compute/reset may
        self.AL.sudo().with_context(cmc_run_state=CMC_RUN_STATE).create({
            "name": "F2I gamba orfana", "date": LAST, "amount": -10.0, "account_id": self.job_account.id,
            "company_id": self.company.id, "cmc_labour_transfer_id": run.id, "cmc_is_relocation": True,
        })
        result = self._result(self._period(), "QC-05")
        self.assertEqual(result.state, "blocking")
        self.assertAlmostEqual(abs(result.amount), 10.0, 2)

    def test_qc05_locked(self):
        # FS-0110 §5.2: QC-05 is always blocking
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        check = Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-05")])
        self.assertTrue(check.locked)
        with self.assertRaisesRegex(UserError, "QC-05 is always blocking"):
            check.write({"severity": "warning"})
            self.env.flush_all()

    # ---- QC-09 ---------------------------------------------------------------------------------------------------------

    def test_qc09_zero_cost_hours(self):
        # FS-0110 §5.2 QC-09 (C1 part: hours at zero cost): 3 hours of an employee without hourly cost: warning, 3 hours
        free = self.env["hr.employee"].create({"name": "F2I Senza costo", "hourly_cost": 0.0, "company_id": self.company.id})
        # FS-0107 (lotto E6): QC-09 also counts the hours of employees without a cost center; only the zero cost is read here
        free.cmc_center_id = self.home
        project = self.env["project.project"].create({"name": "F2I Reparto", "account_id": self.home.id, "company_id": self.company.id})
        self.AL.create({"name": "work", "project_id": project.id, "employee_id": free.id, "unit_amount": 3.0, "date": DAY})
        result = self._result(self._period(), "QC-09")
        self.assertRecordValues(result, [{"state": "warning", "amount": 3.0}])

    def test_qc09_passes_with_costed_hours(self):
        project = self.env["project.project"].create({"name": "F2I Reparto", "account_id": self.home.id, "company_id": self.company.id})
        self.AL.create({"name": "work", "project_id": project.id, "employee_id": self.emp.id, "unit_amount": 3.0, "date": DAY})
        self.assertEqual(self._result(self._period(), "QC-09").state, "passed")
