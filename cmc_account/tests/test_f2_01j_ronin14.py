"""Lot C1, ronin round 14: RN-037 (locked checks cannot be neutralised) and RN-038 (an excluded revenue is un-flagged).

CONTRACT (docs/decisioni.md DL-103, DL-105, DL-107; DL-110 to be written)
- RN-037 / DL-110: a locked check (QC-01, QC-05, QC-13) is always evaluated and always blocking. Writing ``active=False`` or a
  non-zero ``tolerance`` on it -> UserError naming the code (ValidationError is a UserError). ``_cmc_evaluate`` includes the
  locked checks even when archived, and ignores their tolerance. A non-locked check can still be archived and toleranced.
- RN-038: the reclassification path (``cmc.reclassify.wizard`` -> ``_cmc_reclassify_apply``) also brings the analytic lines of
  revenue back in line with the mapping of their date: an exclusion archived or turned into a nature un-flags them
  (``cmc_excluded=False``) and the revenue counts in row G of the statement. A closed month is never touched (I1).
"""

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .f2_01b_common import NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END, F201bCommon

NO_LIMIT = 1e9
HUGE = 1e12
# fixed statements, no SQL built from strings: what a bypass leaves in the table
BYPASS_SQL = {
    "active": "UPDATE cmc_quality_check SET active = %s WHERE id = %s",
    "tolerance": "UPDATE cmc_quality_check SET tolerance = %s WHERE id = %s",
}
LOCKED_CODES = ("QC-01", "QC-13")


@tagged("post_install", "-at_install")
class TestF201jRonin14(F201bCommon):
    """RN-037 and RN-038: what a Controller can do to the checks and to the exclusions, and what the engine makes of it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.acc_sales = Account.create({"code": "70.01", "name": "Ricavi vendite", "account_type": "income"})
        cls.acc_gain = Account.create({"code": "79.01", "name": "Plusvalenze", "account_type": "income_other"})
        cls.n_ric = cls.env["cmc.cost.element"].create({"name": "Ricavi diversi", "code": "N.RIC.01", "company_id": cls.company.id})

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self.consulting_map = self._map(self.acc_consulting, self.n_con)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _check(self, code):
        Check = self.env["cmc.quality.check"].sudo().with_context(active_test=False)
        Check._cmc_ensure_catalog(self.company)
        check = Check.search([("company_id", "=", self.company.id), ("code", "=", code)])
        self.assertEqual(len(check), 1, "precondition: %s in the catalog" % code)
        return check

    def _sql(self, check, column, value):
        """What a bypass leaves in the table (SQL, a sudo script, an import): written by hand on purpose."""
        self.env.flush_all()
        self.env.cr.execute(BYPASS_SQL[column], (value, check.id))
        self.env.invalidate_all()

    def _qc(self, period, code):
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == code)
        self.assertEqual(len(result), 1, "one result of %s" % code)
        return result.state, round(result.amount, 2)

    def _difference_640(self):
        """AC-07: classification on request only, a bill of 640.00 never classified: QC-01 has a difference of 640.00."""
        self.company.sudo().cmc_classify_on_post = False
        return self._bill(self.acc_consulting, 640.00)

    def _photograph(self, month=OCT):
        return self.env["cmc.gl.month.balance"].sudo().search([("company_id", "=", self.company.id), ("month", "=", month)])

    def _sale(self, account, amount, day=OCT_DAY, distribution=True):
        line = {"name": "F2J %s" % account.code, "quantity": 1.0, "price_unit": amount, "account_id": account.id, "tax_ids": [Command.clear()]}
        if distribution:
            line["analytic_distribution"] = {str(self.com.id): 100.0}
        move = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": self.company_data["default_journal_sale"].id, "invoice_line_ids": [Command.create(line)],
        })
        move.action_post()
        return move

    def _revenue_lines(self, move):
        lines = self._analytic(move, self.acc_gain).filtered(lambda line: line.cmc_origin in ("distribution", "excluded"))
        self.assertTrue(lines, "precondition: the revenue has its analytic line")
        return lines

    def _excluded_gain(self, day=OCT_DAY, amount=1000.00):
        """DL-107: 79.01 excluded (extraordinary, approved) and its invoice distributed on COM: the analytic line is flagged out."""
        mapping = self._map(self.acc_gain, reason="extraordinary")
        move = self._sale(self.acc_gain, amount, day=day)
        self.assertEqual(set(self._revenue_lines(move).mapped("cmc_excluded")), {True}, "precondition DL-107: flagged out")
        return mapping, move

    def _reclassify(self, month=OCT):
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": month})
        wizard.action_preview()
        wizard.action_apply()

    def _revenue_rows(self, month=OCT):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": month, "date_to": month_end(month)}
        )
        statement._cmc_compute_lines()
        rows = {}
        for code in ("A", "B", "G", "CTRL"):
            lines = statement.line_ids.filtered(lambda line, code=code: line.section == "revenue" and line.code == code)
            rows[code] = round(sum(lines.mapped("amount")), 2)
        return rows

    # ---- RN-037: a locked check cannot be switched off --------------------------------------------------------------

    def test_rn037_controller_cannot_archive_a_locked_check(self):
        # RN-037 / DL-110: the Controller archives QC-01 or QC-13 -> refused, naming the check; the check stays active
        for code in LOCKED_CODES:
            with self.subTest(code=code):
                check = self._check(code)
                with self.assertRaisesRegex(UserError, code):
                    check.with_user(self.controller).write({"active": False})
                    self.env.flush_all()
                self.assertTrue(check.active, "%s still active" % code)

    def test_rn037_controller_cannot_set_tolerance_on_a_locked_check(self):
        # RN-037 / DL-110: a tolerance of 1e12 on QC-01 / QC-13 would let any difference through -> refused; 0 is accepted
        for code in LOCKED_CODES:
            with self.subTest(code=code):
                check = self._check(code)
                with self.assertRaisesRegex(UserError, code):
                    check.with_user(self.controller).write({"tolerance": HUGE})
                    self.env.flush_all()
                self.assertEqual(check.tolerance, 0.0, "%s tolerance unchanged" % code)
                check.with_user(self.controller).write({"tolerance": 0.0})

    def test_rn037_archived_locked_check_still_blocks_the_close(self):
        # RN-037 / DL-110: QC-01 archived behind the ORM's back is still evaluated: blocking 640.00, and October cannot close
        self._difference_640()
        self._sql(self._check("QC-01"), "active", False)
        period = self._period(OCT)
        self.assertEqual(self._qc(period, "QC-01"), ("blocking", 640.00), "an archived locked check is evaluated")
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        with self.assertRaisesRegex(UserError, "QC-01"):
            period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "open", "October stays open")
        self.assertFalse(self._photograph(), "no photograph with an AC-15 difference")

    def test_rn037_tolerance_forced_on_locked_check_is_ignored(self):
        # RN-037 / DL-110: a tolerance of 1e12 forced in the table on QC-01 is ignored: 640.00 is still blocking
        self._difference_640()
        self._sql(self._check("QC-01"), "tolerance", HUGE)
        self.assertEqual(self._qc(self._period(OCT), "QC-01"), ("blocking", 640.00))

    def test_rn037_unlocked_warning_check_can_be_archived_and_toleranced(self):
        # RN-037 regression guard: QC-15 is not locked: the Controller sets its tolerance and archives it; no result follows
        check = self._check("QC-15")
        check.with_user(self.controller).write({"tolerance": 50.0})
        self.assertEqual(check.tolerance, 50.0)
        check.with_user(self.controller).write({"active": False})
        self.assertFalse(check.active)
        self._bill(self.acc_consulting, 2500.00, post=False)
        period = self._period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        self.assertFalse(period.quality_result_ids.filtered(lambda r: r.code == "QC-15"), "an archived unlocked check is not evaluated")

    # ---- RN-038: an excluded revenue comes back -------------------------------------------------------------------

    def test_rn038_archived_exclusion_unflags_revenue(self):
        # RN-038: the Controller archives the exclusion of 79.01 and reclassifies October: the 1,000.00 is classified (G), not B
        mapping, move = self._excluded_gain()
        mapping.with_user(self.controller).write({"active": False})
        self._reclassify(OCT)
        self.assertEqual(set(self._revenue_lines(move).mapped("cmc_excluded")), {False}, "un-flagged")
        self.assertEqual(self._revenue_rows(OCT), {"A": 1000.00, "B": 0.00, "G": 1000.00, "CTRL": 0.00}, "counted in G")

    def test_rn038_exclusion_turned_into_nature_unflags_revenue(self):
        # RN-038: the exclusion of 79.01 becomes a mapping on a nature: after the reclassification the revenue is in G
        mapping, move = self._excluded_gain()
        mapping.with_user(self.controller).write({"outcome": "mapped", "element_id": self.n_ric.id, "exclusion_reason": False})
        self._reclassify(OCT)
        self.assertEqual(set(self._revenue_lines(move).mapped("cmc_excluded")), {False}, "un-flagged")
        self.assertEqual(self._revenue_rows(OCT), {"A": 1000.00, "B": 0.00, "G": 1000.00, "CTRL": 0.00}, "counted in G")

    def test_rn038_last_mapping_archived_unflags_revenue(self):
        # RN-038: the exclusion was the company's last active mapping besides 63.10; with both archived the engine counter
        # drops to 0, and the flag must still go (a guard on the mapping counter must not skip the un-flagging)
        mapping, move = self._excluded_gain()
        (mapping | self.consulting_map).with_user(self.controller).write({"active": False})
        self._reclassify(OCT)
        self.assertEqual(set(self._revenue_lines(move).mapped("cmc_excluded")), {False}, "un-flagged with no mapping left")

    def test_rn038_closed_month_revenue_untouched(self):
        # RN-038 / I1: October closed with its revenue excluded; the exclusion ends on 31/10; reclassifying November un-flags
        # the November revenue, and a reclassification over October..November leaves the closed October line flagged
        mapping, october = self._excluded_gain(day=OCT_DAY)
        november = self._sale(self.acc_gain, 300.00, day=NOV_DAY)
        self.assertEqual(set(self._revenue_lines(november).mapped("cmc_excluded")), {True}, "precondition: November flagged")
        self._close(OCT, threshold=NO_LIMIT)
        before = self._revenue_rows(OCT)
        mapping.with_user(self.controller).write({"date_to": OCT_END})
        self._reclassify(NOV)
        self.env["account.move.line"].sudo()._cmc_reclassify_apply(self.company, OCT, NOV_END)
        self.assertEqual(set(self._revenue_lines(november).mapped("cmc_excluded")), {False}, "November un-flagged")
        self.assertEqual(set(self._revenue_lines(october).mapped("cmc_excluded")), {True}, "I1: closed October untouched")
        self.assertEqual(self._revenue_rows(OCT), before, "I1: the revenue rows of closed October do not move")
        self.assertEqual(self._revenue_rows(NOV)["G"], 300.00, "November revenue in G")

