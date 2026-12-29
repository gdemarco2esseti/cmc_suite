"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: Assembly Z on the default plan (1,000 fixed in January 2026), Assembly V (final) on another root plan, and
400 of semi-variable cost on Z whose other plan column also carries V. Without a cost function the semi-variable
cost is all fixed: the actual CVR of Z derives a fixed cost of 1,400, the one of V none.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRn003CvrMultiCenter(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan = roots.filtered(lambda p: p._column_name() == "account_id")[:1]
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 CVR alt plan"}
        )
        AA = cls.env["account.analytic.account"]
        cls.z = AA.create({"name": "RN3 CVR Assembly Z", "plan_id": cls.plan.id, "cmc_center_type": "final"})
        cls.v = AA.create({"name": "RN3 CVR Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final"})
        Line = cls.env["account.analytic.line"]
        # AD-005: cost = NEGATIVE amount
        Line.create({"name": "RN3 fixed", "account_id": cls.z.id, "amount": -1000, "date": date(2026, 1, 15), "cmc_behavior": "fixed"})
        cls.twice = Line.create({
            "name": "RN3 semi", "account_id": cls.z.id, cls.plan_alt._column_name(): cls.v.id, "amount": -400,
            "date": date(2026, 1, 20), "cmc_behavior": "semi_variable",
        })

    def _cvr(self, center):
        return self.env["cmc.cvr.analysis"].create({
            "name": "RN3", "mode": "consuntivo", "center_id": center.id,
            "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31), "price_unit": 10, "variable_unit": 4,
        })

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)

    def test_rn003_first_center_gets_the_semi_variable_fixed_share(self):
        # RN-003: Z = 1,000 fixed + 400 semi-variable (fixed without a cost function)
        self.assertEqual(self._cvr(self.z).fixed_cost, 1400.0)

    def test_rn003_second_center_gets_nothing(self):
        # RN-003: the line is not counted again on V
        self.assertEqual(self._cvr(self.v).fixed_cost, 0.0)
