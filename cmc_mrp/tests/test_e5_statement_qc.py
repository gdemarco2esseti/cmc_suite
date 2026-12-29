"""Lot E5 in cmc_mrp: the work-order legs in row L, in QC-05 and in the transfer predicate (FS-0110 row L, QC-05; FS-0108 §11
«trasferimenti di lavorazioni a somma zero, controllo bloccante se ≠ 0»; AD-202, AD-203). Access cost of the bridge.

Contract: docs/plans/2026-12-21-lotto-E5-contract.md §2, §4, §5.
"""

from odoo.fields import Domain
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .e5_common import E5Common


@tagged("post_install", "-at_install")
class TestE5StatementQc(E5Common):
    def _statement(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _rows(statement, code):
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def _open(self, rows):
        found = self.env["account.analytic.line"].sudo().browse()
        for row in rows:
            action = row.action_open_lines()
            # why sudo: what the domain selects is checked, whoever reads it
            found |= self.env[action["res_model"]].sudo().with_context(active_test=False).search(action["domain"])
        return found

    def _month_period(self):
        Period = self.env["cmc.control.period"]
        found = Period.search([("company_id", "=", self.company.id), ("version_id", "=", False), ("date", "=", self.month)])
        return found or self._period(self.month)

    def _warm_up(self):
        # FS-0108 (lotto E5): the first call of a test pays the one-off reads (env.tz, user), which are no per-record cost
        wo = self._done_mo([(self.wc_line, 30.0)], [60.0]).workorder_ids
        wo._cmc_sync_processing_pair()
        self.env.flush_all()
        self.env["cmc.quality.check"].sudo()._cmc_qc_05(self._month_period())

    def _qc05(self):
        period = self._month_period()
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda result: result.code == "QC-05")
        self.assertEqual(len(result), 1, "QC-05 is evaluated")
        return result

    def _orphan_leg(self, workorder, amount):
        # a leg without its counter leg: what a broken sync leaves (written by hand on purpose, the producer never writes it);
        # the run sentinel lets the test write a relocation line, as only the bridge may
        return self.env["account.analytic.line"].sudo().with_context(cmc_run_state=CMC_RUN_STATE).create({
            "name": "E5 gamba orfana", "date": self.today, "amount": amount, "account_id": self.prd.id,
            "company_id": self.company.id, "cmc_workorder_id": workorder.id, "cmc_is_relocation": True,
        })

    # ---- row L --------------------------------------------------------------------------------------------------------

    def test_row_l_work_orders_sum_to_zero_and_open_the_legs(self):
        """FS-0110 row L «manodopera e lavorazioni assorbite: somma 0,00» / §8.1 «lavorazioni ±540,00»: one row L, 0.00, opening
        the legs of the work order."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        rows = self._rows(self._statement(), "L")
        self.assertEqual(len(rows), 1, "one row L")
        self.assertAlmostEqual(rows.amount, 0.0, places=2)
        self.assertEqual(self._open(rows), self._legs(mo.workorder_ids))

    def test_row_l_shows_an_unbalanced_transfer(self):
        """FS-0110 row L: an orphan leg of 10.00 cost makes L read 10.00 (L is informative, QC-05 is the gate)."""
        wo = self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids
        self._orphan_leg(wo, -10.0)
        self.assertAlmostEqual(self._rows(self._statement(), "L").amount, 10.0, places=2)

    # ---- QC-05 --------------------------------------------------------------------------------------------------------

    def test_qc05_passes_with_balanced_work_orders(self):
        """FS-0110 QC-05 / FS-0108 §11: balanced pairs pass."""
        self._done_mo([(self.wc_line, 60.0), (self.wc_line, 30.0)], [720.0, 90.0])
        self.assertRecordValues(self._qc05(), [{"state": "passed", "amount": 0.0}])

    def test_qc05_blocking_on_an_orphan_work_order_leg(self):
        """FS-0108 §11 «controllo bloccante se ≠ 0»: a work-order leg of 10.00 without counter leg blocks."""
        wo = self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids
        self._orphan_leg(wo, -10.0)
        result = self._qc05()
        self.assertEqual(result.state, "blocking")
        self.assertAlmostEqual(abs(result.amount), 10.0, places=2)
        self.assertIn("The internal transfers of", result.message)

    # ---- predicate (AD-203) -------------------------------------------------------------------------------------------

    def test_ad203_predicate_and_capacity_cover_the_legs(self):
        """AD-203: the one transfer predicate matches the work-order legs and the capacity pools exclude them."""
        legs = self._legs(self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids)
        AL = self.env["account.analytic.line"].sudo()
        self.assertEqual(AL.search(Domain(AL._cmc_transfer_leg_domain()) & Domain("id", "in", legs.ids)), legs)
        self.assertEqual(AL.search(Domain(AL._cmc_capacity_excluded_domain()) & Domain("id", "in", legs.ids)), legs)

    # ---- access cost ----------------------------------------------------------------------------------------------------

    def _sync_queries(self, workorder_count):
        """Queries of a fresh sync of the pairs of one MO with `workorder_count` work orders."""
        self._warm_up()
        mo = self._done_mo([(self.wc_line, 30.0)] * workorder_count, [60.0] * workorder_count)
        workorders = mo.workorder_ids.sudo()
        legs = self._legs(workorders)
        self.assertEqual(len(legs), 2 * workorder_count, "precondition: one pair per work order")
        # the legs are dropped through the run sentinel, so the sync starts from nothing again
        legs.with_context(cmc_run_state=CMC_RUN_STATE).unlink()
        workorders._cmc_sync_processing_pair()  # FS-0108 (lotto E5): warm-up, then drop the legs again
        self._legs(workorders).with_context(cmc_run_state=CMC_RUN_STATE).unlink()
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        workorders._cmc_sync_processing_pair()
        self.env.flush_all()
        count = self.env.cr.sql_log_count - before
        self.assertEqual(len(self._legs(workorders)), 2 * workorder_count, "the sync booked the pairs again")
        return count

    def test_access_cost_sync_independent_of_work_orders(self):
        """ADR NFR: an MO is a routing whose length the data decides; the sync is batched (2 vs 12 work orders, same queries)."""
        self.assertEqual(self._sync_queries(12), self._sync_queries(2), "the pair sync must not query per work order")

    def _qc05_queries(self, workorder_count):
        self._warm_up()
        self._done_mo([(self.wc_line, 30.0)] * workorder_count, [60.0] * workorder_count)
        period = self._month_period()
        Check = self.env["cmc.quality.check"].sudo()
        # FS-0108 (lotto E5): warm-up from the same cold cache, the first read pays the record-rule and config caches
        self.env.flush_all()
        self.env.invalidate_all()
        Check._cmc_qc_05(period)
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        Check._cmc_qc_05(period)
        return self.env.cr.sql_log_count - before

    def test_access_cost_qc05_independent_of_legs(self):
        """ADR NFR: QC-05 reads an aggregate (legs grow with use)."""
        small = self._qc05_queries(2)
        self.assertEqual(self._qc05_queries(15), small, "QC-05 must not read the legs one by one")
