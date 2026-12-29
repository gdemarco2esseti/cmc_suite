"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the WP-07 main network + Assembly V (final) on another root plan, a resource RV on V (every element,
100 % to ADMIN), and 400 of fixed salaries on Z whose other plan column also carries V. The 400 is pool of R1 (Z,
salaries) only: total resource cost 16,500 + 400 = 16,900, RV's pool is empty, and V has no ledger element (so a
second resource of V on salaries does not overlap RV).
"""

from odoo.tests.common import tagged

from .abc2_common import Abc2Case


@tagged("post_install", "-at_install")
class TestRn003AbcMultiCenter(Abc2Case):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env_a
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 ABC alt plan"}
        )
        cls.v = env["account.analytic.account"].create(
            {"name": "RN3 ABC Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company_a.id}
        )
        cls.twice = cls._cost(env, cls.z, 400, cls.sal, "fixed")
        cls.twice[cls.plan_alt._column_name()] = cls.v
        cls.rv = env["cmc.abc.resource"].create({"name": "V all", "code": "RN3RV", "center_id": cls.v.id, "driver_basis": "percent"})

    def _run_with_v(self):
        lines = self._resource_lines() + [{"resource_id": self.rv.id, "activity_id": self.admin.id, "percent": 100}]
        return self._main_run(compute=False, resource_lines=lines)

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)

    def test_rn003_ledger_pools_count_the_line_once_on_first_center(self):
        # RN-003: R1 (Z salaries) pools 6,400 fixed; RV (V, every element) pools nothing
        run = self._run_with_v()
        pools, in_scope, _unassigned, _warning = run._cmc_ledger_pools(self.r1 | self.r2 | self.r3 | self.rv)
        self.assertEqual(pools[(self.r1.id, self.sal.id)], [6400.0, 4000.0])
        self.assertFalse([key for key in pools if key[0] == self.rv.id], "no pool of the line on V")
        self.assertAlmostEqual(in_scope, 17400.0)  # Z 13,000 (+ 400) + S 4,000; the 400 once

    def test_rn003_engine_total_resource_cost_counts_the_line_once(self):
        # RN-003: the computed run spreads the 400 once
        run = self._run_with_v()
        run.action_compute()
        self.assertAlmostEqual(run.total_resource_cost, 16900.0)

    def test_rn003_ledger_elements_skip_second_center(self):
        # RN-003: «every element of V» is empty: the line's element belongs to Z
        elements = self.env["cmc.abc.resource"]._cmc_ledger_elements(self.z | self.v)
        self.assertIn(self.sal.id, elements[self.z.id])
        self.assertFalse(elements.get(self.v.id))

    def test_rn003_resource_on_second_center_does_not_overlap(self):
        # RN-003: a salaries resource on V does not overlap RV, whose «every element» has no salaries on V
        resource = self.env_a["cmc.abc.resource"].create(
            {"name": "V salaries", "code": "RN3RVS", "center_id": self.v.id, "cost_element_ids": [(6, 0, self.sal.ids)]}
        )
        self.assertEqual(resource.center_id, self.v)
