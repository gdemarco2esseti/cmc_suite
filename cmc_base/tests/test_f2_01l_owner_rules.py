"""FS-0111 US-01 / §2 «il perimetro si applica a ... report» - DL-119 deferred to lot D2: the owner-based rules follow
the D1 perimeter.

D1 left the record rules of the reports, budget and KPI on the owner of the responsibility center
(``responsibility_id.owner_id`` / ``...cmc_responsibility_ids.owner_id``). A center manager (``cmc_manager_id``) who
owns no responsibility center sees the analytic lines of his center (D1) but not its reports. D2: those rules accept
also the centers of ``user.cmc_perimeter_center_ids``; the owner path stays (lines without a center).

This file: ``cmc.center.cost.report`` (rule ``cmc_base.cmc_center_cost_report_responsible_rule``, on
``rollup_center_id``). The responsibility center itself, its capital and its controllability exceptions stay with
the owner (proposed DL, guard test below). Budget and KPI families: ``cmc_budget`` and ``cmc_kpi`` tests.

Fixture: the D1 fixture (October 2026: MON 59,000, VER 31,000, MAN 15,000, MAG 10,000; MON September 5,000;
M. Bianchi manager of MON, L. Gialli owner of RESP-PROD, P. Costa without centers).
"""

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import ALL_OCT, MANAGER_FIELD, MON_OCT, MON_SEP, OCT_FROM, SEP_DAY, F201kMixin


@tagged("post_install", "-at_install")
class TestF201lOwnerRulesReport(F201kMixin, TransactionCase):
    """DL-119: the center manager sees the cost report of his center, and only that."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KR")

    def _report(self, user, *domain):
        self.env.flush_all()
        self.env.invalidate_all()
        Report = self.env(user=user, su=False)["cmc.center.cost.report"]
        return Report.search([("company_id", "=", self.company.id), *domain])

    def _row(self, center, month=OCT_FROM):
        # why sudo: the row is located as it is, then read as the user under test
        return self.env["cmc.center.cost.report"].sudo().search(
            [("company_id", "=", self.company.id), ("rollup_center_id", "=", center.id), ("date", "=", month)], limit=1
        )

    def test_center_manager_sees_the_cost_report_of_his_center(self):
        # DL-119 / AC-01: M. Bianchi, manager of MON without a responsibility center, sees MON 59,000.00 in the report
        self._f2k_require(MANAGER_FIELD)
        rows = self._report(self.bianchi, ("date", "=", OCT_FROM))
        self.assertEqual(rows.rollup_center_id, self.mon)
        self.assertAlmostEqual(sum(rows.mapped("cost")), MON_OCT, places=2)

    def test_center_manager_cannot_open_the_report_of_another_center(self):
        # AC-03 on the report: the VER row is not readable by M. Bianchi (guard: hidden today, must stay hidden)
        row = self._row(self.ver)
        self.assertTrue(row, "precondition: VER has a report row in October")
        with self.assertRaises(AccessError):
            row.with_user(self.bianchi).read(["cost"])

    def test_responsible_without_perimeter_sees_no_report(self):
        # DL-113: P. Costa manages nothing and owns nothing - no report row (guard)
        self.assertFalse(self._report(self.costa))

    def test_responsibility_owner_still_sees_his_four_centers(self):
        # DL-119: the owner path stays - L. Gialli (RESP-PROD) sees MON, VER, MAN, MAG = 115,000.00 (guard)
        rows = self._report(self.gialli, ("date", "=", OCT_FROM), ("depth", "=", 0))
        self.assertEqual(rows.rollup_center_id, self.centers)
        self.assertAlmostEqual(sum(rows.mapped("cost")), ALL_OCT, places=2)

    def test_new_center_manager_sees_the_report_history(self):
        # AC-04 on the report: MON passes from Bianchi to Costa - Costa sees September and October, Bianchi nothing
        self._f2k_require(MANAGER_FIELD)
        self.mon.cmc_manager_id = self.costa
        rows = self._report(self.costa)
        self.assertEqual(rows.rollup_center_id, self.mon)
        self.assertAlmostEqual(sum(rows.filtered(lambda r: r.date == SEP_DAY.replace(day=1)).mapped("cost")), MON_SEP, places=2)
        self.assertAlmostEqual(sum(rows.filtered(lambda r: r.date == OCT_FROM).mapped("cost")), MON_OCT, places=2)
        self.assertFalse(self._report(self.bianchi))

    def test_center_manager_does_not_see_the_responsibility_center(self):
        # proposed DL (D2): the responsibility center, its capital and its exceptions stay with the owner - a center
        # manager does not see RESP-PROD only because it groups his center (guard)
        self._f2k_require(MANAGER_FIELD)
        self.env.invalidate_all()
        seen = self.env["cmc.responsibility.center"].with_user(self.bianchi).search([("company_id", "=", self.company.id)])
        self.assertFalse(seen)
