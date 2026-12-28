"""Lot F, piece F5 - FS-0110 QC-05: a passed check says that the transfers sum to zero.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5. Passed: «The internal transfers of October 2026 sum to zero»; failed: the
message of today, with the amount.

why the patch: cmc_account knows the legs only through ``_cmc_transfer_leg_domain`` and no bridge can produce a pair that does not
balance: the predicate is pointed at two plain lines.
"""

from unittest.mock import patch

from odoo.fields import Domain
from odoo.tests.common import tagged

from .f2_01b_common import OCT, OCT_DAY, F201bCommon

PASSED = "The internal transfers of October 2026 sum to zero"


@tagged("post_install", "-at_install")
class TestF5Qc05Message(F201bCommon):
    def _qc05(self, amounts=()):
        Line = self.env["account.analytic.line"]
        legs = Line.create([
            {"name": "F5 leg", "account_id": self.mon.id, "amount": amount, "date": OCT_DAY, "company_id": self.company.id} for amount in amounts
        ])
        period = self._period(OCT)
        with patch.object(type(Line), "_cmc_transfer_leg_domain", lambda self: Domain("id", "in", legs.ids)):
            period.with_user(self.analyst).action_cmc_run_quality_checks()
        return period.quality_result_ids.filtered(lambda result: result.code == "QC-05")

    def test_passed_without_transfers(self):
        self.assertRecordValues(self._qc05(), [{"state": "passed", "amount": 0.0, "message": PASSED}])

    def test_passed_with_balanced_transfers(self):
        self.assertRecordValues(self._qc05([-120.0, 120.0]), [{"state": "passed", "amount": 0.0, "message": PASSED}])

    def test_failed_says_how_much(self):
        result = self._qc05([-120.0, 100.0])
        self.assertRecordValues(result, [{"state": "blocking", "amount": 20.0}])
        self.assertIn("The internal transfers of October 2026 do not sum to zero: ", result.message)
        self.assertIn("20.00", result.message)
