"""FS-0106 AC-15 (DL-046) - conservation of the totals: GL costs = classified + replaced + excluded + queue.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.3)
- ``account.move.line._cmc_classification_totals(company, date_from, date_to)`` -> ``{"gl_total", "classified",
  "replaced", "excluded": {reason: amount}, "queue", "deferred", "difference"}``.
- Correction of the existing reconciliation (DL-046): «Neutral» no longer counts the journal items that have suite
  lines (otherwise a mapped company would count the same line twice).

Numbers: FS-0106 §8.1 (October 2026, 288,500.00). The personnel (123,000.00) goes to AMM through a rule of the
account type (the «by employee center» rule lives in cmc_hr_timesheet, tested there); the depreciation (18,000.00) is
distributed by hand on the centers of the assets, AS-IS (DL-040: one journal item per center, MON 9,000, VER 6,000,
MAG 1,000, AMM 2,000); the consulting 5,000.00 is 3,000.00 on C-101 (distribution) + 2,000.00 by R-030.
Expected: classified 170,000.00 + replaced 112,000.00 + excluded 5,000.00 + queue 1,500.00 = 288,500.00, difference 0.00.
"""

from odoo.tests.common import tagged

from .f2_01b_common import OCT, OCT_DAY, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestF201bConservation(F201bCommon):
    """FS-0106 §8.3: whatever the classification does, the general ledger total is preserved and explained."""

    def _configure(self):
        for account in (self.acc_materials, self.acc_stock_change):
            self._map(account, reason="replaced")
        for account in (self.acc_salaries, self.acc_social, self.acc_tfr):
            self._map(account, self.n_per)
        self._map(self.acc_energy, self.n_ene)
        self._map(self.acc_rent, self.n_god)
        self._map(self.acc_consulting, self.n_con)
        self._map(self.acc_depreciation, self.n_amm)
        self._map(self.acc_interest, reason="financial")
        self._map(self.acc_loss, reason="extraordinary")
        self._rule("R-010", self.amm, sequence=10, account_code_prefix="64.01, 64.02, 64.03")
        self._rule("R-020", self.sg, sequence=20, account=self.acc_energy)
        self._rule("R-021", self.sg, sequence=21, account=self.acc_rent)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

    def _post_october(self):
        return self._entry([
            (self.acc_materials, 120000.00, None),
            (self.acc_stock_change, -8000.00, None),
            (self.acc_salaries, 90000.00, None),
            (self.acc_social, 27000.00, None),
            (self.acc_tfr, 6000.00, None),
            (self.acc_energy, 14000.00, None),
            (self.acc_rent, 10000.00, None),
            (self.acc_consulting, 3000.00, [(self.c101, 100)]),
            (self.acc_consulting, 2000.00, None),
            (self.acc_depreciation, 9000.00, [(self.mon, 100)]),
            (self.acc_depreciation, 6000.00, [(self.ver, 100)]),
            (self.acc_depreciation, 1000.00, [(self.mag, 100)]),
            (self.acc_depreciation, 2000.00, [(self.amm, 100)]),
            (self.acc_interest, 3000.00, None),
            (self.acc_loss, 2000.00, None),
            (self.acc_other, 1500.00, None),
        ], day=OCT_DAY)

    def _totals(self):
        return self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, OCT, OCT_END)

    def test_ac15_conservation_of_october(self):
        # FS-0106 AC-15: 170,000.00 + 112,000.00 + 5,000.00 + 1,500.00 = 288,500.00, difference 0.00
        self._configure()
        self._post_october()
        totals = self._totals()
        self.assertAlmostEqual(totals["gl_total"], 288500.00, places=2)
        self.assertAlmostEqual(totals["classified"], 170000.00, places=2)
        self.assertAlmostEqual(totals["replaced"], 112000.00, places=2)
        excluded = {reason: amount for reason, amount in totals["excluded"].items() if reason != "replaced"}
        self.assertAlmostEqual(excluded.get("financial", 0.0), 3000.00, places=2)
        self.assertAlmostEqual(excluded.get("extraordinary", 0.0), 2000.00, places=2)
        self.assertAlmostEqual(sum(excluded.values()), 5000.00, places=2)
        self.assertAlmostEqual(totals["queue"], 1500.00, places=2)
        self.assertAlmostEqual(totals["deferred"], 0.0, places=2)
        self.assertAlmostEqual(totals["difference"], 0.0, places=2)

    def test_ac15_destinations_of_october(self):
        # FS-0106 §8.2: where the classified 170,000.00 lands
        self._configure()
        move = self._post_october()
        lines = self._analytic(move).filtered(lambda line: not line.cmc_excluded)
        by_center = {}
        for line in lines:
            by_center[line.account_id] = by_center.get(line.account_id, 0.0) - line.amount
        self.assertAlmostEqual(by_center.get(self.amm, 0.0), 123000.00 + 2000.00 + 2000.00, places=2)
        self.assertAlmostEqual(by_center.get(self.sg, 0.0), 24000.00, places=2)
        self.assertAlmostEqual(by_center.get(self.c101, 0.0), 3000.00, places=2)
        self.assertAlmostEqual(by_center.get(self.mon, 0.0), 9000.00, places=2)
        self.assertAlmostEqual(sum(by_center.values()), 170000.00, places=2)
        self.assertRecordValues(self._queue(move), [{"account_id": self.acc_other.id, "amount": 1500.00, "reason": "unmapped"}])

    def test_totals_read_by_the_analyst(self):
        # DL-047 / §3: the Analyst reads the figures of the classification (the prospect is lot C)
        self._configure()
        self._post_october()
        totals = self.env["account.move.line"].with_user(self.analyst)._cmc_classification_totals(self.company, OCT, OCT_END)
        self.assertAlmostEqual(totals["difference"], 0.0, places=2)

    def test_reconciliation_neutral_skips_lines_with_suite_lines(self):
        # DL-046 correction: 2,000.00 on 63.10 without distribution routed by R-030 is COAN, not «neutral»
        self._map(self.acc_consulting, self.n_con)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._bill(self.acc_consulting, 2000.00)
        rec = self.env["cmc.coge.reconciliation"].with_user(self.analyst).create(
            {"name": "F2B", "company_id": self.company.id, "date_from": OCT, "date_to": OCT_END}
        )
        rec.action_compute()
        self.assertRecordValues(rec, [{
            "coge_amount": 2000.00, "coan_amount": 2000.00, "neutral_amount": 0.0, "unexplained_amount": 0.0,
        }])
