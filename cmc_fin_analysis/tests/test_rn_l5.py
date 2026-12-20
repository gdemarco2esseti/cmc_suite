"""RN-003 L5 (ronin, E8 / FS-0810 §5.1): a disposal that is not typed in must not leave the OIC 10 check green.

Today a missing ``disposal_nbv`` / ``disposal_proceeds`` reads 0 and A + B does not depend on them, so ``oic_check``
stays 0 and ``compute_warning`` stays empty: on Beta (FS-0810 AC-04) A = 226.000 instead of 216.000 and
B = -250.000 instead of -240.000, with nothing on screen. Decided with the user 17/12/2026 ("tutte e tre"): a
NON-blocking finding in ``compute_warning`` (built by ``_fin_warnings``).

CONTRACT (binding for the developer)
R1 (rule of the orchestrator) - for every year of the run that has a previous year in the run: when
   (op_assets_nc - prev_op_assets_nc) + depreciation < 0 (the net operating fixed assets fall by more than the
   depreciation: only a disposal or a write-down does that) and no disposal is typed for the year
   (``disposal_nbv`` and ``disposal_proceeds`` both missing or 0) -> one line in ``compute_warning`` that names
   the year and the input codes ``disposal_nbv`` / ``disposal_proceeds``. The computation completes.
   Proposed English source: "%(year)s: the operating non-current assets fall by %(fall)s more than the
   depreciation, but no disposal is entered (disposal_nbv, disposal_proceeds): the OIC 10 cash flow may be wrong."
R2 (PROPOSED by the test writer, see the report: R1 alone does NOT catch Beta) - Beta's balance sheet is
   compatible with "no disposal": fixed assets 980.000 -> 1.070.000, depreciation 160.000, so
   (op_assets_nc - prev) + depreciation = +250.000 > 0 and R1 is silent. What reveals the missing 20.000 is the
   investments of the year (FS-0810 §5.1 / US-05: «investimenti, cessioni, utilizzi dei fondi, dividendi»,
   Beta 270.000), typed as a ``cmc.fin.input`` with the new shipped code ``investments`` (added to
   ``SHIPPED_INPUTS``, read only by this check, no formula changes). When ``investments`` is typed for a year:
   investments - disposal_nbv must equal (op_assets_nc - prev_op_assets_nc) + depreciation (rounding of the
   company currency); otherwise one line in ``compute_warning`` naming the year, the code ``disposal_nbv`` and
   the difference. Beta without the disposal: 270.000 - 0 vs 250.000 -> difference 20.000 -> warning; with the
   disposal: 270.000 - 20.000 = 250.000 -> no warning.

The messages are checked on input codes and the year (never translated), computed with lang en_US.

Fixture: Beta S.r.l. of test_acc_fs0810 (company B, history import, explicit mapping rules), four year pairs:
  2025/2026 Beta, NO disposal typed (the RN-003 case): A 226.000, B -250.000, check 0 (today, wrong but balanced);
  2023/2024 Beta, disposal 20.000 / 30.000 typed: A 216.000, B -240.000 (AC-04);
  2019/2020 "drop": tangible N 700.000 instead of 1.000.000 (cash 426.000 to balance): op_assets_nc 980.000 ->
    770.000, -210.000 + depreciation 160.000 = -50.000 < 0, no disposal typed -> R1 warning;
  2017/2018 same "drop" with a disposal nbv 50.000 / proceeds 60.000 typed -> no R1 warning.
"""

from odoo import Command
from odoo.tests import tagged

from .common import FinAnalysisCommon
from .test_acc_fs0810 import BETA_ACCOUNTS, BS_N, BS_PREV, PL_N, PL_PREV

MISSING = (2025, 2026)
TYPED = (2023, 2024)
DROP = (2019, 2020)
DROP_TYPED = (2017, 2018)
BS_N_DROP = {**BS_N, "BTMAT": 700000, "BTBNK": 426000}
SCHEMES = ("scheme_bs_functional", "scheme_pl_value_added", "scheme_cf_functional", "scheme_cf_oic10")


@tagged("post_install", "-at_install")
class TestRnL5MissingDisposal(FinAnalysisCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company_b
        Account = cls.env["account.account"].with_company(company)
        beta = {
            code: Account.create({"code": code, "name": name, "account_type": account_type, "company_ids": [Command.set(company.ids)]})
            for code, (name, account_type, _scheme, _line) in BETA_ACCOUNTS.items()
        }
        cls.env["cmc.fin.mapping.rule"].create([{
            "scheme_id": cls.schemes[scheme].id, "company_id": company.id, "sequence": 1,
            "account_id": beta[code].id, "line_id": cls._line(cls.schemes[scheme], line).id,
        } for code, (_name, _type, scheme, line) in BETA_ACCOUNTS.items()])
        rows = []
        for (prev, year), bs_n in ((MISSING, BS_N), (TYPED, BS_N), (DROP, BS_N_DROP), (DROP_TYPED, BS_N_DROP)):
            for y, balances in ((prev, BS_PREV | PL_PREV), (year, bs_n | PL_N)):
                assert not sum(balances.values()), "trial balance of %s must sum to 0" % y
                rows += [{"company_id": company.id, "year": y, "account_id": beta[code].id, "balance": balance} for code, balance in balances.items()]
        cls.env["cmc.fin.history"].create(rows)
        cls.env["cmc.fin.input"].create([
            {"company_id": company.id, "year": TYPED[1], "code": "disposal_nbv", "value": 20000.0},
            {"company_id": company.id, "year": TYPED[1], "code": "disposal_proceeds", "value": 30000.0},
            {"company_id": company.id, "year": DROP_TYPED[1], "code": "disposal_nbv", "value": 50000.0},
            {"company_id": company.id, "year": DROP_TYPED[1], "code": "disposal_proceeds", "value": 60000.0},
        ])

    def _beta_run(self, years, inputs=()):
        company = self.company_b
        self.env["cmc.fin.input"].create([{"company_id": company.id, "year": years[1], "code": code, "value": value} for code, value in inputs])
        run = self.env["cmc.fin.analysis"].with_company(company).with_context(lang="en_US").create({
            "name": "RN-003 Beta %s" % years[1], "company_id": company.id, "year_from": years[0], "year_to": years[1],
            "scheme_ids": [Command.set([self.schemes[xid].id for xid in SCHEMES])],
        })
        run.action_compute()
        return run

    def _disposal_lines(self, run, year):
        """Lines of compute_warning about the disposals of the year (input codes are never translated)."""
        return [line for line in (run.compute_warning or "").splitlines() if "disposal_nbv" in line and str(year) in line]

    # ---- R1 -----------------------------------------------------------------------------------

    def test_rn003_r1_assets_fall_more_than_depreciation_without_disposal_warns(self):
        # RN-003 L5 / FS-0810 §5.1: fixed assets -210.000 + depreciation 160.000 = -50.000 and no disposal typed ->
        # a finding, not a silent green check
        run = self._beta_run(DROP)
        self.assertEqual(run.state, "done", "non-blocking: the computation completes")
        self.assertAlmostEqual(self._val(run, "oic_check", DROP[1]), 0.0, places=2, msg="precondition: the check alone stays 0")
        self.assertEqual(len(self._disposal_lines(run, DROP[1])), 1, run.compute_warning)

    def test_rn003_r1_disposal_typed_no_warning(self):
        # RN-003 L5: the same fall with the disposal typed (nbv 50.000, proceeds 60.000) is explained: no finding
        run = self._beta_run(DROP_TYPED)
        self.assertFalse(self._disposal_lines(run, DROP_TYPED[1]), run.compute_warning)

    def test_rn003_r1_first_year_never_warns(self):
        # RN-003 L5: the first year of the run has no previous balance sheet in the run: nothing to compare
        run = self._beta_run(DROP)
        self.assertFalse(self._disposal_lines(run, DROP[0]), run.compute_warning)

    def test_rn003_r1_no_fall_no_evidence_no_warning(self):
        # RN-003 L5: assets growing (+90.000) more than depreciation, no investments typed: no false alarm
        run = self._beta_run(MISSING)
        self.assertFalse(self._disposal_lines(run, MISSING[1]), run.compute_warning)

    # ---- AC-04 with the disposal typed ----------------------------------------------------------

    def test_rn003_beta_with_disposal_no_warning_and_a_216(self):
        # RN-003 L5 / FS-0810 AC-04: Beta with the disposal and the investments typed: A 216.000, B -240.000, no finding
        run = self._beta_run(TYPED, inputs=(("investments", 270000.0),))
        self.assertValues(run, TYPED[1], {"oic_a": 216000, "oic_b": -240000, "oic_check": 0})
        self.assertFalse(self._disposal_lines(run, TYPED[1]), run.compute_warning)

    # ---- R2 (proposed: see the module docstring) ------------------------------------------------

    def test_rn003_r2_beta_without_disposal_warns_from_the_investments(self):
        # RN-003 L5 (the ronin case): investments 270.000 typed, disposal forgotten -> 270.000 - 0 vs Δ assets +
        # depreciation 250.000: 20.000 unexplained -> a finding naming disposal_nbv; A stays the wrong 226.000
        run = self._beta_run(MISSING, inputs=(("investments", 270000.0),))
        self.assertValues(run, MISSING[1], {"oic_a": 226000, "oic_check": 0})
        lines = self._disposal_lines(run, MISSING[1])
        self.assertEqual(len(lines), 1, run.compute_warning)
        self.assertTrue(any(token in lines[0] for token in ("20,000", "20000", "20.000")), lines[0])
