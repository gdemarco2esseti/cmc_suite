"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the STD network + a final center W on the default plan, a final center V on another root plan, and 400 of
fixed indirect rent on W whose other plan column also carries V (this month). The indirect cost the overhead
absorption reads per center is W: -400 fixed (natural sign); V has none.
"""

from odoo.tests.common import tagged

from .common import StdCase


@tagged("post_install", "-at_install")
class TestRn003StandardMultiCenter(StdCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 STD alt plan"}
        )
        cls.w = cls._center("RN3 STD Assembly W")
        cls.v = cls.env["account.analytic.account"].create(
            {"name": "RN3 STD Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.twice = cls._indirect(cls.w, 400.0, "fixed")
        cls.twice[cls.plan_alt._column_name()] = cls.v

    def test_rn003_fixture_first_center_is_w(self):
        self.assertEqual(self.twice.cmc_center_id, self.w)

    def test_rn003_indirect_counts_the_line_once_on_first_center(self):
        # RN-003: W -400 fixed, V nothing
        run = self._run(self._std_version(), compute=False)
        indirect, _warning = run._cmc_std_indirect(self.w | self.v)
        self.assertEqual(indirect[self.w.id], {"fixed": -400.0, "variable": 0.0})
        self.assertNotIn(self.v.id, indirect, "the line is not counted again on V")
