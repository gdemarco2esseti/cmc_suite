"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: Assembly Z on the default plan, Assembly V (final) on another root plan; February 2033: 1,000 of rent on
Z plus 400 of rent on Z whose other plan column also carries V. The BvA view and the actual lines of a rolling
forecast see 1,400 on Z and nothing on V.
"""

from odoo.tests.common import tagged

from .common import CmcBudgetCase, d


@tagged("post_install", "-at_install")
class TestRn003BudgetMultiCenter(CmcBudgetCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.z = cls._center("RN3 BUD Assembly Z")
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 BUD alt plan"}
        )
        cls.v = cls.AA.create({"name": "RN3 BUD Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.version = cls._version(name="RN3 BUD 2033")
        cls._line(cls.version, cls.z, 2, 1500.0)
        cls._cost(cls.z, 1000.0, d(2, 10))
        cls.twice = cls._cost(cls.z, 400.0, d(2, 12))
        cls.twice[cls.plan_alt._column_name()] = cls.v
        cls.version.with_user(cls.manager).action_approve()

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)

    def test_rn003_bva_counts_the_line_once_on_first_center(self):
        # RN-003: the live BvA view reads the actual of the line once, on Z; V has no row at all
        self.env.flush_all()
        Bva = self.env["cmc.budget.bva"]
        base = [("version_id", "=", self.version.id), ("kind", "=", "cost"), ("date", "=", d(2))]
        self.assertEqual(sum(Bva.search(base + [("center_id", "=", self.z.id)]).mapped("actual_amount")), 1400.0)
        self.assertFalse(Bva.search(base + [("center_id", "=", self.v.id)]), "the line is not counted again on V")

    def test_rn003_forecast_actual_lines_count_the_line_once(self):
        # RN-003: the actual lines of a rolling forecast: Z 1,400, V none
        vals = self.version._cmc_actual_line_vals(d(1), d(2, 28))
        by_center = {}
        for line in vals:
            if line["kind"] == "cost":
                by_center[line["center_id"]] = by_center.get(line["center_id"], 0.0) + line["figure"]
        self.assertEqual(by_center.get(self.z.id), 1400.0)
        self.assertNotIn(self.v.id, by_center, "center V gets no actual line")
