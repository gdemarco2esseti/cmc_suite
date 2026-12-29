"""Lot E1 - FS-0103 AC-07 / AC-06 in the classification engine: a closed centre and a grouping centre receive no cost.

CONTRACT: docs/plans/2026-12-21-lotto-E1-contract.md §1 (grouping), §4 (closed centre).
- A rule or split destination whose ``cmc_date_to`` is before the reference date of the line (DL-054) sends that share
  to the queue: reason ``closed_center``, detail «Center {code} closed since {end date + 1 day}» (``format_date``).
- Open months only: a closed month keeps its photograph (I1, DL-058/DL-090).
- ``cmc_is_grouping`` refuses the centre as a destination with the existing message, children or not (AC-06).

Numbers of the spec (FS-0103 AC-07): MAG valid until 31/10/2026; a rule assigns the depreciation of the forklift to
MAG; the November 2026 depreciation of 1,000.00 -> queue «Centro MAG chiuso dal 01/11/2026».
"""

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged
from odoo.tools import format_date

from .f2_01b_common import NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, OCT_END, F201bCommon

GROUPING = r"only sums its children and receives no cost: choose a child center\."


@tagged("post_install", "-at_install")
class TestE1ClosedCenter(F201bCommon):
    """FS-0103 US-03: a centre closed from a date does not receive the costs of the periods after it."""

    def setUp(self):
        super().setUp()
        self._map(self.acc_depreciation, self.n_amm)
        self.r_dep = self._rule("R-DEP", self.mag, sequence=40, account=self.acc_depreciation)

    def _close_mag(self, day=OCT_END):
        self.mag.with_user(self.controller).write({"cmc_date_to": day})

    def _depreciation(self, amount=1000.00, day=NOV_DAY):
        return self._entry([(self.acc_depreciation, amount, None)], day=day)

    def _detail(self):
        return "Center MAG closed since %s" % format_date(self.env, NOV)

    # ---- AC-07 -----------------------------------------------------------------------------------------------------

    def test_ac07_line_after_closure_goes_to_the_queue(self):
        """FS-0103 AC-07: MAG closed on 31/10, depreciation of November 1,000.00 -> queue «Center MAG closed since 01/11/2026»."""
        self._close_mag()
        entry = self._depreciation()
        self.assertRecordValues(self._queue(entry), [{
            "reason": "closed_center", "reason_detail": self._detail(), "amount": 1000.00, "date": NOV_DAY,
        }])
        self.assertFalse(self._suite(entry), "no cost reaches the closed MAG")

    def test_ac07_line_before_closure_still_classified(self):
        """FS-0103 AC-07: until its end date MAG receives costs as before."""
        self._close_mag()
        entry = self._depreciation(day=OCT_DAY)
        self.assertRecordValues(self._suite(entry), [{"account_id": self.mag.id, "amount": -1000.00, "cmc_rule_id": self.r_dep.id}])
        self.assertFalse(self._queue(entry))

    def test_ac07_line_on_the_end_date_still_classified(self):
        """FS-0103 §11: «dopo la data di fine»: the end date itself is inside the validity."""
        self._close_mag()
        entry = self._depreciation(day=OCT_END)
        self.assertEqual(self._suite(entry).account_id, self.mag)

    def test_ac07_split_share_on_closed_center(self):
        """FS-0103 AC-07: in a split only the share of the closed centre waits; MAN takes its 40%."""
        split = self._rule("R-SPL", sequence=10, account=self.acc_depreciation, rule_type="split", split_line_ids=[
            (0, 0, {"destination_id": self.mag.id, "percentage": 60.0}),
            (0, 0, {"destination_id": self.man.id, "percentage": 40.0}),
        ])
        self._close_mag()
        entry = self._depreciation()
        self.assertRecordValues(self._queue(entry), [{"reason": "closed_center", "amount": 600.00}])
        self.assertRecordValues(self._suite(entry), [{"account_id": self.man.id, "amount": -400.00, "cmc_rule_id": split.id}])

    def test_ac07_reclassify_open_month_after_closing_the_center(self):
        """FS-0103 AC-07: November classified on MAG, then MAG closed on 31/10: the reclassification of November moves it to the queue."""
        entry = self._depreciation()
        self.assertEqual(self._suite(entry).account_id, self.mag, "precondition: on MAG")
        self._close_mag()
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": NOV})
        wizard.action_preview()
        wizard.action_apply()
        self.assertFalse(self._suite(entry))
        self.assertRecordValues(self._queue(entry), [{"reason": "closed_center", "amount": 1000.00}])

    # ---- I1: closed months untouched -----------------------------------------------------------------------------------

    def test_i1_closed_month_untouched_and_late_line_queued_in_the_first_open_month(self):
        """FS-0103 AC-07 / I1: October closed with its MAG line; MAG closed on 31/10; a late line of 28/10 waits in November."""
        october = self._depreciation(day=OCT_DAY)
        self._close(OCT, threshold=10**9)
        self._close_mag()
        late = self._depreciation(amount=300.00, day=OCT_28)
        self.assertRecordValues(self._suite(october), [{"account_id": self.mag.id, "amount": -1000.00, "date": OCT_DAY}])
        self.assertFalse(self._queue(october))
        self.assertRecordValues(self._queue(late), [{
            "reason": "closed_center", "reason_detail": self._detail(), "amount": 300.00, "date": NOV,
        }])
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": NOV})
        wizard.action_preview()
        wizard.action_apply()
        self.assertRecordValues(self._suite(october), [{"account_id": self.mag.id, "amount": -1000.00, "date": OCT_DAY}])
        self.assertFalse(self._queue().filtered(lambda item: item.date < NOV))

    # ---- AC-06 grouping flag ----------------------------------------------------------------------------------------------

    def test_ac06_rule_to_an_explicit_grouping_center_refused(self):
        """FS-0103 AC-06: «Produzione» flagged as grouping, still without children: a rule to it is blocked."""
        production = self.env["account.analytic.account"].create({
            "name": "F2B Produzione", "code": "PROD", "plan_id": self.plan.id, "company_id": self.company.id,
            "cmc_is_grouping": True,
        })
        with self.assertRaisesRegex(ValidationError, GROUPING), self.env.cr.savepoint():
            self._rule("R-ENE", production, account=self.acc_energy)

    # ---- cost of access ----------------------------------------------------------------------------------------------------

    def test_ac07_closed_center_check_does_not_grow_with_lines(self):
        """FS-0103 AC-07 cost of access: the validity of the destinations is read in batch (3 vs 40 lines)."""
        self._close_mag()
        small = self._bill(self.acc_depreciation, 100.00, day=NOV_DAY, lines=3)
        large = self._bill(self.acc_depreciation, 100.00, day=NOV_END, lines=40)
        MoveLine = self.env["account.move.line"].sudo()
        counts = []
        for move in (small, large):
            lines = self._gl_lines(move, self.acc_depreciation)
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                outcome = MoveLine._cmc_classify_gl(lines)
            counts.append(len(queries))
            self.assertTrue(all(o["reason"] == "closed_center" for outs in outcome.values() for o in outs))
        self.assertEqual(counts[0], counts[1], "the engine reads the centre validity in batch, never per line")
        self.assertEqual(len(self._queue(large)), 40)
