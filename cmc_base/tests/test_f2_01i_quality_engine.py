"""Lot C1 «motore dei controlli di qualità» in cmc_base (FS-0110 §5.2, §11, AC-11, AC-12; DL-103, DL-105).

CONTRACT (docs/decisioni.md DL-103, DL-105; names proposed by the lot C1 brief)
- ``cmc.quality.check``: company_id, code (unique per company), name, severity ('blocking' / 'warning'), locked (computed from
  the definitions), tolerance, tolerance_type ('amount' / 'percent'), active, sequence.
  ``_cmc_qc_definitions()`` = the registry, extended with ``super()`` by the module that owns the data;
  ``_cmc_ensure_catalog(company)`` creates the missing records from the definitions (idempotent, per company); a record whose
  code has no definition is ignored. ``_cmc_evaluate(period)`` calls ``_cmc_qc_<code lower>(period)`` -> {failed, amount,
  count, message, res_model, domain}. Locked => severity stays 'blocking', else ValidationError «The check {code} is always
  blocking» (AC-12; QC-01, QC-05, QC-13 locked).
- ``cmc.quality.check.result``: period_id, company_id, check_id, code, severity, state ('passed' / 'warning' / 'blocking'),
  amount, count, message, res_model, domain, evaluated_on; ``action_open_lines()``.
- ``cmc.control.period``: ``quality_result_ids``, ``action_cmc_run_quality_checks()``; closing an Actual period evaluates the
  checks first and refuses with «The period cannot be closed: {n} blocking check not passed ({list})». A period of a plan
  version (Budget) is not evaluated.
- cmc_base registers QC-11 (capacity_actual > capacity_practical, warning), QC-12 (typed centers without a capacity analysis
  covering the month, warning), QC-13 (analytic lines of the period on archived centers or on centers with sub-centers,
  blocking, locked).
"""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

from .f2_01_common import OCT, OCT_DAY, F201Mixin

OCT_END = date(2026, 10, 31)
BASE_CODES = {"QC-11", "QC-12", "QC-13"}


@tagged("post_install", "-at_install")
class TestF201iQualityEngine(F201Mixin, TransactionCase):
    """DL-103: the engine of the checks, its per-company catalog and the checks of cmc_base."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("QCE")
        cls.other_company = cls.env["res.company"].create({"name": "F201 QCE other", "currency_id": cls.company.currency_id.id})

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _catalog(self, company=None):
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(company or self.company)
        return Check.search([("company_id", "=", (company or self.company).id)])

    def _check(self, code, company=None):
        check = self._catalog(company).filtered(lambda c: c.code == code)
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
        return result.state, round(result.count, 2)

    def _capacity(self, center, practical=160.0, actual=150.0, date_from=OCT, date_to=OCT_END):
        return self.env["cmc.capacity.analysis"].create({
            "company_id": self.company.id, "center_id": center.id, "date_from": date_from, "date_to": date_to,
            "capacity_practical": practical, "capacity_actual": actual,
        })

    def _center(self, name, **vals):
        return self.env["account.analytic.account"].create(
            {"name": "F201 QCE %s" % name, "plan_id": self.plan.id, "company_id": self.company.id, **vals}
        )

    # ---- 1. registry and catalog -------------------------------------------------------------------------------------

    def test_registry_holds_the_base_checks(self):
        # DL-103: cmc_base registers QC-11, QC-12, QC-13 in the registry of the code
        definitions = self.env["cmc.quality.check"]._cmc_qc_definitions()
        codes = set(definitions) if isinstance(definitions, dict) else {d["code"] for d in definitions}
        self.assertLessEqual(BASE_CODES, codes, "the checks of cmc_base are registered")

    def test_catalog_created_per_company_idempotent(self):
        # DL-103: the catalog is per company and created when needed; a second call creates nothing
        first = self._catalog()
        self.assertLessEqual(BASE_CODES, set(first.mapped("code")), "the base checks are in the catalog")
        self.assertEqual(len(first), len(set(first.mapped("code"))), "one record per code")
        self.assertEqual(self._catalog(), first, "idempotent")
        other = self._catalog(self.other_company)
        self.assertFalse(first & other, "the other company has its own records")
        self.assertEqual(set(other.mapped("code")), set(first.mapped("code")), "with the same codes")

    def test_default_severity_and_locked(self):
        # FS-0110 §5.2: QC-11 and QC-12 warning, QC-13 blocking and locked
        checks = self._catalog().filtered(lambda c: c.code in BASE_CODES)
        self.assertEqual(
            {c.code: (c.severity, c.locked) for c in checks},
            {"QC-11": ("warning", False), "QC-12": ("warning", False), "QC-13": ("blocking", True)},
        )

    def test_code_unique_per_company(self):
        # DL-103: one code per company
        self._catalog()
        with mute_logger("odoo.sql_db"), self.assertRaises(Exception), self.env.cr.savepoint():
            self.env["cmc.quality.check"].sudo().create({"company_id": self.company.id, "code": "QC-11", "name": "dup", "severity": "warning"})
            self.env.flush_all()

    def test_unknown_code_ignored(self):
        # DL-103 «Un codice senza definizione si ignora»: a record whose module is gone gives no result and no error
        self._catalog()
        # a code with no definition: what a catalog keeps after its module is uninstalled (written by hand on purpose)
        self.env["cmc.quality.check"].sudo().create(
            {"company_id": self.company.id, "code": "QC-99", "name": "F201 orphan", "severity": "blocking"}
        )
        period = self._run(self._f201_period(OCT))
        self.assertFalse(self._result(period, "QC-99"), "no result for an unknown code")
        self.assertTrue(self._result(period, "QC-13"), "the others are evaluated")

    # ---- 2. locked (AC-12) and severity (AC-11) --------------------------------------------------------------------

    def test_ac12_locked_check_stays_blocking(self):
        # FS-0110 AC-12 / §11: «The check QC-13 is always blocking»
        check = self._check("QC-13")
        with self.assertRaisesRegex(ValidationError, "QC-13 is always blocking"):
            check.with_user(self.manager).write({"severity": "warning"})
            self.env.flush_all()

    def test_ac11_warning_made_blocking_blocks_close(self):
        # FS-0110 AC-11 (on a C1 check): the Controller makes QC-11 blocking; capacity over the practical one blocks the close
        center = self._center("OVER", cmc_center_type="intermediate")
        self._capacity(center, practical=160.0, actual=180.0)
        self._check("QC-11").with_user(self.manager).write({"severity": "blocking"})
        period = self._f201_period(OCT)
        with self.assertRaisesRegex(UserError, r"The period cannot be closed: 1 blocking check.*QC-11"):
            period.with_user(self.manager).action_close()
        self.assertEqual(period.state, "open")

    def test_severity_configured_by_controller_only(self):
        # FS-0110 §3: the Controller sets severity and tolerance; the Analyst cannot
        check = self._check("QC-12")
        check.with_user(self.manager).write({"severity": "blocking", "tolerance": 2.0, "tolerance_type": "amount"})
        self.assertEqual(check.severity, "blocking")
        with self.assertRaises(AccessError):
            check.with_user(self.analyst).write({"severity": "warning"})

    def test_severity_per_company(self):
        # DL-103: the severity belongs to the company: QC-12 blocking here stays a warning in the other company
        self._check("QC-12").with_user(self.manager).write({"severity": "blocking"})
        self.assertEqual(self._check("QC-12", self.other_company).severity, "warning")

    # ---- 3. QC-11 ------------------------------------------------------------------------------------------------------

    def test_qc11_actual_over_practical(self):
        # FS-0110 §5.2 QC-11: one capacity analysis of October with actual 180 > practical 160: warning, count 1; it opens it
        center = self._center("OVER", cmc_center_type="intermediate")
        over = self._capacity(center, practical=160.0, actual=180.0)
        self._capacity(self.center, practical=160.0, actual=150.0)
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._qc_state(period, "QC-11"), ("warning", 1))
        result = self._result(period, "QC-11")
        action = result.action_open_lines()
        self.assertEqual(action["res_model"], "cmc.capacity.analysis")
        self.assertEqual(self.env["cmc.capacity.analysis"].search(action["domain"]), over, "it opens the analysis over capacity")

    def test_qc11_passes(self):
        self._capacity(self.center, practical=160.0, actual=150.0)
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._qc_state(period, "QC-11")[0], "passed")

    # ---- 4. QC-12 ------------------------------------------------------------------------------------------------------

    def test_qc12_typed_centers_without_capacity(self):
        # FS-0110 §5.2 QC-12: an intermediate center and the final MON without any capacity analysis of October: warning, 2
        self._center("PROD", cmc_center_type="intermediate")
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._qc_state(period, "QC-12"), ("warning", 2))

    def test_qc12_passes_when_every_center_is_covered(self):
        # QC-12: an analysis of the whole year covers October; a center without type (a job) is not required
        production = self._center("PROD", cmc_center_type="intermediate")
        self._center("JOB")
        self._capacity(production, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))
        self._capacity(self.center)
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._qc_state(period, "QC-12")[0], "passed")

    def test_qc12_analysis_of_another_month_does_not_cover(self):
        self._capacity(self.center, date_from=date(2026, 9, 1), date_to=date(2026, 9, 30))
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._qc_state(period, "QC-12"), ("warning", 1))

    # ---- 5. QC-13 ------------------------------------------------------------------------------------------------------

    def test_qc13_line_on_archived_center_blocks(self):
        # FS-0110 §5.2 QC-13: 300.00 in October on a center archived since: blocking, amount 300.00; the close is refused
        closed = self._center("CLOSED", cmc_center_type="final")
        line = self._f201_cost(300.0, OCT_DAY, center=closed)
        closed.active = False
        period = self._run(self._f201_period(OCT))
        result = self._result(period, "QC-13")
        self.assertRecordValues(result, [{"state": "blocking", "amount": 300.0}])
        action = result.action_open_lines()
        self.assertIn(line, self.env[action["res_model"]].sudo().with_context(active_test=False).search(action["domain"]))
        with self.assertRaisesRegex(UserError, r"The period cannot be closed: 1 blocking check.*QC-13"):
            period.with_user(self.manager).action_close()

    def test_qc13_line_on_grouping_center(self):
        # QC-13: 200.00 on a center that has sub-centers: blocking, 200.00
        parent = self._center("GROUP", cmc_center_type="final")
        self._center("CHILD", cmc_center_type="final", cmc_parent_id=parent.id)
        self._f201_cost(200.0, OCT_DAY, center=parent)
        period = self._run(self._f201_period(OCT))
        self.assertRecordValues(self._result(period, "QC-13"), [{"state": "blocking", "amount": 200.0}])

    def test_qc13_passes_on_leaf_centers(self):
        self._f201_cost(200.0, OCT_DAY)
        period = self._run(self._f201_period(OCT))
        self.assertEqual(self._result(period, "QC-13").state, "passed")

    # ---- 6. Actual only, close, rights -------------------------------------------------------------------------------

    def test_budget_period_not_evaluated(self):
        # DL-105: only the Actual is evaluated: a Budget period closes despite a QC-13 failure, and has no results
        closed = self._center("CLOSED", cmc_center_type="final")
        self._f201_cost(300.0, OCT_DAY, center=closed)
        closed.active = False
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 QCE Budget", "company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        period = self._f201_close(OCT, version=version)
        self.assertEqual(period.state, "closed")
        self.assertFalse(period.quality_result_ids, "no result on a plan version")

    def test_close_freezes_results_and_summary(self):
        # DL-105: the close of a clean month stores the results (warnings included) and check_summary sums them up
        period = self._f201_close(OCT)
        self.assertEqual(period.state, "closed")
        self.assertTrue(self._result(period, "QC-12"), "the results are stored at the close")
        self.assertEqual(self._result(period, "QC-12").state, "warning", "MON has no capacity: warning")
        self.assertIn("QC-12", period.check_summary or "", "check_summary names the warning")

    def test_outsider_cannot_run(self):
        # FS-0110 §3: running the checks is CdG work
        outsider = self.env["res.users"].create({
            "name": "F201 QCE outsider", "login": "f201_qce_outsider", "company_id": self.company.id,
            "company_ids": [(6, 0, self.company.ids)], "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        with self.assertRaises(AccessError):
            self._f201_period(OCT).with_user(outsider).action_cmc_run_quality_checks()
