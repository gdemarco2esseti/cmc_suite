"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center.

Decision (20/12/2026): the line belongs to its first center in plan order, the same center the Cost Entry screen
shows (`cmc_center_id`); the dashboard shows the ambiguous lines apart, in an information alert. Before, every
engine read the cost once per plan column, so the line was counted on both centers.

Fixture: the June network of the TS-009 tests (5.350 in the matrix) + 400 of materials on Assembly Z (default
plan) that also carries Assembly V, a final center on another root plan.
"""

from datetime import date

from odoo.tests.common import tagged

from .test_dashboard_contract import by_key
from .test_ts009_coherence import CoherenceCase


@tagged("post_install", "-at_install")
class TestRn003LineWithTwoCenters(CoherenceCase):

    CURRENCY = "base.EUR"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_lab = cls._element("RN3 labour", "RN3LAB")
        cls.el_mat = cls._element("RN3 materials", "RN3MAT")
        cls.maint = cls._center("RN3 Maintenance", "auxiliary")
        cls.z = cls._center("RN3 Assembly Z", "final")
        cls.y = cls._center("RN3 Assembly Y", "final")
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 alt plan"}
        )
        cls.v = cls.env["account.analytic.account"].create(
            {"name": "RN3 Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls._cost(cls.maint, 3600.0, cls.el_lab)
        cls._cost(cls.z, 1000.0, cls.el_mat)
        cls._cost(cls.y, 600.0, cls.el_mat)
        cls.twice = cls._cost(cls.z, 400.0, cls.el_mat)
        cls.twice[cls.plan_alt._column_name()] = cls.v
        cls._service(cls.maint, cls.z, 60)
        cls._service(cls.maint, cls.y, 60)
        cls.closing = cls._close_june()

    def _closing_line(self, center):
        return self.closing.line_ids.filtered(lambda line: line.center_id == center)

    def test_rn003_fixture_first_center_is_z(self):
        self.assertEqual(self.twice.cmc_center_id, self.z, "the Cost Entry screen shows Z, the center of the first plan")

    def test_rn003_cost_groups_count_the_line_once(self):
        costs = (self.z | self.v)._cmc_cost_groups(date(2026, 6, 1), date(2026, 6, 30), company=self.company)
        self.assertEqual(costs.get(self.z.id), 1400.0)
        self.assertFalse(costs.get(self.v.id), "the line is not counted again on its second center")

    def test_rn003_closing_and_matrix_count_the_line_once(self):
        self.assertEqual(self._closing_line(self.z).cost_initial, 1400.0)
        self.assertFalse(self._closing_line(self.v).cost_initial)
        for state in ("pre", "post"):
            with self.subTest(state=state):
                self.assertAlmostEqual(sum(self._matrix(state).mapped("amount")), 5600.0)

    def test_rn003_dashboard_matches_matrix_and_alerts(self):
        dash = self._dash()
        booked = by_key(dash["kpis"], "base.cost")["raw"]
        self.assertAlmostEqual(booked, sum(self._matrix("pre").mapped("amount")))
        alert = by_key(dash["alerts"], "base.multi_center")
        self.assertTrue(alert, "the line with two centers is shown apart")
        self.assertEqual((alert["count"], alert["amount"], alert["severity"]), (1, 400.0, "info"))
        lines = self.env["account.analytic.line"].with_user(self.cmc_user).search(alert["domain"])
        self.assertEqual(lines, self.twice)

    def test_rn003_center_cost_report_counts_the_line_once(self):
        Report = self.env["cmc.center.cost.report"].sudo()
        june = [("depth", "=", 0), ("date", "=", date(2026, 6, 1)), ("company_id", "=", self.company.id)]
        self.assertEqual(sum(Report.search(june + [("center_id", "=", self.z.id)]).mapped("cost")), 1400.0)
        self.assertFalse(Report.search(june + [("center_id", "=", self.v.id)]))

    def test_rn003_drilldown_of_second_center_does_not_list_the_line(self):
        action = self.v.action_cmc_drilldown(date(2026, 6, 1), date(2026, 6, 30))
        self.assertNotIn(self.twice, self.env["account.analytic.line"].search(action["domain"]))
        action = self.z.action_cmc_drilldown(date(2026, 6, 1), date(2026, 6, 30))
        self.assertIn(self.twice, self.env["account.analytic.line"].search(action["domain"]))
