"""TS-009 T6 — the full cost of a company in JPY (no decimals) is in whole yen and conserves the pool.

Center Z (final) closes 1.000 ¥ of indirect cost; three products consume 1 hour each. In EUR the quotas would
be 333,33 / 333,33 / 333,34; in yen they must be 334 / 333 / 333, summing to 1.000, and every cost level
(prime, indirect, industrial) is a whole yen.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

from .produced_common import produced_measure


@tagged("post_install", "-at_install")
class TestTs009CostingCurrency(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.jpy = cls.env.ref("base.JPY")
        cls.jpy.active = True
        cls.company = cls.env["res.company"].create({"name": "CMC TS-009 JPY costing", "currency_id": cls.jpy.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        plan = (
            cls.env["account.analytic.plan"]
            .search([("parent_id", "=", False)])
            .filtered(lambda p: p._column_name() == "account_id")[:1]
        )
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "Hours", "code": "TS9JH", "company_id": cls.company.id})
        cls.z = cls.env["account.analytic.account"].create(
            {"name": "TS9 JPY Z", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.env["account.analytic.line"].create({
            "name": "ts009 indirect", "account_id": cls.z.id, "amount": -1000.0, "date": date(2026, 6, 15),
            "company_id": cls.company.id, "cmc_behavior": "fixed", "cmc_directness": "indirect",
        })
        cls.closing = cls.env["cmc.closing.run"].create({
            "name": "June closing", "method": "direct", "company_id": cls.company.id,
            "date_from": date(2026, 6, 1), "date_to": date(2026, 6, 30),
        })
        cls.closing.action_compute()
        cls.products = cls.env["product.product"].create([{"name": "TS9 JPY P%s" % i} for i in (1, 2, 3)])
        for product in cls.products:
            product.with_company(cls.company).standard_price = 50.0
        cls.produced = produced_measure(cls.env, cls.products, date(2026, 6, 15), company=cls.company)
        cls.costing = cls.env["cmc.costing.run"].create({
            "name": "June costing", "company_id": cls.company.id, "closing_run_id": cls.closing.id,
            "date_from": date(2026, 6, 1), "date_to": date(2026, 6, 30), "base": "multiple",
            "produced_measure_id": cls.produced.id,
            "product_ids": [(6, 0, cls.products.ids)],
            "line_ids": [
                (0, 0, {"center_id": cls.z.id, "product_id": p.id, "driver_id": cls.driver.id, "driver_qty": 1})
                for p in cls.products
            ],
        })
        cls.costing.action_compute()

    def test_t6_run_in_company_currency(self):
        self.assertEqual(self.jpy.rounding, 1.0)
        self.assertEqual(self.costing.currency_id, self.jpy)

    def test_t6_indirect_split_in_whole_yen_and_conserved(self):
        indirect = self.costing.result_ids.mapped("cost_indiretto")
        self.assertEqual(sorted(indirect), [333.0, 333.0, 334.0])
        self.assertEqual(sum(indirect), 1000.0)
        quotas = self.costing.result_ids.quota_ids.mapped("amount")
        self.assertEqual(sum(quotas), 1000.0)
        self.assertTrue(all(self.jpy.is_zero(q - round(q)) for q in quotas))

    def test_t6_every_level_in_whole_yen(self):
        self.assertEqual(len(self.costing.result_ids), 3)
        for result in self.costing.result_ids:
            with self.subTest(product=result.product_id.name):
                self.assertEqual(result.cost_primo, 50.0)
                self.assertEqual(result.cost_industriale, result.cost_primo + result.cost_indiretto)
                for field in ("cost_primo", "cost_indiretto", "cost_industriale"):
                    self.assertTrue(self.jpy.is_zero(result[field] - round(result[field])), "%s is not whole yen" % field)
