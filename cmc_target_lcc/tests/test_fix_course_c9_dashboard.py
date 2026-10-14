"""C9 fix pre-corso - M128 (K1 / AD-123): the target / LCC card shows the sheet of the selected period and the LCC
of THAT sheet's product.

Contract (DISPATCH_fix.md K1): the target sheet through ``_cmc_dashboard_period_run`` (single date ``("date",)``):
the latest computed sheet dated in the period, else the latest overall with ``scope = "out_of_period"``; the LCC
figure is the latest computed ``cmc.lcc.model`` of the sheet's product (not the latest LCC by id).
"""

from odoo.tests import tagged

from .test_dashboard import CARD, DashboardCase


@tagged("post_install", "-at_install")
class TestFixCourseC9TargetDashboard(DashboardCase):
    _login = "dash_tlc_c9_user"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"]
        cls.product_a = Product.create({"name": "DASH c9 product A", "company_id": cls.company.id})
        cls.product_b = Product.create({"name": "DASH c9 product B", "company_id": cls.company.id})
        cls.unit = cls.env["cmc.cost.driver"].create({
            "name": "DASH c9 unit", "code": "DASHC9U", "measure_kind": "statistical", "company_id": cls.company.id,
        })

    @classmethod
    def _target(cls, day, product, gap):
        target = cls.env["cmc.target.cost"].create({
            "name": "DASH c9 target %s" % day, "company_id": cls.company.id, "product_id": product.id,
            "unit_driver_id": cls.unit.id, "date": day,
        })
        return cls._done(target, cost_gap=gap, target_met=gap <= 0)

    @classmethod
    def _lcc(cls, product, npv):
        model = cls.env["cmc.lcc.model"].create({"name": "DASH c9 LCC", "company_id": cls.company.id, "product_id": product.id})
        return cls._done(model, lc_profit_npv=npv)

    def test_m128_sheet_of_the_period_not_the_latest(self):
        # M128: in 2025 the card shows the 2025 sheet even if a 2026 one exists
        self._target("2025-03-01", self.product_a, 30.0)
        self._target("2026-05-01", self.product_a, 125.0)
        card = self._item(self._data(kind="year", ref="2025-06-15", user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertRawIn(30.0, card)
        self.assertNotIn(125.0, [figure["raw"] for figure in card["figures"]])

    def test_m128_no_sheet_in_the_period_marked_out_of_period(self):
        # M128 / AD-123: no sheet in 2024 -> the latest sheet, marked outside the period
        self._target("2025-03-01", self.product_a, 30.0)
        self._target("2026-05-01", self.product_a, 125.0)
        card = self._item(self._data(kind="year", ref="2024-06-15", user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])
        self.assertRawIn(125.0, card)

    def test_m128_lcc_of_the_sheet_product(self):
        # M128: the LCC figure belongs to the product of the sheet shown, not to the latest LCC of any product
        self._target("2026-05-01", self.product_a, 125.0)
        self._lcc(self.product_a, 1000.0)
        self._lcc(self.product_b, 9999.0)
        card = self._item(self._data(user=self.user), "cards", CARD)
        self.assertRawIn(1000.0, card)
        self.assertNotIn(9999.0, [figure["raw"] for figure in card["figures"]])
