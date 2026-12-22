"""Lot E4 in cmc_account: QC-04, QC-10, the operational anomalies and the merge of the H rows (FS-0110 §5.1 row H, §5.2,
§7.2; FS-0108 US-05; AD-201, AD-202).

Contract: docs/plans/2026-12-21-lotto-E4-contract.md.
- QC-04 «Difference C - H within the tolerance» and QC-10 «Anomalies of the operational sources» are registered by
  cmc_account (warning, not locked; QC-04 tolerance 1.0 ``percent`` of H). QC-04 reads C and H as the statement does.
- ``cmc.operational.anomaly`` (cmc_account): the shared store of the bridges' anomalies; QC-10 counts the active ones of
  the month. The bridges write them in sudo (cmc_stock: zero cost, missing centre; E5: work centres): here they are
  created by hand because their producers live in modules cmc_account does not depend on.
- AD-201: the contributions that share the code H are merged into one row, amounts summed, domains OR-ed.

The stock consumptions themselves are tested in cmc_stock (test_e4_*).
"""

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import NOV_DAY, OCT, OCT_DAY, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestE4QcStatement(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.outsider = new_test_user(
            cls.env, login="e4a_outsider", name="E4 Senza CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self._map(self.acc_materials, reason="replaced")

    # ---- helpers ------------------------------------------------------------------------------------------------------

    def _catalog(self):
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        return Check.search([("company_id", "=", self.company.id)])

    def _checks(self, month=OCT):
        period = self._period(month)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        return period

    @staticmethod
    def _result(period, code):
        return period.quality_result_ids.filtered(lambda result: result.code == code)

    def _statement(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": OCT, "date_to": OCT_END}
        )
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _rows(statement, code):
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def _open(self, record):
        action = record.action_open_lines()
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: what the domain selects is checked, whoever reads it
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    def _anomaly(self, day=OCT_DAY, amount=0.0, company=None, kind="zero_cost", **vals):
        # producer outside cmc_account (cmc_stock / cmc_mrp): written as the bridges write them, in sudo
        return self.env["cmc.operational.anomaly"].sudo().create({
            "company_id": (company or self.company).id, "date": day, "kind": kind, "amount": amount,
            "name": "E4 anomaly %s" % amount, **vals,
        })

    # ---- 1. catalog -----------------------------------------------------------------------------------------------------

    def test_catalog_qc04_qc10(self):
        """FS-0110 §5.2 / §6 / AD-202: QC-04 warning with tolerance 1 % of the consumptions; QC-10 warning; neither locked."""
        checks = self._catalog().filtered(lambda check: check.code in ("QC-04", "QC-10"))
        self.assertRecordValues(checks.sorted("code"), [
            {"code": "QC-04", "severity": "warning", "locked": False, "tolerance": 1.0, "tolerance_type": "percent"},
            {"code": "QC-10", "severity": "warning", "locked": False, "tolerance": 0.0, "tolerance_type": "amount"},
        ])

    # ---- 2. QC-04 -----------------------------------------------------------------------------------------------------

    def test_qc04_replaced_purchases_without_consumptions_warn(self):
        """FS-0110 §7.2: 20,000.00 of purchases replaced by the operational sources and no consumption: I = +20,000.00, QC-04
        warning «Difference of 20,000.00 between purchases + inventory change and consumptions: ...»."""
        self._bill(self.acc_materials, 20000.00)
        result = self._result(self._checks(), "QC-04")
        self.assertRecordValues(result, [{"state": "warning", "amount": 20000.00}])
        self.assertRegex(result.message, r"Difference of .*20,000\.00.* between purchases \+ inventory change and consumptions")

    def test_qc04_nothing_replaced_passes(self):
        """FS-0110 QC-04: no replaced cost and no consumption: passed, 0.00, no message."""
        result = self._result(self._checks(), "QC-04")
        self.assertRecordValues(result, [{"state": "passed", "amount": 0.00, "message": False}])

    def test_qc04_reads_the_merged_h(self):
        """AD-202: QC-04 subtracts the H of every bridge: C 1,000.00 and two H contributions of 400.00 and 500.00 give 100.00."""
        self._bill(self.acc_materials, 1000.00)
        lines = self._operational_lines(400.00, 500.00)
        with self._contributions(lines):
            result = self._result(self._checks(), "QC-04")
        self.assertEqual(round(result.amount, 2), 100.00)

    # ---- 3. H merge (AD-201) --------------------------------------------------------------------------------------------

    def _operational_lines(self, *amounts):
        # stands for the lines of two bridges: analytic lines without general account (the bridges are tested apart)
        return self.env["account.analytic.line"].create([
            {"name": "E4 op %s" % amount, "account_id": self.mon.id, "amount": -amount, "date": OCT_DAY,
             "company_id": self.company.id, "cmc_behavior": "variable"}
            for amount in amounts
        ])

    def _contributions(self, lines):
        Statement = type(self.env["cmc.coge.statement"])
        original = Statement._cmc_statement_contributions

        def contributions(statement, company, date_from, date_to):
            return [
                *original(statement, company, date_from, date_to),
                *[
                    {"code": "H", "sequence": 80, "name": "Consumptions from operational sources", "amount": -line.amount,
                     "res_model": "account.analytic.line", "domain": Domain("id", "=", line.id)}
                    for line in lines
                ],
            ]

        return patch.object(Statement, "_cmc_statement_contributions", contributions)

    def test_ad201_h_contributions_merged_into_one_row(self):
        """AD-201: two bridges contribute H (400.00 and 500.00): the statement shows one row H of 900.00 that opens both lines;
        OTHER does not hold them; I = C - H."""
        self._bill(self.acc_materials, 1000.00)
        lines = self._operational_lines(400.00, 500.00)
        with self._contributions(lines):
            statement = self._statement()
        rows = self._rows(statement, "H")
        self.assertEqual(len(rows), 1, "one row H")
        self.assertAlmostEqual(rows.amount, 900.00, 2)
        self.assertEqual(self._open(rows), lines)
        self.assertFalse(self._open(self._rows(statement, "OTHER")) & lines)
        self.assertAlmostEqual(self._rows(statement, "I").amount, 100.00, 2)

    # ---- 4. QC-10 and the anomalies ---------------------------------------------------------------------------------

    def test_qc10_counts_the_anomalies_of_the_month(self):
        """FS-0110 QC-10 «count, amount»: two anomalies of October (0.00 and 135.00) -> warning, count 2, amount 135.00; the
        anomaly of November, the archived one and the one of another company are not counted; the result opens the two."""
        october = self._anomaly() | self._anomaly(amount=135.00, kind="missing_center")
        self._anomaly(day=NOV_DAY)
        self._anomaly(amount=7.0).active = False
        other = self.setup_other_company(name="E4 Altra")["company"]
        self._anomaly(company=other)
        result = self._result(self._checks(), "QC-10")
        self.assertRecordValues(result, [{"state": "warning", "count": 2, "amount": 135.00}])
        self.assertRegex(result.message, r"^2 anomal")
        self.assertEqual(self._open(result), october)

    def test_qc10_passes_without_anomalies(self):
        """FS-0110 QC-10: no anomaly in the month: passed."""
        self.assertRecordValues(self._result(self._checks(), "QC-10"), [{"state": "passed", "count": 0}])

    def test_rights_analyst_works_the_anomalies(self):
        """FS-0108 §3 «the Analyst works the anomalies»: he reads them and archives one as solved; QC-10 no longer counts it."""
        anomaly = self._anomaly()
        mine = self.env["cmc.operational.anomaly"].with_user(self.analyst).search([("id", "=", anomaly.id)])
        self.assertEqual(mine, anomaly)
        mine.active = False
        self.assertRecordValues(self._result(self._checks(), "QC-10"), [{"state": "passed", "count": 0}])

    def test_rights_outsider_cannot_read_anomalies(self):
        """FS-0108 §3: a user without CdG groups does not see the anomalies."""
        self._anomaly()
        with self.assertRaises(AccessError):
            self.env["cmc.operational.anomaly"].with_user(self.outsider).search([])

    def test_rights_anomalies_isolated_by_company(self):
        """ADR NFR multi-company: an Analyst of Alfa does not read the anomalies of another company."""
        other = self.setup_other_company(name="E4 Terza")["company"]
        foreign = self._anomaly(company=other)
        self.assertFalse(self.env["cmc.operational.anomaly"].with_user(self.analyst).search([("id", "=", foreign.id)]))
