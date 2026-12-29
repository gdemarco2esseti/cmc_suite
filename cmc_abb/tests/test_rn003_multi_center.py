"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the WP-12 network + Assembly V (final) on another root plan with a resource RV (every element); ledger of
2027: Z salaries 99,000 + 400 whose other plan column also carries V. The actual cost the ABC variance reads per
resource is 99,400 for TECH (Z salaries) and nothing for RV.
"""

from odoo.tests.common import tagged

from .common import Y27_FROM, Y27_TO, AbbCase


@tagged("post_install", "-at_install")
class TestRn003AbbMultiCenter(AbbCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env_a
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 ABB alt plan"}
        )
        cls.v = env["account.analytic.account"].create(
            {"name": "RN3 ABB Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company_a.id}
        )
        cls.rv = env["cmc.abc.resource"].create({"name": "RN3 V all", "code": "RN3RV", "center_id": cls.v.id, "driver_basis": "percent"})
        cls._cost(env, cls.z, 99000, cls.sal, "fixed")
        cls.twice = cls._cost(env, cls.z, 400, cls.sal, "fixed")
        cls.twice[cls.plan_alt._column_name()] = cls.v

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)

    def test_rn003_actual_cost_counts_the_line_once_on_first_center(self):
        # RN-003: the actual cost of the variance, per resource: TECH 99,400, RV none
        run = self.env_a["cmc.abb.variance.run"].create({
            "name": "RN3 variance", "company_id": self.company_a.id, "abb_run_id": self._abb_run().id,
            "date_from": Y27_FROM, "date_to": Y27_TO,
        })
        cost = run._cmc_actual_cost(self.tech | self.rv)
        self.assertAlmostEqual(cost[self.tech.id], 99400.0)
        self.assertFalse(cost.get(self.rv.id), "the line is not counted again on V's resource")
