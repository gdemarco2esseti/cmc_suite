"""Lot C1 «controlli di qualità» of cmc_account (FS-0110 §5.2, §7.2, §11, AC-07, AC-08, AC-12; DL-103, DL-105, DL-106).

CONTRACT (docs/decisioni.md DL-103, DL-105; names proposed by the lot C1 brief)
- cmc_account registers QC-01 (AC-15 difference, blocking, locked), QC-02 (queue over ``company.cmc_unclassified_threshold``,
  blocking: the tolerance of the check is NOT used), QC-03 (exclusions to approve, blocking), QC-07 (analytic lines with a
  forcing and no nature, warning), QC-15 (draft ``account.move`` dated in the period, warning), QC-16 (posted revenue lines
  without product, warning), extending ``cmc.quality.check._cmc_qc_definitions()``.
- ``cmc.control.period.action_cmc_run_quality_checks()`` writes ``quality_result_ids`` (``cmc.quality.check.result``: code,
  severity, state passed / warning / blocking, amount, count, message, res_model, domain; ``action_open_lines()``).
- Closing an Actual period evaluates the checks BEFORE the photograph: any blocking failure -> UserError «The period cannot
  be closed: {n} blocking check not passed ({list})» (§11). RN-033 and DL-063 are QC-01 and QC-02: one gate only.
- At the close the results are frozen: they cannot be written any more (UserError); ``check_summary`` sums them up. A
  reopened period computes them again.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import NOV, OCT, OCT_DAY, F201bCommon

NO_LIMIT = 1e9
OCT_23 = date(2026, 10, 23)
ACCOUNT_CODES = {"QC-01", "QC-02", "QC-03", "QC-06", "QC-07", "QC-15", "QC-16"}  # FS-0108 (lotto E7)


@tagged("post_install", "-at_install")
class TestF201iQualityChecks(F201bCommon):
    """FS-0110 §5.2: the checks of the period, their outcome and the close they block."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.acc_sales = cls.env["account.account"].with_company(cls.company).create(
            {"code": "70.01", "name": "Ricavi vendite", "account_type": "income"}
        )
        cls.outsider = new_test_user(
            cls.env, login="f2i_outsider", name="F2I Senza CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _check(self, code, company=None):
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(company or self.company)
        check = Check.search([("company_id", "=", (company or self.company).id), ("code", "=", code)])
        self.assertEqual(len(check), 1, "precondition: %s in the catalog" % code)
        return check

    def _run(self, period, user=None):
        period.with_user(user or self.analyst).action_cmc_run_quality_checks()
        return period

    @staticmethod
    def _result(period, code):
        return period.quality_result_ids.filtered(lambda result: result.code == code)

    def _qc_state(self, period, code):
        result = self._result(period, code)
        self.assertEqual(len(result), 1, "one result of %s" % code)
        return result.state, round(result.amount, 2)

    def _open(self, result):
        action = result.action_open_lines()
        self.assertEqual(action.get("res_model"), result.res_model, "the result opens its model")
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: what the domain selects is checked, whoever reads it
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    # ---- 1. catalog of cmc_account ---------------------------------------------------------------------------------

    def test_catalog_codes_and_default_severity(self):
        # FS-0110 §5.2 / DL-102 / DL-103: cmc_account brings QC-01, 02, 03 (blocking), 07, 15, 16 (warning); QC-01 locked
        self.env["cmc.quality.check"].sudo()._cmc_ensure_catalog(self.company)
        checks = self.env["cmc.quality.check"].sudo().search([("company_id", "=", self.company.id), ("code", "in", list(ACCOUNT_CODES))])
        self.assertEqual(
            {check.code: (check.severity, check.locked) for check in checks},
            {
                "QC-01": ("blocking", True), "QC-02": ("blocking", False), "QC-03": ("blocking", False),
                "QC-06": ("blocking", False),  # FS-0108 (lotto E7)
                "QC-07": ("warning", False), "QC-15": ("warning", False), "QC-16": ("warning", False),
            },
            "codes, default severity, locked",
        )
        self.assertIn("QC-06", self._codes(), "DL-102: QC-06 enters with the revenue routing")  # FS-0108 (lotto E7)

    def _codes(self):
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        return set(Check.search([("company_id", "=", self.company.id)]).mapped("code"))

    def test_ac12_qc01_cannot_become_warning(self):
        # FS-0110 AC-12 / §11: the Controller tries to make QC-01 a warning: «The check QC-01 is always blocking»
        check = self._check("QC-01")
        with self.assertRaisesRegex(ValidationError, "QC-01 is always blocking"):
            check.with_user(self.controller).write({"severity": "warning"})
            self.env.flush_all()
        self.assertEqual(check.severity, "blocking", "still blocking")

    # ---- 2. QC-01 ------------------------------------------------------------------------------------------------------

    def test_qc01_passes_when_classification_balances(self):
        # FS-0110 §11 «A = B + C + D + E + F + G»: a classified bill: QC-01 passed, difference 0.00
        self._bill(self.acc_consulting, 1000.00)
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-01"), ("passed", 0.00))

    def test_ac07_qc01_blocking_with_difference_and_link(self):
        # FS-0110 AC-07: classification «on request only», a bill of 640.00 posted after the last classification: QC-01
        # blocking, «... October 2026 ... 640.00», and the link opens the bill
        self.company.sudo().cmc_classify_on_post = False
        bill = self._bill(self.acc_consulting, 640.00)
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-01"), ("blocking", 640.00))
        result = self._result(period, "QC-01")
        self.assertIn("October 2026", result.message, "the month in the message")
        self.assertIn("640.00", result.message, "the difference in the message")
        self.assertIn(self._gl_lines(bill, self.acc_consulting), self._open(result), "the link opens the line of the bill")

    def test_qc01_blocks_the_close_before_the_photograph(self):
        # DL-105: RN-033 is QC-01: the close is refused with the §11 message naming QC-01, and no photograph is taken
        self.company.sudo().cmc_classify_on_post = False
        self._bill(self.acc_consulting, 640.00)
        period = self._period(OCT)
        with self.assertRaisesRegex(UserError, r"The period cannot be closed: 1 blocking check.*QC-01"):
            period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "open", "October stays open")
        self.assertFalse(
            self.env["cmc.gl.month.balance"].sudo().search([("company_id", "=", self.company.id), ("month", "=", OCT)]),
            "no photograph of a refused close",
        )

    # ---- 3. QC-02 ------------------------------------------------------------------------------------------------------

    def test_qc02_blocking_over_company_threshold(self):
        # FS-0110 §7.1 step 1: 1,500.00 in the queue over a threshold of 1,000.00: QC-02 blocking for 1,500.00
        self._bill(self.acc_other, 1500.00, day=OCT_23)
        self.company.sudo().cmc_unclassified_threshold = 1000.00
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-02"), ("blocking", 1500.00))

    def test_qc02_passes_under_company_threshold(self):
        # FS-0110 §6: the threshold of QC-02 comes from FS-0106: 1,500.00 under 2,000.00 passes
        self._bill(self.acc_other, 1500.00, day=OCT_23)
        self.company.sudo().cmc_unclassified_threshold = 2000.00
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-02")[0], "passed")

    def test_qc02_ignores_check_tolerance(self):
        # DL-105: on QC-02 the tolerance of the check is not used: a tolerance of 10,000.00 does not let 1,500.00 pass a
        # company threshold of 1,000.00
        self._bill(self.acc_other, 1500.00, day=OCT_23)
        self.company.sudo().cmc_unclassified_threshold = 1000.00
        self._check("QC-02").with_user(self.controller).write({"tolerance": 10000.00, "tolerance_type": "amount"})
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-02")[0], "blocking")

    def test_qc02_blocks_the_close_with_section_11_message(self):
        # FS-0110 §11 / DL-105: «The period cannot be closed: 1 blocking check not passed (QC-02 ...)»
        self._bill(self.acc_other, 1500.00, day=OCT_23)
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = 1000.00
        with self.assertRaisesRegex(UserError, r"The period cannot be closed: 1 blocking check.*QC-02"):
            period.with_user(self.controller).action_close()

    def test_qc02_opens_the_queue(self):
        # DL-106: the result opens the queue items of the month
        bill = self._bill(self.acc_other, 1500.00, day=OCT_23)
        self.company.sudo().cmc_unclassified_threshold = 1000.00
        period = self._run(self._period(OCT))
        self.assertEqual(self._open(self._result(period, "QC-02")), self._queue(bill), "the queue item of October")

    # ---- 4. QC-03 ------------------------------------------------------------------------------------------------------

    def test_qc03_exclusion_to_approve(self):
        # FS-0110 §5.2 QC-03: 75.01 excluded but not approved, 750.00 in October: QC-03 blocking for 750.00; approved: passed
        exclusion = self._map(self.acc_loss, reason="extraordinary", approve=False)
        self._bill(self.acc_loss, 750.00)
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-03"), ("blocking", 750.00))
        exclusion.with_user(self.controller).action_approve()
        self._run(period)
        self.assertEqual(self._qc_state(period, "QC-03"), ("passed", 0.00))

    # ---- 5. QC-07 ------------------------------------------------------------------------------------------------------

    def test_qc07_forcing_without_nature(self):
        # FS-0110 §5.2 QC-07: 66.99 is not mapped; its 1,500.00 forced on SG has no nature: QC-07 warning for 1,500.00,
        # and the result opens the forced line
        bill = self._bill(self.acc_other, 1500.00, day=OCT_23)
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-07"), ("passed", 0.00), "before the forcing")
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "item_id": self._queue(bill).id, "destination_id": self.sg.id, "reason": "Quota associativa di categoria",
        }).action_apply()
        self._run(period)
        self.assertEqual(self._qc_state(period, "QC-07"), ("warning", 1500.00))
        forced = self._suite(bill, self.acc_other)
        self.assertEqual(self._open(self._result(period, "QC-07")), forced, "the forced line without nature")

    # ---- 6. QC-15 ------------------------------------------------------------------------------------------------------

    def test_ac08_qc15_drafts_in_period(self):
        # FS-0110 AC-08: two vendor bills in draft dated October for 4,300.00: QC-15 warning, 2 documents, 4,300.00
        drafts = self._bill(self.acc_consulting, 2500.00, post=False) | self._bill(self.acc_consulting, 1800.00, post=False)
        self._bill(self.acc_consulting, 900.00, day=date(2026, 11, 3), post=False)
        period = self._run(self._period(OCT))
        result = self._result(period, "QC-15")
        self.assertRecordValues(result, [{"state": "warning", "count": 2, "amount": 4300.00}])
        self.assertIn("4,300.00", result.message, "the amount in the message")
        self.assertEqual(self._open(result), drafts, "the result opens the two drafts")

    def test_qc15_warning_does_not_block_the_close(self):
        # FS-0110 §7.1 step 4: warnings do not block: October closes with QC-15 in warning
        self._bill(self.acc_consulting, 2500.00, post=False)
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed")
        self.assertEqual(self._qc_state(period, "QC-15")[0], "warning", "the frozen warning")

    # ---- 7. QC-16 ------------------------------------------------------------------------------------------------------

    def test_qc16_revenue_without_product(self):
        # FS-0110 §5.2 QC-16: a revenue of 500.00 without product: warning for 500.00; a revenue with product passes
        self._entry([(self.acc_sales, -500.00, None)])
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-16"), ("warning", 500.00))

    def test_qc16_revenue_with_product_passes(self):
        move = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": OCT_DAY, "date": OCT_DAY,
            "journal_id": self.company_data["default_journal_sale"].id,
            "invoice_line_ids": [Command.create({
                "product_id": self.product_a.id, "quantity": 1.0, "price_unit": 500.00, "account_id": self.acc_sales.id,
                "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        period = self._run(self._period(OCT))
        self.assertEqual(self._qc_state(period, "QC-16")[0], "passed")

    # ---- 8. frozen results, reopen, summary ------------------------------------------------------------------------

    def test_results_frozen_at_close(self):
        # DL-105: at the close the results are frozen: written by hand -> UserError; a new draft does not change them
        self._bill(self.acc_consulting, 2500.00, post=False)
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        frozen = self._qc_state(period, "QC-15")
        with self.assertRaises(UserError):
            self._result(period, "QC-15").with_user(self.controller).write({"amount": 0.0})
            self.env.flush_all()
        self._bill(self.acc_consulting, 1000.00, post=False)
        try:
            self._run(period, user=self.controller)
        except UserError:
            pass  # refusing to recompute a closed period is as good as recomputing nothing
        self.assertEqual(self._qc_state(period, "QC-15"), frozen, "the results of a closed period do not move")

    def test_reopen_recomputes(self):
        # DL-105: a reopened period computes its results again
        self._bill(self.acc_consulting, 2500.00, post=False)
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        period.with_user(self.controller).action_reopen("F2I riapertura")
        self._bill(self.acc_consulting, 1000.00, post=False)
        self._run(period)
        self.assertEqual(self._qc_state(period, "QC-15"), ("warning", 3500.00), "recomputed after the reopen")

    def test_check_summary_from_frozen_results(self):
        # DL-105: check_summary is the summary of the frozen results: the warning QC-15 is in it
        self._bill(self.acc_consulting, 2500.00, post=False)
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period.with_user(self.controller).action_close()
        self.assertIn("QC-15", period.check_summary or "", "the summary names the warning")

    # ---- 9. roles ----------------------------------------------------------------------------------------------------

    def test_rights_analyst_runs_controller_configures(self):
        # FS-0110 §3: the Analyst runs the checks and reads the results; the Controller sets severity and tolerance; the
        # Analyst cannot; a user without CdG cannot run them
        period = self._run(self._period(OCT), user=self.analyst)
        self.assertTrue(period.with_user(self.analyst).quality_result_ids, "the Analyst reads the results")
        check = self._check("QC-15")
        check.with_user(self.controller).write({"severity": "blocking", "tolerance": 100.0})
        self.assertEqual(check.severity, "blocking", "the Controller configures")
        with self.assertRaises(AccessError):
            check.with_user(self.analyst).write({"severity": "warning"})
        with self.assertRaises(AccessError):
            self._period(NOV).with_user(self.outsider).action_cmc_run_quality_checks()

    def test_severity_raised_blocks_the_close(self):
        # FS-0110 §7.2 «Controllo con gravità cambiata» (AC-11 on a C1 check): QC-15 made blocking by the Controller
        # blocks the close of October with a draft in it
        self._bill(self.acc_consulting, 2500.00, post=False)
        self._check("QC-15").with_user(self.controller).write({"severity": "blocking"})
        period = self._period(OCT)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        with self.assertRaisesRegex(UserError, r"The period cannot be closed: 1 blocking check.*QC-15"):
            period.with_user(self.controller).action_close()
