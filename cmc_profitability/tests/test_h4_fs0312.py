"""Lot H4 / FS-0312 - layered profitability of customers, channels, areas and agents (red tests).

The CONTRACT and the five-customer case are in ``h4_common.py``. One test per acceptance criterion, named after it, then the
rules of section 11 and the errors of 7.2 no criterion covers, then security (acting ``with_user``) and access cost.
The runs are created and computed by the CMC analyst (``cmc_user``), the role the spec names.

Where the lot departs from the letter of the spec (decided by the architecture):
- AC-03: the figure to reconcile with is the cost base of the span, not a direct costing run;
- AC-10: the missing source blocks, as in the spec; ``without_service_costs`` on the run is the only way out.
"""

import re
from datetime import date

from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .common import D_FROM
from .h4_common import CUSTOMERS, Y_DAY, H4Case

MISMATCH = "do not match the costs of the period"
TOLERANCE = 5


def _amounts(message):
    """The numbers of a message without thousands separators: "250,000.00" -> 250000."""
    plain = re.sub(r"(?<=\d)[.,\s\u00a0\u202f'](?=\d{3}(?!\d))", "", message)
    return {round(float(number)) for number in re.findall(r"\d+(?:\.\d+)?", plain)}


@tagged("post_install", "-at_install")
class TestH4LayeredProfitability(H4Case):
    # ---- section 10: acceptance criteria --------------------------------------

    def test_ac01_customer_margin(self):
        # FS-0312 AC-01: the customer margin stops at the cost to serve; no channel cost on a customer
        run = self._h4_run()
        self.assertRecordValues(self._rows(run), [
            {"revenue": 400000.0, "customer_profit": 130000.0, "channel_cost": 0.0},
            {"revenue": 300000.0, "customer_profit": 65000.0, "channel_cost": 0.0},
            {"revenue": 250000.0, "customer_profit": 25000.0, "channel_cost": 0.0},
            {"revenue": 150000.0, "customer_profit": -10000.0, "channel_cost": 0.0},
            {"revenue": 100000.0, "customer_profit": -25000.0, "channel_cost": 0.0},
        ])

    def test_ac02_layers_of_a_customer(self):
        # FS-0312 AC-02: C5 30,000 -> -5,000 after distribution -> -25,000 (-25.0%); the other rows of the table of section 7
        self._require("cmc.profit.customer", "distribution_cost", "distribution_margin", "service_cost", "customer_margin_pct")
        run = self._h4_run()
        self.assertRecordValues(self._rows(run), [
            {"variable_cost": -240000.0, "product_margin": 160000.0, "distribution_cost": -20000.0, "distribution_margin": 140000.0,
             "service_cost": -10000.0, "cost_to_serve": -30000.0, "served_margin": 130000.0},
            {"variable_cost": -195000.0, "product_margin": 105000.0, "distribution_cost": -25000.0, "distribution_margin": 80000.0,
             "service_cost": -15000.0, "cost_to_serve": -40000.0, "served_margin": 65000.0},
            {"variable_cost": -150000.0, "product_margin": 100000.0, "distribution_cost": -45000.0, "distribution_margin": 55000.0,
             "service_cost": -30000.0, "cost_to_serve": -75000.0, "served_margin": 25000.0},
            {"variable_cost": -105000.0, "product_margin": 45000.0, "distribution_cost": -30000.0, "distribution_margin": 15000.0,
             "service_cost": -25000.0, "cost_to_serve": -55000.0, "served_margin": -10000.0},
            {"variable_cost": -70000.0, "product_margin": 30000.0, "distribution_cost": -35000.0, "distribution_margin": -5000.0,
             "service_cost": -20000.0, "cost_to_serve": -55000.0, "served_margin": -25000.0},
        ])
        for code, pct in (("C1", 32.5), ("C2", 21.67), ("C3", 10.0), ("C4", -6.67), ("C5", -25.0)):
            self.assertAlmostEqual(self._row(run, code).customer_margin_pct, pct, places=2, msg=code)

    def test_ac03_total_reconciles_with_the_cost_base(self):
        # FS-0312 AC-03: 185,000 - 55,000 - 50,000 = 80,000 = contribution 440,000 - 360,000 of ledger cost
        self._require("cmc.profit.run", "distribution_cost_total", "service_cost_total", "reconciled_profit")
        run = self._h4_run()
        self.assertAlmostEqual(sum(run.customer_ids.mapped("customer_profit")), 185000.0)
        self.assertRecordValues(run, [{
            "revenue_total": 1200000.0, "variable_cost_total": -760000.0, "distribution_cost_total": -155000.0,
            "service_cost_total": -100000.0, "cost_to_serve_total": -255000.0, "channel_cost_total": -55000.0,
            "business_sustaining_cost": -50000.0, "operating_profit": 80000.0, "ledger_cost": -360000.0, "unassigned_cost": 0.0,
            "reconciled_profit": 80000.0,
        }])
        self._assert_statement(
            run, revenue=1200000.0, variable_cost=-760000.0, product_margin=440000.0, distribution_cost=-155000.0,
            distribution_margin=285000.0, service_cost=-100000.0, customer_margin=185000.0, channel_cost=-55000.0,
            business_sustaining_cost=-50000.0, operating_profit=80000.0, unassigned_cost=0.0, reconciled_profit=80000.0,
        )

    def test_ac04_service_costs_not_conserved_block(self):
        # FS-0312 AC-04: 250,000 on the customers of the 255,000 of the service activities -> blocked, nothing written
        self._require("cmc.abc.activity", "cmc_profit_layer")
        abc = self._h4_abc_run("ABC-2026 leaking", c5_calls=15, ecommerce_calls=5)
        served = sum(r.amount for r in abc.result_ids if r.cost_object_id.object_type == "customer")
        self.assertAlmostEqual(served, 250000.0, msg="guard: the ABC run serves 250,000 to the customers")
        run = self._h4_run(compute=False, abc_run_id=abc.id)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        message = str(caught.exception)
        self.assertIn(MISMATCH, message)
        self.assertLessEqual({250000, 255000, 5000}, _amounts(message))
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.customer_ids)

    def test_ac05_channel_dimension(self):
        # FS-0312 AC-05: Direct 220,000 -> 190,000; E-commerce -35,000 -> -60,000 after the costs of the channel
        run = self._h4_run().with_user(self.direction_user)
        rows = {row.channel_value_id: row for row in run.channel_ids}
        self.assertRecordValues(rows[self.direct] | rows[self.ecommerce], [
            {"revenue": 950000.0, "served_margin": 220000.0, "channel_cost": -30000.0, "channel_margin": 190000.0},
            {"revenue": 250000.0, "served_margin": -35000.0, "channel_cost": -25000.0, "channel_margin": -60000.0},
        ])

    def test_ac05_area_dimension(self):
        # FS-0312 AC-05 / US-03: the same layers by area (state, or country when the customer has no state)
        self._require("cmc.profit.run", "area_ids")
        run = self._h4_run().with_user(self.direction_user)
        rows = {(row.country_id, row.country_state_id): row for row in run.area_ids}
        no_state = self.env["res.country.state"]
        self.assertEqual(set(rows), {(self.italy, self.milan), (self.italy, self.rome), (self.switzerland, no_state)})
        self.assertRecordValues(rows[self.italy, self.milan] | rows[self.italy, self.rome] | rows[self.switzerland, no_state], [
            {"revenue": 650000.0, "product_margin": 260000.0, "distribution_cost": -65000.0, "service_cost": -40000.0,
             "served_margin": 155000.0, "capital_charge": -14000.0, "economic_profit": 141000.0},
            {"revenue": 450000.0, "product_margin": 150000.0, "distribution_cost": -55000.0, "service_cost": -40000.0,
             "served_margin": 55000.0, "capital_charge": -9000.0, "economic_profit": 46000.0},
            {"revenue": 100000.0, "product_margin": 30000.0, "distribution_cost": -35000.0, "service_cost": -20000.0,
             "served_margin": -25000.0, "capital_charge": -3000.0, "economic_profit": -28000.0},
        ])

    def test_ac05_agent_dimension(self):
        # FS-0312 AC-05 / US-03: the same layers by agent (the salesperson of the invoices)
        self._require("cmc.profit.run", "agent_ids")
        run = self._h4_run().with_user(self.direction_user)
        rows = {row.salesperson_id: row for row in run.agent_ids}
        self.assertEqual(set(rows), {self.salesperson_1, self.salesperson_2})
        self.assertRecordValues(rows[self.salesperson_1] | rows[self.salesperson_2], [
            {"revenue": 700000.0, "product_margin": 265000.0, "distribution_cost": -45000.0, "distribution_margin": 220000.0,
             "service_cost": -25000.0, "served_margin": 195000.0, "capital_charge": -11000.0, "economic_profit": 184000.0},
            {"revenue": 500000.0, "product_margin": 175000.0, "distribution_cost": -110000.0, "distribution_margin": 65000.0,
             "service_cost": -75000.0, "served_margin": -10000.0, "capital_charge": -15000.0, "economic_profit": -25000.0},
        ])

    def test_ac06_whale_curve(self):
        # FS-0312 AC-06: cumulative customer margin over the operating profit, peak after C3, arrival 100%
        run = self._h4_run()
        rows = self._rows(run)
        self.assertEqual(rows.mapped("rank"), [1, 2, 3, 4, 5])
        self.assertEqual([row.cumulative_profit for row in rows], [130000.0, 195000.0, 220000.0, 210000.0, 185000.0])
        self.assertEqual([round(row.cumulative_profit_pct, 2) for row in rows], [162.5, 243.75, 275.0, 262.5, 231.25])
        self.assertRecordValues(run, [{"whale_peak": 220000.0, "whale_total": 185000.0, "whale_unrealized": 35000.0}])
        self.assertTrue(hasattr(run, "_cmc_whale_points"), "H4 contract: missing cmc.profit.run._cmc_whale_points()")
        points = run.with_user(self.direction_user)._cmc_whale_points()
        self.assertEqual([round(point["pct"], 2) for point in points], [162.5, 243.75, 275.0, 262.5, 231.25, 100.0])
        self.assertEqual([point["partner_id"] for point in points], [*rows.partner_id.ids, False])
        self.assertAlmostEqual(points[-1]["cumulative_profit"], 80000.0)

    def test_ac07_matrix(self):
        # FS-0312 AC-07: thresholds 36.7% and 21.25% -> Passive, Cheap, Savvy, Aggressive, Aggressive
        run = self._h4_run().with_user(self.direction_user)
        self.assertAlmostEqual(run.quadrant_margin_threshold, 36.67, places=2)
        self.assertAlmostEqual(run.quadrant_cost_threshold, 21.25, places=2)
        rows = self._rows(run)
        self.assertEqual([round(row.net_margin_pct, 1) for row in rows], [40.0, 35.0, 40.0, 30.0, 30.0])
        self.assertEqual([round(row.cost_to_serve_pct, 1) for row in rows], [7.5, 13.3, 30.0, 36.7, 55.0])
        labels = dict(rows._fields["quadrant"]._description_selection(self.env))
        self.assertEqual([labels[row.quadrant].split(" ")[0] for row in rows], ["Passive", "Cheap", "Savvy", "Aggressive", "Aggressive"])

    def test_ac08_capital_charge_and_economic_profit(self):
        # FS-0312 AC-08: 8% on the receivables -> C3 25,000 - 8,000 = 17,000; total 26,000; Economic Profit 54,000
        run = self._h4_run()
        self.assertRecordValues(self._rows(run), [
            {"receivable_balance": 75000.0, "capital_charge": -6000.0, "economic_profit": 124000.0},
            {"receivable_balance": 62500.0, "capital_charge": -5000.0, "economic_profit": 60000.0},
            {"receivable_balance": 100000.0, "capital_charge": -8000.0, "economic_profit": 17000.0},
            {"receivable_balance": 50000.0, "capital_charge": -4000.0, "economic_profit": -14000.0},
            {"receivable_balance": 37500.0, "capital_charge": -3000.0, "economic_profit": -28000.0},
        ])
        self.assertRecordValues(run, [{"capital_charge_total": -26000.0, "economic_profit": 54000.0}])
        self._assert_statement(run, capital_charge=-26000.0, economic_profit=54000.0)

    def test_ac09_simplified_drivers(self):
        # FS-0312 AC-09: without ABC the pools go on the orders and the deliveries, and the header says so
        run = self._h4_run(abc_run_id=False, service_pool_ids=self._driver_pools())
        self.assertEqual(run.service_cost_source, "drivers")
        self.assertEqual(
            run.service_cost_method, "Service costs from simplified drivers (number of orders, number of deliveries), not from ABC")
        self.assertEqual(self._rows(run).mapped("distribution_cost"), [-20000.0, -25000.0, -45000.0, -30000.0, -35000.0])
        # the 205,000 of service, channels and management no layer takes stay on their own row: 285,000 - 205,000 = 80,000
        self.assertRecordValues(run, [{
            "cost_to_serve_total": -155000.0, "assigned_cost": -155000.0, "operating_profit": 285000.0,
            "unassigned_cost": -205000.0, "reconciled_profit": 80000.0,
        }])

    def test_ac09_method_in_the_header_of_the_form(self):
        # FS-0312 AC-09 / section 11 "the report always declares the source": the form of the run shows method and warning
        arch = etree.fromstring(self.env["cmc.profit.run"].with_user(self.direction_user).get_view(view_type="form")["arch"])
        shown = {node.get("name") for node in arch.iter("field")}
        self.assertLessEqual({"service_cost_method", "compute_warning", "reconciled_profit", "unassigned_cost"}, shown)

    def test_ac10_missing_source_blocks(self):
        # FS-0312 AC-10: neither ABC nor drivers -> blocked; "without service costs" computes the product margins and says so
        run = self._h4_run(compute=False, abc_run_id=False)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn("The source of the service costs is missing", str(caught.exception))
        self.assertEqual(run.state, "draft")
        run.without_service_costs = True
        run.action_compute()
        self.assertEqual((run.state, run.service_cost_source), ("done", "none"))
        self.assertEqual(run.service_cost_method, "Without service costs: product margins only")
        self.assertIn("The source of the service costs is missing", run.compute_warning)
        self.assertRecordValues(run, [{"cost_to_serve_total": 0.0, "unassigned_cost": -360000.0, "reconciled_profit": 80000.0}])

    def test_ac11_caution_label_on_the_curve(self):
        # FS-0312 AC-11: the point of C5 says "new" and the hint asks to judge it over its life cycle; frozen with the result
        self._require("res.partner", "cmc_caution_label")
        self._require("cmc.profit.customer", "caution_label", "caution_hint")
        self.partners["C5"].cmc_caution_label = "new"
        run = self._h4_run()
        self.partners["C5"].cmc_caution_label = "strategic"
        rows = self._rows(run).with_user(self.direction_user)
        self.assertEqual(rows.mapped("caution_label"), ["none", "none", "none", "none", "new"])
        self.assertIn("life cycle", rows[4].caution_hint)
        self.assertFalse(rows[0].caution_hint)
        points = {point["partner_id"]: point for point in run.with_user(self.direction_user)._cmc_whale_points()}
        self.assertEqual(points[self.partners["C5"].id]["caution_label"], "new")
        for xmlid in ("view_cmc_profit_customer_whale_list", "view_cmc_profit_customer_list"):
            with self.subTest(view=xmlid):
                view = self.env.ref("cmc_profitability.%s" % xmlid)
                arch = etree.fromstring(self.env["cmc.profit.customer"].with_user(self.direction_user).get_view(view.id, "list")["arch"])
                self.assertIn("caution_label", [node.get("name") for node in arch.iter("field")])

    def test_ac12_responsible_of_a_channel(self):
        # FS-0312 AC-12: the Responsible of E-commerce sees C4, C5 and -35,000; no sustaining cost, no operating profit
        run = self._h4_run()
        self._own(profit_channel_ids=self.ecommerce)
        rows = self._seen("cmc.profit.customer", run)
        self.assertEqual(rows.partner_id, self.partners["C4"] | self.partners["C5"])
        self.assertEqual({row.partner_id: row.customer_profit for row in rows},
                         {self.partners["C4"]: -10000.0, self.partners["C5"]: -25000.0})
        channel = self._seen("cmc.profit.channel", run)
        self.assertEqual(channel.channel_value_id, self.ecommerce)
        self.assertAlmostEqual(channel.served_margin, -35000.0)
        with self.assertRaises(AccessError):
            run.with_user(self.responsible).read(["business_sustaining_cost", "operating_profit"])
        with self.assertRaises(AccessError):
            self._statement(run.with_user(self.responsible))

    # ---- section 7.2 and 11: errors and rules -----------------------------------

    def test_customer_without_revenue_keeps_its_row(self):
        # FS-0312 7.2: a customer with service costs and no sale has its negative row, no error, no division by zero
        pools = [self._driver_pools()[0]]
        idle = self.env["res.partner"].create({"name": "H4 C6", "is_company": True})
        self._h4_measure(self.n_orders, self._h4_customer_object(idle), 55)
        run = self._h4_run(abc_run_id=False, service_pool_ids=pools)
        self.assertRecordValues(self._customer(run, idle), [{
            "revenue": 0.0, "distribution_cost": -27500.0, "customer_profit": -27500.0, "customer_margin_pct": 0.0, "rank": 6,
            "quadrant": "aggressive",
        }])
        self.assertAlmostEqual(run.cost_to_serve_total, -55000.0)

    def test_pool_without_measures_blocks(self):
        # FS-0312 section 11 (conservation): a pool whose driver counts nothing would lose its cost -> 0 against 100,000
        self._driver_pools()
        silent = self._driver("H4NIL", "transaction")
        run = self._h4_run(compute=False, abc_run_id=False, service_pool_ids=[self._pool(silent, "service", "SRV")])
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn(MISMATCH, str(caught.exception))
        self.assertLessEqual({0, 100000}, _amounts(str(caught.exception)))
        self.assertEqual(run.state, "draft")

    def test_center_in_two_pools_refused(self):
        # FS-0312 section 8.3 "no cost created": the same center in two pools would be charged twice
        self._driver_pools()
        with self.assertRaises(UserError):
            self._h4_run(abc_run_id=False, service_pool_ids=[
                self._pool(self.n_orders, "distribution", "ORD"), self._pool(self.n_deliveries, "distribution", "ORD", "DEL"),
            ])

    def test_abc_wins_over_the_pools(self):
        # FS-0312 7.2: the simplified drivers are the fallback of a missing ABC run, never a second charge
        run = self._h4_run(service_pool_ids=self._driver_pools())
        self.assertEqual(run.service_cost_source, "abc")
        self.assertEqual(run.service_cost_method, "Service costs from the ABC run ABC-2026")
        self.assertRecordValues(run, [{"cost_to_serve_total": -255000.0, "operating_profit": 80000.0}])

    def test_pools_locked_on_a_computed_run(self):
        # AD-001: the pools are an input of the run: a computed run refuses the change
        run = self._h4_run(abc_run_id=False, service_pool_ids=self._driver_pools())
        with self.assertRaises(UserError):
            run.service_pool_ids[0].layer = "service"

    def test_source_of_another_period_refused(self):
        # FS-0312 section 11 "the sources refer to the same period": an ABC run outside the span is refused (regression guard)
        run = self._h4_run(compute=False, abc_run_id=self.abc_run.id)
        self.assertEqual(self.abc_run.date_from, D_FROM, "guard: the WP09 ABC run is of March 2027")
        with self.assertRaises(UserError):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_unassigned_cost_is_its_own_row(self):
        # FS-0312 AC-03 / plan invariant: a cost no layer takes is shown apart, never inside a customer or the operating profit
        self._require("cmc.profit.run", "reconciled_profit")
        self._cost(self._center("H4 forgotten"), 7000, day=Y_DAY)
        run = self._h4_run()
        self.assertRecordValues(run, [{"operating_profit": 80000.0, "unassigned_cost": -7000.0, "reconciled_profit": 73000.0}])
        self._assert_statement(run, operating_profit=80000.0, unassigned_cost=-7000.0, reconciled_profit=73000.0)
        self.assertAlmostEqual(run.reconciled_profit, run.contribution_total + run.ledger_cost)

    def _product_cost(self, center, cost):
        """A variable cost of a product booked in the cost base (what a production posting leaves there)."""
        self._cost(center, cost, day=Y_DAY, behavior="variable").product_id = self.products["PA"]

    def test_booked_variable_cost_replaces_the_standard_one(self):
        # decision on double counting: 740,000 booked on a center nobody reads -> 1,200,000 - 1,100,000 = 100,000
        self._product_cost(self._center("H4 workshop"), 740000)
        run = self._h4_run()
        self.assertRecordValues(run, [{
            "operating_profit": 80000.0, "ledger_cost": -1100000.0, "booked_variable_cost": -740000.0, "unassigned_cost": 0.0,
            "reconciled_profit": 100000.0,
        }])
        self._assert_statement(run, variable_cost_adjustment=20000.0, unassigned_cost=0.0, reconciled_profit=100000.0)
        self.assertIn("booked cost", run.variable_cost_method)

    def test_no_booked_variable_cost_keeps_the_standard_one(self):
        # decision on double counting: nothing booked -> no adjustment row, and the header says so
        run = self._h4_run()
        self.assertAlmostEqual(run.booked_variable_cost, 0.0)
        self.assertNotIn("variable_cost_adjustment", self._statement(run))
        self.assertIn("no booked variable product cost", run.variable_cost_method)

    def test_product_cost_read_by_the_abc_is_not_booked(self):
        # decision on double counting: the line sits on a center of the ABC run -> counted there (sustaining), once
        self._product_cost(self.centers["GEN"], 10000)
        self.h4_abc.action_reset_to_draft()
        self.h4_abc.action_compute()
        run = self._h4_run()
        self.assertRecordValues(run, [{
            "business_sustaining_cost": -60000.0, "operating_profit": 70000.0, "booked_variable_cost": 0.0, "unassigned_cost": 0.0,
            "reconciled_profit": 70000.0,
        }])
        self.assertNotIn("variable_cost_adjustment", self._statement(run))

    def test_supplier_activity_in_the_reconciliation(self):
        # plan invariant "every cost is counted once", on the WP09 case: 295 - 200 (suppliers) - 160 (unassigned) = 2040 - 2105
        self._require("cmc.profit.run", "supplier_activity_total", "reconciled_profit")
        run = self._run()
        self.assertRecordValues(run, [{
            "operating_profit": 295.0, "supplier_activity_total": -200.0, "unassigned_cost": -160.0, "reconciled_profit": -65.0,
        }])
        self._assert_statement(run, off_invoice=-100.0, product_sustaining=-340.0, customer_margin=700.0, channel_cost=-200.0,
                               supplier_activity=-200.0, reconciled_profit=-65.0)

    def test_channel_cost_without_customers_stays_on_the_channel(self):
        # FS-0312 section 2: the cost of a channel belongs to the channel, sales or not (it used to end up unassigned)
        self.partners["C4"].cmc_attribute_value_ids = [Command.set(self.direct.ids)]
        self.partners["C5"].cmc_attribute_value_ids = [Command.set(self.direct.ids)]
        run = self._h4_run()
        row = run.channel_ids.filtered(lambda r: r.channel_value_id == self.ecommerce)
        self.assertRecordValues(row, [{"revenue": 0.0, "served_margin": 0.0, "channel_cost": -25000.0, "channel_margin": -25000.0}])
        self.assertRecordValues(run, [{"operating_profit": 80000.0, "unassigned_cost": 0.0}])

    def test_sustaining_cost_on_no_object(self):
        # FS-0312 section 11: business-sustaining cost is never charged to a customer, channel, area or agent
        self._require("cmc.profit.run", "area_ids", "agent_ids")
        run = self._h4_run()
        for name in ("customer_ids", "channel_ids", "area_ids", "agent_ids"):
            with self.subTest(dimension=name):
                self.assertAlmostEqual(sum(run[name].mapped("served_margin")), 185000.0)

    def test_dimensions_close_with_unassigned_revenue(self):
        # US-02 / US-03 on the WP09 case (off-invoice amounts, revenue without customer or agent): each dimension sums to 700
        self._require("cmc.profit.run", "area_ids", "agent_ids")
        run = self._run()
        for name in ("customer_ids", "channel_ids", "area_ids", "agent_ids"):
            with self.subTest(dimension=name):
                self.assertAlmostEqual(sum(run[name].mapped("served_margin")), 700.0)
                self.assertAlmostEqual(sum(run[name].mapped("revenue")), 3500.0)

    def test_customer_shared_by_two_agents(self):
        # US-03: C2 (WP09, cost to serve 200) sells 1,000 with each agent -> 100 each, on top of C1 300 and C3 500
        self._require("cmc.profit.run", "agent_ids")
        self._invoice(self.c2, [(self.p1, 10, 100.0, 0.0)], date(2027, 3, 16), user=self.salesperson_1)
        run = self._run()
        cost = {row.salesperson_id: row.cost_to_serve for row in run.agent_ids}
        self.assertAlmostEqual(cost[self.salesperson_1], -400.0)
        self.assertAlmostEqual(cost[self.salesperson_2], -600.0)
        self.assertEqual(self._customer(run, self.c2).salesperson_ids, self.salesperson_1 | self.salesperson_2)

    def test_activity_without_layer_is_service(self):
        # plan invariant "who configures nothing keeps the figures": WP09 activities have no layer -> all of it is service
        self._require("cmc.profit.customer", "distribution_cost", "service_cost")
        run = self._run()
        self.assertRecordValues(self._customer(run, self.c1) | self._customer(run, self.c2) | self._customer(run, self.c3), [
            {"distribution_cost": 0.0, "service_cost": -300.0, "customer_profit": 490.0, "channel_cost": 0.0},
            {"distribution_cost": 0.0, "service_cost": -200.0, "customer_profit": 300.0, "channel_cost": 0.0},
            {"distribution_cost": 0.0, "service_cost": -500.0, "customer_profit": -290.0, "channel_cost": 0.0},
        ])
        self.assertAlmostEqual(run.operating_profit, 295.0)

    def test_curve_without_operating_profit(self):
        # AC-06, edge: on a loss the percentages would turn upside down -> 0, the curve in amounts stays
        self._cost(self.centers["GEN"], 100000, day=Y_DAY)
        self.h4_abc.action_reset_to_draft()
        self.h4_abc.action_compute()
        run = self._h4_run()
        self.assertAlmostEqual(run.operating_profit, -20000.0)
        rows = self._rows(run)
        self.assertEqual(rows.mapped("cumulative_profit"), [130000.0, 195000.0, 220000.0, 210000.0, 185000.0])
        self.assertEqual([row.cumulative_profit_pct for row in rows], [0.0] * 5)

    def test_direct_costing_by_customer_keeps_channels_common(self):
        # DC-02 on the new layers: specific = cost to serve of the customer; channels and sustaining are common (105,000)
        run = self._h4_run()
        statement = run.action_cmc_generate_direct_costing(dimension="customer")
        self.assertRecordValues(statement, [{"common_fixed_cost": 105000.0, "operating_result": 80000.0}])
        line = statement.line_ids.filtered(lambda ln: ln.name == self.partners["C4"].display_name)
        self.assertAlmostEqual(line.specific_fixed_cost, 55000.0)

    def test_run_computed_before_this_lot_keeps_its_figures(self):
        # plan: a run computed when the channel cost was spread on the customers is not rewritten, and closes all the same
        self._require("cmc.profit.run", "distribution_cost_total", "service_cost_total")
        run = self._h4_run()
        # why sentinel + sudo: only Compute writes results; this rebuilds the rows the previous engine stored
        engine = run.sudo().with_context(cmc_run_state=CMC_RUN_STATE)
        old = {"C1": -12631.58, "C2": -9473.68, "C3": -7894.74, "C4": -15000.0, "C5": -10000.0}
        for code, share in old.items():
            row = self._row(engine, code)
            row.write({"channel_cost": share, "customer_profit": row.served_margin + share})
        engine.write({"distribution_cost_total": 0.0, "service_cost_total": 0.0})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertAlmostEqual(self._row(run, "C4").channel_cost, -15000.0)
        self.assertAlmostEqual(self._row(run, "C4").customer_profit, -25000.0)
        self.assertAlmostEqual(run.operating_profit, 80000.0)
        self._assert_statement(run, customer_margin=185000.0, channel_cost=-55000.0, operating_profit=80000.0)
        statement = run.action_cmc_generate_direct_costing(dimension="customer")
        self.assertRecordValues(statement, [{"common_fixed_cost": 50000.0, "operating_result": 80000.0}])

    def test_reset_clears_the_new_outputs(self):
        # AD-125: a draft run shows no figure, method or row of the previous Compute
        self._require("cmc.profit.run", "area_ids", "agent_ids", "reconciled_profit")
        run = self._h4_run(abc_run_id=False, service_pool_ids=self._driver_pools())
        run.action_reset_to_draft()
        self.assertFalse(run.area_ids)
        self.assertFalse(run.agent_ids)
        self.assertFalse(run.service_cost_method)
        self.assertFalse(run.service_cost_source)
        self.assertAlmostEqual(run.reconciled_profit, 0.0)
        self.assertEqual(len(run.service_pool_ids), 2, "the pools are inputs: they stay")

    def test_texts_in_italian(self):
        # FS-0312 AC-09 / AC-10 / AC-11: the wording of the spec for an Italian user
        pools = self._driver_pools()
        self._require("res.partner", "cmc_caution_label")
        self.assertTrue(self.env["res.lang"]._lang_get("it_IT"), "guard: it_IT must be installed in the test database")
        self.n_orders.with_context(lang="it_IT").name = "n. ordini"
        self.n_deliveries.with_context(lang="it_IT").name = "n. consegne"
        with_drivers = self._h4_run(lang="it_IT", abc_run_id=False, service_pool_ids=pools)
        self.assertEqual(with_drivers.service_cost_method, "Costi di servizio da driver semplificati (n. ordini, n. consegne), non da ABC")
        with self.assertRaises(UserError) as caught:
            self._h4_run(lang="it_IT", abc_run_id=False)
        self.assertIn("Manca la fonte dei costi di servizio", str(caught.exception))
        labels = self.env["res.partner"].with_context(lang="it_IT").fields_get(["cmc_caution_label"])["cmc_caution_label"]["selection"]
        self.assertEqual(dict(labels)["new"].lower(), "nuovo")


@tagged("post_install", "-at_install")
class TestH4Security(H4Case):
    # ---- the Responsible sees his own objects only ---------------------------------

    def test_responsible_without_perimeter_sees_nothing(self):
        # FS-0312 section 3: no perimeter, no row (never "everything" by default)
        run = self._h4_run()
        for model in ("cmc.profit.customer", "cmc.profit.channel", "cmc.profit.area", "cmc.profit.agent"):
            with self.subTest(model=model):
                self.assertFalse(self._seen(model, run))

    def test_responsible_of_an_agent(self):
        # FS-0312 section 3 "channel, area or agent": perimeter agent 1 -> C1, C2 and his row, no channel or area total
        run = self._h4_run()
        self._own(profit_salesperson_ids=self.salesperson_1)
        self.assertEqual(self._seen("cmc.profit.customer", run).partner_id, self.partners["C1"] | self.partners["C2"])
        agent = self._seen("cmc.profit.agent", run)
        self.assertEqual(agent.salesperson_id, self.salesperson_1)
        self.assertAlmostEqual(agent.served_margin, 195000.0)
        self.assertFalse(self._seen("cmc.profit.channel", run))
        self.assertFalse(self._seen("cmc.profit.area", run))

    def test_responsible_of_an_area(self):
        # FS-0312 section 3: a state gives its customers; a country gives all of its states
        run = self._h4_run()
        own = self._own(profit_state_ids=self.rome)
        self.assertEqual(self._seen("cmc.profit.customer", run).partner_id, self.partners["C2"] | self.partners["C4"])
        self.assertEqual(self._seen("cmc.profit.area", run).country_state_id, self.rome)
        own.write({"profit_state_ids": [Command.clear()], "profit_country_ids": [Command.set(self.italy.ids)]})
        self.assertEqual(len(self._seen("cmc.profit.customer", run)), 4)
        self.assertEqual(self._seen("cmc.profit.area", run).country_state_id, self.milan | self.rome)

    def test_perimeter_change_is_immediate(self):
        # FS-0111 (rules cached per user): moving the channel moves the rows at once
        run = self._h4_run()
        own = self._own(profit_channel_ids=self.ecommerce)
        self.assertEqual(len(self._seen("cmc.profit.customer", run)), 2)
        own.profit_channel_ids = self.direct
        self.assertEqual(len(self._seen("cmc.profit.customer", run)), 3)
        own.active = False
        self.assertFalse(self._seen("cmc.profit.customer", run))

    def test_responsible_cannot_derive_the_operating_profit(self):
        # FS-0312 AC-12: cumulative 210,000 / 262.5% = 80,000, the figure he must not see: both fields are of the Direction
        run = self._h4_run()
        self._own(profit_channel_ids=self.ecommerce)
        rows = self._seen("cmc.profit.customer", run)
        self.assertTrue(rows)
        for fname in ("cumulative_profit", "cumulative_profit_pct"):
            with self.subTest(field=fname):
                self.assertNotIn(fname, rows.fields_get())
                with self.assertRaises(AccessError):
                    rows.read([fname])
        self.assertAlmostEqual(self._row(run, "C4").with_user(self.direction_user).cumulative_profit_pct, 262.5)

    def test_responsible_reads_no_company_model(self):
        # FS-0312 section 3: the models with the figures of the whole company stay closed
        self._h4_run()
        self._own(profit_channel_ids=self.ecommerce)
        for model in ("cmc.profit.run", "cmc.profit.fact", "cmc.profit.product", "cmc.profit.waterfall", "cmc.profit.supplier",
                      "cmc.profit.sbu"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                self.env[model].with_user(self.responsible).search([])

    def test_responsible_opens_the_customer_list(self):
        # FS-0312 7.2 "opens the report": a menu leads there and every column of the list is readable (what-if included)
        run = self._h4_run()
        self._own(profit_channel_ids=self.ecommerce)
        rows = self._seen("cmc.profit.customer", run)
        self.assertEqual(len(rows), 2)
        view = self.env.ref("cmc_profitability.view_cmc_profit_customer_list")
        arch = etree.fromstring(rows.get_view(view.id, "list")["arch"])
        names = [node.get("name") for node in arch.iter("field")]
        self.assertIn("customer_profit", names)
        self.assertEqual(len(rows.read(names)), 2)
        # the action groups the rows by run, a model he cannot open
        groups = rows.browse().formatted_read_group([], ["run_id"], ["customer_profit:sum"])
        self.assertEqual([(group["run_id"][0], group["customer_profit:sum"]) for group in groups], [(run.id, -35000.0)])
        Menu = self.env["ir.ui.menu"]
        visible = Menu.browse(Menu.with_user(self.responsible)._visible_menu_ids()).sudo()
        models = {menu.action.res_model for menu in visible if menu.action and menu.action._name == "ir.actions.act_window"}
        self.assertIn("cmc.profit.customer", models)

    # ---- the other profiles ---------------------------------------------------------

    def test_direction_reads_everything_and_computes_nothing(self):
        # FS-0312 section 3: the Direction sees every row and total, and is read-only
        self._require("cmc.profit.run", "area_ids", "agent_ids")
        run = self._h4_run().with_user(self.direction_user)
        self.assertAlmostEqual(run.operating_profit, 80000.0)
        counts = [len(self._seen(m, run, self.direction_user)) for m in (
            "cmc.profit.customer", "cmc.profit.channel", "cmc.profit.area", "cmc.profit.agent")]
        self.assertEqual(counts, [5, 2, 3, 2])
        draft = self._h4_run(compute=False).with_user(self.direction_user)
        with self.assertRaises(AccessError):
            draft.action_compute()

    def test_new_results_read_only_and_closed_to_outsiders(self):
        # AD-113 / AD-115: area and agent rows are written by Compute only; no CMC group, no access
        self._require("cmc.profit.run", "area_ids", "agent_ids")
        run = self._h4_run()
        for rows in (run.area_ids, run.agent_ids):
            with self.subTest(model=rows._name):
                with self.assertRaises(UserError):
                    rows[:1].with_user(self.cmc_user).write({"revenue": 1.0})
                with self.assertRaises(AccessError):
                    rows.with_user(self.outsider).read(["revenue"])

    def test_company_isolation_of_the_new_results(self):
        # AD-115: a CMC user of company B sees no area or agent row of company A
        self._require("cmc.profit.run", "area_ids", "agent_ids")
        run = self._h4_run()
        env_b = self.env(user=self.cmc_user_b, context={"allowed_company_ids": self.company_b.ids})
        for model in ("cmc.profit.area", "cmc.profit.agent"):
            with self.subTest(model=model):
                self.assertFalse(env_b[model].search([("run_id", "=", run.id)]))

    def test_caution_label_belongs_to_the_analyst(self):
        # FS-0312 section 3 / US-08: the analyst labels the customer; who only edits contacts, or the Direction, does not
        self._require("res.partner", "cmc_caution_label")
        partner = self.partners["C5"]
        analyst = self._h4_user("h4_analyst", "cmc_base.group_cmc_user", "base.group_partner_manager")
        partner.with_user(analyst).cmc_caution_label = "prestige"
        self.assertEqual(partner.cmc_caution_label, "prestige")
        for login, groups in (("h4_contacts", ()), ("h4_boss", ("cmc_base.group_cmc_direction",))):
            user = self._h4_user(login, "base.group_partner_manager", *groups)
            with self.subTest(user=login), self.assertRaises(AccessError):
                partner.with_user(user).write({"cmc_caution_label": "strategic"})
        self.assertEqual(partner.cmc_caution_label, "prestige")


@tagged("post_install", "-at_install")
class TestH4AccessCost(H4Case):
    """AD-114: the cost of Compute and of the list does not grow with customers, areas, agents or measures."""

    def _volume_run(self, size, month):
        """``size`` customers sold in ``month`` 2027, served by one pool of 10 per customer on the number of orders."""
        self._driver_pools()
        day = date(2027, month, 10)
        partners = self.env["res.partner"].create([
            {"name": "H4 vol %s-%s" % (size, i), "is_company": True, "country_id": self.italy.id,
             "state_id": (self.milan if i % 2 else self.rome).id, "cmc_attribute_value_ids": [Command.set(self.ecommerce.ids)]}
            for i in range(size)
        ])
        center = self._center("H4 vol %s" % size)
        self._cost(center, 10 * size, day=day)
        for i, partner in enumerate(partners):
            self._invoice(partner, [(self.products["PA"], 1, 100.0, 0.0)], day, user=self.agents[1 + i % 2])
            self._h4_measure(self.n_orders, self._h4_customer_object(partner), 1, day=day)
        return self._h4_run(
            compute=False, name="H4 vol %s" % size, date_from=date(2027, month, 1), date_to=date(2027, month, 28), abc_run_id=False,
            service_pool_ids=[Command.create({
                "driver_id": self.n_orders.id, "layer": "distribution", "center_ids": [Command.set(center.ids)],
            })],
        )

    def _queries(self, operation):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        operation()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def test_compute_with_drivers_independent_of_volume(self):
        # AD-114: 30 customers with pools, areas, agents and labels cost the queries of 3
        small, big = self._volume_run(3, 5), self._volume_run(30, 6)
        budget = self._queries(small.action_compute) + TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        self.assertEqual(len(big.customer_ids.filtered("partner_id")), 30)
        self.assertAlmostEqual(big.distribution_cost_total, -300.0)

    def test_responsible_list_independent_of_rows(self):
        # AD-114: the perimeter rule, the what-if and the hint are resolved once, not per row of the list
        self._own(profit_channel_ids=self.ecommerce)
        fnames = ["partner_id", "revenue", "customer_profit", "whatif_profit", "caution_label", "caution_hint"]
        self._require("cmc.profit.customer", *fnames)
        small, big = self._volume_run(3, 5), self._volume_run(30, 6)
        (small | big).action_compute()
        Rows = self.env["cmc.profit.customer"].with_user(self.responsible)
        budget = self._queries(lambda: Rows.search_read([("run_id", "=", small.id)], fnames)) + 2
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            rows = Rows.search_read([("run_id", "=", big.id)], fnames)
        self.assertEqual(len(rows), 30)


@tagged("post_install", "-at_install")
class TestH4Fixture(H4Case):
    def test_guard_the_case_of_the_spec(self):
        # guard (green from the start): the producers give the inputs of the table of section 7
        amounts = {r.cost_object_id: r.amount for r in self.h4_abc.result_ids}
        self.assertEqual([round(amounts[self.customer_objects[code]]) for code in CUSTOMERS], [30000, 40000, 75000, 55000, 55000])
        self.assertEqual([round(amounts[obj]) for obj in self.channel_objects], [30000, 25000])
        self.assertAlmostEqual(self.h4_abc.sustaining_cost, 50000.0)
        run = self._h4_run()
        self.assertRecordValues(run, [{
            "revenue_total": 1200000.0, "variable_cost_total": -760000.0, "ledger_cost": -360000.0, "operating_profit": 80000.0,
        }])
        self.assertEqual(self._rows(run).mapped("receivable_balance"), [75000.0, 62500.0, 100000.0, 50000.0, 37500.0])
