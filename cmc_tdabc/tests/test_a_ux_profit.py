"""Profitability and pricing of a timed activity: the rate is per minute, an order or an execution is worth the average minutes of a document."""
from odoo import Command
from odoo.tests.common import tagged

from .a_common import JAN_FROM, JAN_TO, TimeCase


@tagged("post_install", "-at_install")
class TestUxTimedProfitability(TimeCase):
    @classmethod
    def _t_build(cls):
        cls.pick = cls._t_activity("Pick", "UXP-PICK", cost_level="customer")

    def setUp(self):
        super().setUp()
        self._need("cmc.profit.run")

    def _profit(self):
        # 3 documents of 2 pieces at 1 minute: 2 for customer A, 1 for customer B
        self._t_equation(self.pick, terms=[self._t_quantity(1.0)])
        self._t_jobs("Pick", count=2, quantity=2)
        self._t_jobs("Pick", count=1, quantity=2, partner=self.customer_b)
        abc = self._t_run()
        self._t_approve()
        abc.with_user(self.controller).action_cmc_confirm()
        run = self.env(user=self.analyst)["cmc.profit.run"].create({
            "name": "Timed", "company_id": self.company_a.id, "date_from": JAN_FROM, "date_to": JAN_TO, "abc_run_id": abc.id,
            "statement_method": "abc", "full_service_cost": True,
        })
        run.action_compute()
        return abc, run

    def test_pricing_and_full_service_cost_of_one_execution(self):
        abc, run = self._profit()
        row = abc.activity_cost_ids.filtered(lambda r: r.activity_id == self.pick)
        one = 2.0 * row.rate
        self.assertAlmostEqual(run.full_service_ids.abc_cost, one, places=2)
        pricing = self.env(user=self.analyst)["cmc.profit.pricing"].create({
            "name": "Timed", "company_id": self.company_a.id, "profit_run_id": run.id, "proportional_pct": 50.0,
            "line_ids": [Command.create({"name": "Order", "activity_ids": [Command.set(self.pick.ids)]})],
        })
        self.assertAlmostEqual(pricing.line_ids.order_cost, one, places=2)

    def test_documents_of_the_customer(self):
        abc, run = self._profit()
        line = run.activity_line_ids.filtered(lambda r: r.partner_id == self.customer_a)
        self.assertEqual((line.unit, line.can_open), ("min", True))
        action = line.action_cmc_open_documents()
        self.assertEqual(action["res_model"], "account.analytic.line")
        opened = self.env["account.analytic.line"].search(action["domain"])
        mine = abc.time_cost_ids.filtered(lambda cost: cost.cost_object_id == self.obj_a)
        self.assertEqual(sorted(opened.ids), sorted(mine.mapped("document_id")))
        self.assertEqual(len(opened), 2)
