"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the WP-05 network (overhead pool OH on the centers plan: 750 in March) + a final center X on the default
plan (the first plan column) and 400 of indirect cost on X whose centers-plan column also carries OH. The line is a
cost of X: the overhead actual of a pool [OH] stays 750, the one of a pool [OH, X] is 750 + 400 (once).
"""

from odoo import Command
from odoo.tests.common import tagged

from .common import D_MID, JobCase


@tagged("post_install", "-at_install")
class TestRn003JobCostingMultiCenter(JobCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        su = cls.su
        cls.x = su["account.analytic.account"].create(
            {"name": "RN3 JOB Assembly X", "plan_id": cls.project_plan.id, "cmc_center_type": "final", "company_id": cls.company_a.id}
        )
        cls.twice = su["account.analytic.line"].create({
            "name": "RN3 overhead", "account_id": cls.x.id, cls.ccol: cls.oh.id, "amount": -400.0,
            "company_id": cls.company_a.id, "cmc_behavior": "fixed", "cmc_directness": "indirect", "date": D_MID,
        })

    def test_rn003_fixture_first_center_is_x(self):
        self.assertEqual(self.twice.cmc_center_id, self.x)

    def test_rn003_overhead_actual_skips_the_line_on_its_second_center(self):
        # RN-003: the 400 is X's cost, not OH's
        run = self._run()
        self.assertRecordValues(run, [{"overhead_actual": 750.0}])

    def test_rn003_overhead_actual_counts_the_line_once_on_first_center(self):
        # RN-003: with both centers in the pool the 400 is counted once
        run = self._run(overhead_center_ids=[Command.set((self.oh | self.x).ids)])
        self.assertRecordValues(run, [{"overhead_actual": 1150.0}])


@tagged("post_install", "-at_install")
class TestRn003JobHoursFollowPlanOrder(JobCase):
    """CONSOLIDA — the hours of a timesheet line with two centers go to its FIRST center in plan order, the center
    the closing reads, not to the center with the lowest id (the old sort of `_cmc_read_lines`).

    Fixture: a root plan W created after the WP05 centers plan, moved before it (sequence 1); its center W has a
    higher id than Z. A 2 h timesheet of Bruno on J1 carries Z (WP05 centers column) and W (column of W)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        su = cls.su
        cls.addClassCleanup(cls.registry.clear_cache, "stable")
        cls.center_plan.sequence = 5
        cls.plan_w = su["account.analytic.plan"].create({"name": "WP05 W plan", "sequence": 1})
        cls.w = su["account.analytic.account"].create(
            {"name": "WP05 W", "plan_id": cls.plan_w.id, "cmc_center_type": "final", "company_id": cls.company_a.id}
        )
        cls._rate(su, cls.w, 80.0)
        cls.both = cls._ts(su, cls.j1, cls.bruno, 2, center=cls.z)
        cls.both[cls.plan_w._column_name()] = cls.w

    def test_fixture_first_center_is_w(self):
        self.assertLess(self.z.id, self.w.id)
        self.assertEqual(self.both.cmc_center_id, self.w, "W's plan comes first: W is the first center of the line")

    def test_hours_of_a_line_with_two_centers_go_to_the_first_center(self):
        run = self._run()
        labour = self._sheet(run, self.j1).labour_ids
        self.assertEqual(sum(labour.filtered(lambda line: line.center_id == self.w).mapped("hours")), 2.0)
        self.assertIn("1 timesheet lines carry more than one cost center", run.compute_warning or "")
