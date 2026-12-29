"""Lot E5 in cmc_base: one transfer predicate for every bridge (AD-203).

Contract: docs/plans/2026-12-21-lotto-E5-contract.md §4. cmc_base declares ``_cmc_transfer_leg_domain()`` as FALSE; the bridges OR
their link field (cmc_hr_timesheet the labour transfer, cmc_mrp the work order). The capacity pools exclude whatever the predicate
matches, so a new bridge needs no change in the readers. The methods of the cmc_base class are called directly: the registry
holds the bridges too.
"""

from unittest.mock import patch

from odoo.fields import Domain
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.account_analytic_line import AccountAnalyticLine as BaseAnalyticLine


@tagged("post_install", "-at_install")
class TestE5TransferPredicate(TransactionCase):
    def test_ad203_base_predicate_is_false(self):
        """AD-203: without bridges nothing is a transfer leg."""
        AL = self.env["account.analytic.line"]
        self.assertTrue(hasattr(BaseAnalyticLine, "_cmc_transfer_leg_domain"), "contract §4: declared in cmc_base")
        self.assertTrue(Domain(BaseAnalyticLine._cmc_transfer_leg_domain(AL)).is_false())

    def test_ad203_capacity_excludes_the_predicate(self):
        """AD-203 «capacity reads it»: the cmc_base capacity exclusion follows the predicate, whatever bridge extends it."""
        plan = self.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        center = self.env["account.analytic.account"].create({"name": "E5 centro", "plan_id": plan.id, "cmc_center_type": "final"})
        line = self.env["account.analytic.line"].create(
            {"name": "E5 gamba", "account_id": center.id, "amount": -10.0, "cmc_behavior": "fixed"}
        )
        AL = self.env["account.analytic.line"]
        # the predicate is replaced by one matching the line: the exclusion must follow it
        with patch.object(type(AL), "_cmc_transfer_leg_domain", lambda self: Domain("id", "=", line.id), create=True):
            excluded = BaseAnalyticLine._cmc_capacity_excluded_domain(AL)
            self.assertEqual(AL.search(Domain(excluded) & Domain("id", "=", line.id)), line)
