"""Lot E5 in cmc_account: QC-05 and row L are defined here, generic over every bridge (FS-0110 row L, QC-05; AD-202, AD-203).

Contract: docs/plans/2026-12-21-lotto-E5-contract.md §4, §5. cmc_mrp does not depend on cmc_hr_timesheet: QC-05 and L must
exist with cmc_account alone and read the one transfer predicate. The legs themselves (labour transfer, work orders) are produced
by the bridges and tested there (cmc_hr_timesheet, cmc_mrp, cmc_suite).
"""

from unittest.mock import patch

from odoo.tests.common import tagged

from odoo.addons.cmc_account.models.cmc_quality_check import CmcQualityCheck as AccountQualityCheck

from .f2_01b_common import OCT, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestE5Qc05RowL(F201bCommon):
    def _statement(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": OCT, "date_to": OCT_END}
        )
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _rows(statement, code):
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def test_ad202_qc05_registered_by_cmc_account(self):
        """AD-202 / FS-0110 QC-05 «Trasferimenti di manodopera e lavorazioni a somma zero», blocking, always (locked): the
        definition comes from cmc_account itself, not from a bridge."""
        definitions = AccountQualityCheck._cmc_qc_definitions(self.env["cmc.quality.check"])
        self.assertEqual(definitions.get("QC-05"), {
            "name": "Labour and processing transfers sum to zero", "severity": "blocking", "locked": True, "sequence": 50,
        })
        self.assertIn("_cmc_qc_05", vars(AccountQualityCheck), "the check is evaluated by cmc_account")

    def test_qc05_catalog_locked(self):
        """FS-0110 §6: QC-05 stays always blocking in the company catalog."""
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        check = Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-05")])
        self.assertRecordValues(check, [{"severity": "blocking", "locked": True, "name": "Labour and processing transfers sum to zero"}])

    def test_qc05_passes_without_transfers(self):
        """FS-0110 QC-05: a month without transfers sums to 0.00."""
        period = self._period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        self.assertRecordValues(period.quality_result_ids.filtered(lambda result: result.code == "QC-05"), [
            {"state": "passed", "amount": 0.0},
        ])

    def test_ad202_row_l_built_by_cmc_account(self):
        """AD-202: row L exists even when no bridge contributes anything (cmc_account builds it from the predicate)."""
        Statement = type(self.env["cmc.coge.statement"])
        with patch.object(Statement, "_cmc_statement_contributions", lambda self, company, date_from, date_to: []):
            rows = self._rows(self._statement(), "L")
        self.assertRecordValues(rows, [{"amount": 0.0, "sequence": 120, "name": "Internal transfers (informative)"}])

    def test_row_l_once_whatever_the_bridges(self):
        """FS-0110 row L «manodopera e lavorazioni»: one informative row, never one per bridge."""
        self.assertEqual(len(self._rows(self._statement(), "L")), 1)
