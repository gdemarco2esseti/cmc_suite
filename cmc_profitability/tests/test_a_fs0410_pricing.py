"""FS-0410 US-05 - pricing support: break-even order and surcharge per type of order (AC-10; AC-15 belongs to lot A8).

CONTRACT (beyond ``a5_common``)
- ``cmc.profit.pricing``: ``name``, ``company_id``, ``profit_run_id`` (required, a computed run with the ABC method), ``proportional_pct`` (cost of the products in % of the revenue
  of the run: proposed, editable), ``margin_pct`` (100 - proportional), ``order_amount`` (amount of the order to price), ``line_ids``.
- ``cmc.profit.pricing.line``, a type of order: ``pricing_id``, ``name``, ``activity_ids`` (``cmc.abc.activity``, one unit each per order), ``order_cost`` = sum of their rates
  in the ABC run, ``break_even_amount`` = order_cost / margin, ``surcharge_amount`` = what an order of ``order_amount`` lacks to break even, never negative.
- ValidationError "Without a margin no order breaks even: the proportional cost must be below 100%." at save.
- The Analyst and the Controller prepare it, the Direction reads it from the menu «Pricing», the Responsible does not see it. It never writes a price or a price list.
"""

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from .a5_common import A5_DAY, A5Case

PRICING, LINE = "cmc.profit.pricing", "cmc.profit.pricing.line"


@tagged("post_install", "-at_install")
class TestFs0410Pricing(A5Case):
    """Kanthal: 44 % of margin, 1,000 per order, 2,000 per item not in stock. Customer objects are enough: only the rates count."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        customer = cls._a5_partner("Kanthal customer")
        cls.product = cls.env["product.product"].create({"name": "Heating wire", "list_price": 100.0})
        cls.standard = cls._a5_standard({cls.product: 56.0})
        cls._invoice(customer, [(cls.product, 150, 100.0, 0.0)], A5_DAY)
        cls._a5_activity("ORD", "Handle an order", 3000, layer="distribution")
        cls._a5_activity("NOSTOCK", "Buy an item not in stock", 4000, layer="distribution")
        obj = cls._a5_customer(customer)
        cls.abc = cls._a5_abc({"ORD": [(obj, 3)], "NOSTOCK": [(obj, 2)]})

    def setUp(self):
        super().setUp()
        self._need(PRICING, "name", "company_id", "profit_run_id", "proportional_pct", "margin_pct", "order_amount", "line_ids")
        self._need(LINE, "pricing_id", "name", "activity_ids", "order_cost", "break_even_amount", "surcharge_amount")

    def _pricing(self, user=None, **vals):
        run = self._a5_run(self.abc, cost_version_id=self.standard.id)
        order, no_stock = self.acts["ORD"].activity, self.acts["NOSTOCK"].activity
        return self.env(user=user or self.analyst)[PRICING].create({
            "name": "Orders 2026", "company_id": self.company.id, "profit_run_id": run.id, "order_amount": 2500.0, "line_ids": [
                Command.create({"name": "Not in stock", "activity_ids": [Command.set((order | no_stock).ids)]}),
                Command.create({"name": "In stock", "activity_ids": [Command.set(order.ids)]}),
            ], **vals,
        })

    def test_ac10_break_even_order(self):
        # FS-0410 AC-10: 3,000 / 0.44 = 6,818.18 and 1,000 / 0.44 = 2,272.73; the 56 % come from the run
        pricing = self._pricing().with_user(self.direction)
        self.assertAlmostEqual(pricing.proportional_pct, 56.0, places=2)
        self.assertAlmostEqual(pricing.margin_pct, 44.0, places=2)
        self.assertRecordValues(pricing.line_ids, [
            {"name": "Not in stock", "order_cost": 3000.0, "break_even_amount": 6818.18}, {"name": "In stock", "order_cost": 1000.0, "break_even_amount": 2272.73},
        ])

    def test_surcharge_of_a_small_order(self):
        # FS-0410 US-05 with FS-0408 AC-07: 2,500 not in stock lacks 1,900; from stock it earns 100, so no surcharge
        pricing = self._pricing()
        self.assertEqual(pricing.line_ids.mapped("surcharge_amount"), [1900.0, 0.0])
        pricing.order_amount = 1000.0
        self.assertEqual(pricing.line_ids.mapped("surcharge_amount"), [2560.0, 560.0])

    def test_margin_typed_by_hand(self):
        # FS-0410 AC-10 "given a margin of": another margin can be tried; without a margin nothing breaks even
        pricing = self._pricing(proportional_pct=50.0)
        self.assertEqual(pricing.line_ids.mapped("break_even_amount"), [6000.0, 2000.0])
        with self._refused(ValidationError, "no order breaks even"):
            pricing.proportional_pct = 100.0

    def test_no_price_is_written(self):
        # FS-0410 par. 12: the suite calculates, prices stay in Sales
        self._pricing()
        self.assertAlmostEqual(self.product.list_price, 100.0)

    def test_roles(self):
        # FS-0410 par. 3: the Direction finds «Pricing» in its menu and only reads; the Responsible and the other company see nothing
        pricing = self._pricing()
        Menu = self.env["ir.ui.menu"]
        visible = Menu.browse(Menu.with_user(self.direction)._visible_menu_ids()).sudo()
        self.assertIn(PRICING, {menu.action.res_model for menu in visible if menu.action and menu.action._name == "ir.actions.act_window"})
        with self.assertRaises(AccessError):
            pricing.with_user(self.direction).write({"order_amount": 1.0})
        with self.assertRaises(AccessError):
            pricing.with_user(self.responsible).read(["name"])
        env_b = self.env(user=self.cmc_user_b, context={"allowed_company_ids": self.company_b.ids})
        self.assertFalse(env_b[PRICING].search([("id", "=", pricing.id)]))
        self.assertTrue(self._pricing(user=self.controller).line_ids)

    def test_list_query_count(self):
        # access cost: rates are read once for the whole list of simulations
        def opened(count):
            pricings = self.env[PRICING].concat(*[self._pricing() for _index in range(count)])
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            pricings.line_ids.with_user(self.direction).read(["order_cost", "break_even_amount", "surcharge_amount"])
            return self.cr.sql_log_count - start

        small = opened(1)
        self.assertLessEqual(opened(8), small + 5)
