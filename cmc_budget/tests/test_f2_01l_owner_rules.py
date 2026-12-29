"""FS-0111 US-01 - DL-119 deferred to lot D2: the budget rules follow the D1 perimeter.

Rules today (D1): ``cmc_budget.cmc_budget_line_responsible_rule`` = center's responsibility owner OR area owner;
``cmc_budget.cmc_budget_bva_responsible_rule`` = center's responsibility owner. D2: the centers of
``user.cmc_perimeter_center_ids`` too; an area line (no center, ``responsibility_id``) stays with the area owner.
A direct access to a budget line of another center says "You have no access to the data of center VER" (DL-116: it
is a perimeter rule).

Fixture: the D1 fixture of ``cmc_base`` plus an approved-able budget 2026 of «F2KB Alfa Meccanica»: October MON
50,000, VER 30,000 (costs) and a revenue line of the area RESP-PROD 90,000 without center.
"""

from datetime import date

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import CENTER_MSG, MANAGER_FIELD, OCT_FROM, F201kMixin


@tagged("post_install", "-at_install")
class TestF201lOwnerRulesBudget(F201kMixin, TransactionCase):
    """DL-119: the center manager sees the budget and the budget vs actual of his center."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KB")
        cls.rent = cls.env["cmc.cost.element"].create({"name": "F2KB Rent", "code": "F2KB.RENT", "company_id": cls.company.id})
        cls.version = cls.env["cmc.plan.version"].create({
            "name": "F2KB Budget 2026", "version_type": "budget", "company_id": cls.company.id,
            "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31),
        })
        Line = cls.env["cmc.budget.line"]
        common = {"version_id": cls.version.id, "date": OCT_FROM}
        cls.line_mon = Line.create({**common, "center_id": cls.mon.id, "element_id": cls.rent.id, "figure": 50000.0})
        cls.line_ver = Line.create({**common, "center_id": cls.ver.id, "element_id": cls.rent.id, "figure": 30000.0})
        cls.line_area = Line.create({**common, "kind": "revenue", "responsibility_id": cls.resp_prod.id, "figure": 90000.0})
        cls.all_lines = cls.line_mon | cls.line_ver | cls.line_area

    def _lines(self, user):
        self.env.invalidate_all()
        return self.env["cmc.budget.line"].with_user(user).search([("id", "in", self.all_lines.ids)])

    def _bva(self, user):
        self.version.with_user(self.controller).action_approve()
        self.env.flush_all()
        self.env.invalidate_all()
        return self.env["cmc.budget.bva"].with_user(user).search([("version_id", "=", self.version.id)])

    def test_center_manager_sees_the_budget_of_his_center(self):
        # DL-119: M. Bianchi, manager of MON without a responsibility center, reads the budget of MON (50,000.00)
        self._f2k_require(MANAGER_FIELD)
        seen = self._lines(self.bianchi)
        self.assertEqual(seen, self.line_mon)
        self.assertEqual(self.line_mon.with_user(self.bianchi).figure, 50000.0)

    def test_center_manager_cannot_open_the_budget_of_another_center(self):
        # AC-03 on the budget: the VER line is refused with the code of the center (DL-116)
        self._f2k_require(MANAGER_FIELD)
        self.env.invalidate_all()
        with self.assertRaisesRegex(AccessError, CENTER_MSG % "VER"):
            self.line_ver.with_user(self.bianchi).read(["figure"])

    def test_area_budget_stays_with_the_area_owner(self):
        # DL-119: a line without center belongs to its area - Gialli (owner of RESP-PROD) sees it, Bianchi does not
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._lines(self.gialli), self.all_lines)
        self.assertNotIn(self.line_area, self._lines(self.bianchi))

    def test_center_manager_sees_the_budget_vs_actual_of_his_center(self):
        # DL-119: the budget vs actual of M. Bianchi shows MON only (plan 50,000 against actual 59,000)
        self._f2k_require(MANAGER_FIELD)
        rows = self._bva(self.bianchi)
        self.assertEqual(rows.center_id, self.mon)

    def test_center_manager_does_not_see_the_budget_vs_actual_of_another_center(self):
        # AC-03 on the BvA: the VER rows are hidden from M. Bianchi (guard)
        self._f2k_require(MANAGER_FIELD)
        rows = self._bva(self.bianchi)
        self.assertNotIn(self.ver, rows.center_id)
        # why sudo: the VER row is located as it is, then read as Bianchi
        ver_row = self.env["cmc.budget.bva"].sudo().search([("version_id", "=", self.version.id), ("center_id", "=", self.ver.id)], limit=1)
        self.assertTrue(ver_row, "precondition: VER has a budget vs actual row")
        with self.assertRaises(AccessError):
            ver_row.with_user(self.bianchi).read(["variance"])
