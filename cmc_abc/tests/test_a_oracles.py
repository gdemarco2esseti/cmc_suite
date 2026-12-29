"""Oracles of the ABC engine WITHOUT a model version: textbook figures that no change of the engine may move (DL-366, plan invariant 3).

Green on the engine of 29/12/2026, before the three lots that rework it. A red here is a regression of the companies that use no version.
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .a_engine_common import GAME_POOLS, GAME_RATES, EngineCases


@tagged("post_install", "-at_install")
class TestAbcOracles(EngineCases, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_company = cls.env["res.company"].create({"name": "CMC ABC oracles"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.e_company.ids))
        cls.e_plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]

    def _compute(self, vals):
        run = self.env["cmc.abc.run"].create(vals)
        run.action_compute()
        return run

    def _assert_conserved(self, run):
        """resources + direct = objects + sustaining + unused + unallocated, to the cent"""
        self.assertAlmostEqual(
            run.total_resource_cost + run.total_traced_cost,
            sum(r.amount - r.forwarded_amount for r in run.result_ids) + run.sustaining_cost + run.unused_capacity_cost + run.unallocated_amount, places=2,
        )

    # ---- GAME Company -----------------------------------------------------

    def test_game_company(self):
        # FS-0404 par. 8 (Bookboon): pools, rates, product cost and the 116,000,000 of the period
        game = self._e_game()
        run = self._compute(self._e_game_run_vals(game))
        for key, pool in GAME_POOLS.items():
            row = self._e_row(run, game.activities[key])
            self.assertAlmostEqual(row.total_cost, pool, places=2, msg=key)
            if key in GAME_RATES:
                self.assertAlmostEqual(row.rate, GAME_RATES[key], places=6, msg=key)
                self.assertAlmostEqual(row.charged_cost, pool, places=2, msg=key)
        self.assertRecordValues(run, [{
            "state": "done", "total_resource_cost": 33000000.0, "total_traced_cost": 83000000.0, "total_object_cost": 114005000.0,
            "sustaining_cost": 1995000.0, "unused_capacity_cost": 0.0, "unallocated_amount": 0.0, "unassigned_cost": 0.0, "compute_warning": False,
        }])
        self._assert_conserved(run)
        cap, glass = self._e_result(run, game.cap), self._e_result(run, game.glass)
        # the book says ...08.27 / ...91.73: the engine rounds market by market and both odd cents land on CAPlayer. Pinned as it is today
        self.assertAlmostEqual(cap.amount, 49406908.28, places=2)
        self.assertAlmostEqual(glass.amount, 64598091.72, places=2)
        self.assertAlmostEqual(cap.unit_cost, 54.90, places=2)
        self.assertAlmostEqual(glass.unit_cost, 58.73, places=2)

    def test_game_company_activity_amounts(self):
        # FS-0404 par. 8.3: every activity of the two products (campaign: see the cent of the test above)
        game = self._e_game()
        run = self._compute(self._e_game_run_vals(game))
        expected = {
            "robotics": (10172250.0, 12432750.0), "setup": (169583.33, 1865416.67), "support": (908.27, 999091.73), "design": (827500.0, 827500.0),
        }
        flows = self._e_flows(run, "object")
        for key, amounts in expected.items():
            for obj, amount in zip((game.cap, game.glass), amounts):
                flow = flows.filtered(lambda f, key=key, obj=obj: f.source_activity_id == game.activities[key] and f.target_object_id == obj)
                self.assertAlmostEqual(flow.amount, amount, places=2, msg=key)
        for obj, amount in ((game.cap, 1236666.68), (game.glass, 2473333.32)):
            campaign = sum(flows.filtered(lambda f, obj=obj: f.source_object_id and f.target_object_id == obj).mapped("amount"))
            self.assertAlmostEqual(campaign, amount, places=2, msg="campaign")

    # ---- practical capacity -----------------------------------------------

    def test_k1_order_desk(self):
        # FS-0405 par. 8.2 (Kaplan & Cooper): 280,000 / 5,000 orders = 56; 3,800 used, 1,200 unused
        desk = self._e_desk(cost=280000)
        run = self._compute(self._e_desk_run_vals(desk, (2850, 950), capacity=5000))
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "total_cost": 280000.0, "used_qty": 3800.0, "practical_capacity": 5000.0, "rate": 56.0, "charged_cost": 212800.0, "unused_cost": 67200.0,
        }])
        self.assertAlmostEqual(self._e_result(run, desk.first).amount, 159600.0, places=2)
        self.assertAlmostEqual(self._e_result(run, desk.second).amount, 53200.0, places=2)
        self.assertAlmostEqual(run.unused_capacity_cost, 67200.0, places=2)
        self._assert_conserved(run)

    def test_k1_without_capacity_the_rate_follows_the_volume(self):
        # FS-0405 par. 8.1: without a capacity the 280,000 fall on the 4,000 orders, 70 each
        desk = self._e_desk(cost=280000)
        run = self._compute(self._e_desk_run_vals(desk, (3000, 1000)))
        self.assertRecordValues(self._e_row(run, desk.activity), [{"rate": 70.0, "charged_cost": 280000.0, "unused_cost": 0.0}])

    def test_k1_above_capacity_is_refused(self):
        # DL-366: without a model version a use above the practical capacity stays an error
        desk = self._e_desk(cost=280000)
        run = self.env["cmc.abc.run"].create(self._e_desk_run_vals(desk, (5000, 300), capacity=5000))
        with self.assertRaisesRegex(UserError, "Handle the customer order"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_k2_growing_demand(self):
        # FS-0405 par. 8.3: 120,000 / 400,000 units = 0.30 whatever the demand of the year
        desk = self._e_desk("Run the machine", "EK2", day=date(2028, 6, 15), cost=120000, level="unit")
        for demand, used, unused in ((100000, 30000.0, 90000.0), (200000, 60000.0, 60000.0), (400000, 120000.0, 0.0)):
            run = self._compute(self._e_desk_run_vals(desk, (demand, 0), capacity=400000, date_to=date(2028, 12, 31)))
            self.assertRecordValues(self._e_row(run, desk.activity), [{"rate": 0.3, "charged_cost": used, "unused_cost": unused}])
            self._assert_conserved(run)

    def test_maintenance_center_fixed_and_variable(self):
        # FS-0405 par. 8.4 (Cinquini): 2,400 fixed on 120 h, 10 an hour variable; 80 h used
        desk = self._e_desk("Maintain the machines", "EMN", cost=2400, variable=800, level="unit", mtype="duration")
        run = self._compute(self._e_desk_run_vals(desk, (60, 20), capacity=120))
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "fixed_rate": 20.0, "variable_rate": 10.0, "rate": 30.0, "charged_cost": 2400.0, "unused_cost": 800.0,
        }])
        self.assertAlmostEqual(self._e_result(run, desk.first).amount, 1800.0, places=2)
        self.assertAlmostEqual(self._e_result(run, desk.second).amount, 600.0, places=2)
        self._assert_conserved(run)

    def test_reciprocal_activities_are_refused(self):
        # DL-366: two activities that serve each other stay an error for who uses no model version
        first, second = self._e_desk("Maintain", "ER1", cost=10000), self._e_desk("Run the computers", "ER2", cost=5000)
        vals = self._e_desk_run_vals(first, (80, 0))
        vals["resource_line_ids"] += self._e_desk_run_vals(second, (0, 0))["resource_line_ids"]
        vals["line_ids"] += [
            self._e_edge(first.activity, second.activity, 20), self._e_edge(second.activity, first.activity, 10),
            self._e_edge(second.activity, second.first, 90),
        ]
        run = self.env["cmc.abc.run"].create(vals)
        with self.assertRaisesRegex(UserError, "Maintain"):
            run.action_compute()
