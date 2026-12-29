"""Lot B2 «ponte cespiti» (FS-0106 US-03, §7.2 «Cespite senza centro», AC-05).

CONTRACT (docs/decisioni.md DL-040, DL-094, DL-098)
- ``cmc_account_asset`` (auto_install on ``cmc_account`` + ``account_asset`` Enterprise).
- The cost line of a depreciation move (``move.asset_id``) whose asset has no analytic distribution: its residual does NOT go
  to the rules, even when a rule matches the account; it goes to the queue with reason ``asset_without_center`` and
  ``reason_detail`` = the name of the asset.
- An asset with a distribution stays AS-IS: the core carries the distribution on the depreciation move (origin
  ``distribution``), nothing in the queue.
- A summary entry on the same account that is not a depreciation move of an asset (an external firm) is still split by
  the rule (DL-040).

Numbers of AC-05: October 2026, «Pressa» on MON with a monthly depreciation of 9,000.00 and «Carrello elevatore» without a
center with 400.00, both on 68.01 «Ammortamenti» (mapped, rule R-AMM to AMM).
"""

from odoo.tests.common import tagged

from odoo.addons.cmc_account.tests.f2_01b_common import OCT, OCT_DAY, OCT_END, F201bCommon
from odoo.addons.cmc_base.models.cmc_utils import month_end


@tagged("post_install", "-at_install")
class TestCmcAccountAssetBridge(F201bCommon):
    """DL-098: the depreciation of an asset without center waits in the queue; with a distribution it is classified AS-IS."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.acc_fixed = cls.company_data["default_account_assets"]
        cls.acc_fund = cls.acc_fixed.copy()

    def setUp(self):
        super().setUp()
        # the engine is on: 68.01 is mapped to the nature «Ammortamenti»; R-AMM matches the account (DL-040 summary entries)
        self._map(self.acc_depreciation, self.n_amm)
        self.rule = self._rule("R-AMM", self.amm, sequence=30, account=self.acc_depreciation)

    # ---- helpers --------------------------------------------------------------------------------------------------

    def _asset(self, name, monthly, distribution=None):
        """A running linear asset acquired on 01/10/2026, 12 monthly depreciations of `monthly`; its October move.

        Created and confirmed through the Enterprise flow (``validate`` posts the past depreciation moves), as the
        accounting manager: the engine runs inside that posting."""
        vals = {
            "name": name, "company_id": self.company.id,
            "account_asset_id": self.acc_fixed.id, "account_depreciation_id": self.acc_fund.id,
            "account_depreciation_expense_id": self.acc_depreciation.id,
            "journal_id": self.company_data["default_journal_misc"].id,
            "acquisition_date": OCT, "prorata_computation_type": "none", "original_value": monthly * 12, "salvage_value": 0,
            "method": "linear", "method_number": 12, "method_period": "1",
        }
        if distribution:
            vals["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
        asset = self.env["account.asset"].create(vals)
        asset.validate()
        move = asset.depreciation_move_ids.filtered(lambda m: m.date == OCT_END)
        self.assertEqual(len(move), 1, "precondition: one depreciation move for October")
        self.assertEqual(move.state, "posted", "precondition: the October depreciation is posted")
        self.assertEqual(move.asset_id, asset, "precondition: a depreciation move of the asset")
        line = self._gl_lines(move, self.acc_depreciation)
        self.assertEqual(line.balance, monthly, "precondition: the October quota on 68.01")
        return asset, move

    def _totals(self, user=None):
        totals = self.env["account.move.line"].with_user(user or self.controller)._cmc_classification_totals(
            self.company, OCT, month_end(OCT)
        )
        return {key: round(totals[key], 2) for key in ("gl_total", "classified", "queue", "difference")}

    # ---- AC-05 --------------------------------------------------------------------------------------------------------

    def test_ac05_asset_without_center_goes_to_queue(self):
        # TS AC-05 / DL-098: the October quota of «Carrello elevatore» (no center) waits in the queue, 400.00 with reason
        # «Cespite senza centro» and the name of the asset as detail; R-AMM, that matches 68.01, does not take it
        _asset, move = self._asset("Carrello elevatore", 400.00)
        items = self._queue(move)
        self.assertRecordValues(items, [{
            "reason": "asset_without_center", "reason_detail": "Carrello elevatore", "amount": 400.00, "date": OCT_END,
            "account_id": self.acc_depreciation.id,
        }])
        self.assertFalse(self._suite(move), "the rule does not catch the depreciation of an asset without center")

    def test_ac05_asset_with_distribution_classified_as_is(self):
        # TS AC-05 / DL-040: the October quota of «Pressa» (distribution 100% MON) is classified on MON by the core
        # distribution, 9,000.00; no rule line, nothing in the queue
        _asset, move = self._asset("Pressa", 9000.00, distribution=[(self.mon, 100.0)])
        lines = self._analytic(move, self.acc_depreciation)
        self.assertRecordValues(lines, [{"cmc_origin": "distribution", "account_id": self.mon.id, "amount": -9000.00}])
        self.assertFalse(self._queue(move), "nothing in the queue")

    def test_ac05_october_reconciliation(self):
        # TS AC-05 + AC-15: both assets and an external summary entry of 300.00 on 68.01 (no asset: split by R-AMM, DL-040).
        # October: ledger 9,700.00 = classified 9,300.00 (MON 9,000 + AMM 300) + queue 400.00, difference 0; the Analyst
        # reads the queue item of the forklift
        self._asset("Pressa", 9000.00, distribution=[(self.mon, 100.0)])
        _asset, forklift = self._asset("Carrello elevatore", 400.00)
        external = self._entry([(self.acc_depreciation, 300.00, None)], day=OCT_DAY)
        suite = self._suite(external, self.acc_depreciation)
        self.assertRecordValues(suite, [{"cmc_origin": "rule", "cmc_rule_id": self.rule.id, "account_id": self.amm.id, "amount": -300.00}])
        self.assertEqual(
            self._totals(user=self.analyst), {"gl_total": 9700.00, "classified": 9300.00, "queue": 400.00, "difference": 0.00},
            "AC-15 for October, read by the Analyst",
        )
        seen = self.env["cmc.unclassified.item"].with_user(self.analyst).search(
            [("company_id", "=", self.company.id), ("reason", "=", "asset_without_center"), ("move_line_id", "in", forklift.line_ids.ids)]
        )  # the asset posts all its depreciation moves: read the October one
        self.assertEqual(seen.mapped("reason_detail"), ["Carrello elevatore"], "the Analyst sees the forklift in the queue")
        self.assertEqual(seen.move_line_id, self._gl_lines(forklift, self.acc_depreciation), "on the depreciation line")

    # ---- ronin round 13 (DL-101 / RN-035) -------------------------------------------------------------------------------

    def test_rn035_center_given_later_does_not_move_posted_quota(self):
        # DL-101 / RN-035: the bridge decides on the line as it was posted. «Carrello elevatore» gets MON (100%) after its
        # October quota is posted: the reclassification preview of October does not list the line, and applying it keeps
        # the 400.00 in the queue «Cespite senza centro», never on AMM through R-AMM (the Analyst closes it with a forcing)
        asset, move = self._asset("Carrello elevatore", 400.00)
        line = self._gl_lines(move, self.acc_depreciation)
        self.assertEqual(self._queue(move).mapped("amount"), [400.00], "precondition: the quota waits in the queue")
        asset.analytic_distribution = {str(self.mon.id): 100.0}
        AML = self.env["account.move.line"].with_user(self.controller)
        diff = AML._cmc_reclassify_diff(self.company, OCT, OCT_END)
        self.assertEqual([row for row in diff if row["move_line_id"] == line.id], [], "the posted quota is not in the preview")
        AML._cmc_reclassify_apply(self.company, OCT, OCT_END)
        self.assertRecordValues(self._queue(move), [
            {"reason": "asset_without_center", "reason_detail": "Carrello elevatore", "amount": 400.00},
        ])
        self.assertFalse(self._suite(move), "R-AMM never takes the depreciation of an asset")

    def test_rn035_partial_distribution_residual_to_queue(self):
        # DL-101 / RN-035: «Muletto» distributed 50% on MON: the core puts 200.00 on MON, the residual 200.00 goes to the
        # queue «Cespite senza centro: Muletto», not to R-AMM; October in balance
        _asset, move = self._asset("Muletto", 400.00, distribution=[(self.mon, 50.0)])
        self.assertRecordValues(self._analytic(move, self.acc_depreciation), [
            {"cmc_origin": "distribution", "account_id": self.mon.id, "amount": -200.00},
        ])
        self.assertRecordValues(self._queue(move), [
            {"reason": "asset_without_center", "reason_detail": "Muletto", "amount": 200.00},
        ])
        self.assertFalse(self._suite(move), "the residual does not go to the rule")
        self.assertEqual(
            self._totals(), {"gl_total": 400.00, "classified": 200.00, "queue": 200.00, "difference": 0.00}, "AC-15 for October"
        )
