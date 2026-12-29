"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the WP-04 network of company A + a final center V on another root plan and 400 of MP booked direct on
Z for P1 whose other plan column also carries V. A new closing includes it. The costing run (actual prime
cost) reads the stamped direct lines per plan column: the 400 is a direct cost of Z only, so P1's prime cost is
420 + 400 = 820 (not 1,220) and the industrial total is conserved at 2,370 + 400.
"""

from odoo.tests.common import tagged

from .wp04_common import Wp04Case


@tagged("post_install", "-at_install")
class TestRn003FullCostingMultiCenter(Wp04Case):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env_a
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 FC alt plan"}
        )
        cls.v = env["account.analytic.account"].create(
            {"name": "RN3 FC Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company_a.id}
        )
        cls.twice = cls._direct(env, cls.z, cls.obj_p1, 400, cls.mp, raw=cls.rm)
        cls.twice[cls.plan_alt._column_name()] = cls.v
        # why a new closing: the WP-04 one is already read by the capacity analyses (cannot be reset)
        cls.closing = cls._closing(env, cls.company_a)

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)

    def test_rn003_direct_costs_count_the_line_once_on_first_center(self):
        # RN-003: the per-plan-column pool reader keys the 400 on Z only
        run = self._run_a(compute=False)
        direct = run._direct_costs((self.z | self.v).ids)
        self.assertAlmostEqual(direct[(self.z.id, self.obj_p1.id, "variable")], 820.0)
        self.assertFalse([key for key in direct if key[0] == self.v.id], "no direct cost keyed on V")

    def test_rn003_prime_cost_counts_the_line_once(self):
        # RN-003: P1's actual prime cost = 300 + 120 + 400; the industrial total is conserved
        run = self._run_a()
        self.assertAlmostEqual(self._res(run, self.p1).cost_primo, 820.0, places=2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_industriale")), 2770.0, places=2)
