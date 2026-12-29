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
