"""FS-0408 - cost per object: product, customer, channel, order; cost to serve, capital charge, full service cost.

CONTRACT in ``a5_common``. One test per acceptance criterion at least. The tests named ``test_oracle_…`` run on the layered method of FS-0312: green before the
lot, they say what it must not move.
"""

from datetime import date
from pathlib import Path

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .a5_common import A5_DAY, A5_FROM, A5_TO, A5Case, K, PortfolioCase

MSG_CONFIRMED = "Use a confirmed ABC run."
MSG_LEVEL = "Structure and unused capacity stay at company level."
MSG_NO_LAYER = "Activity %s is not assigned to any layer of the statement."
MSG_NO_ACTIVITY = "Customer %s has revenue but no activity: check the customer drivers."
MSG_FULL_SERVICE = "Full service cost (includes unused capacity and SG&A at a rate): do not use it for elimination decisions"
ITALIAN = {
    MSG_CONFIRMED: "Usa un'elaborazione ABC confermata.",
    MSG_LEVEL: "Struttura e capacità inutilizzata restano al livello d'impresa.",
    MSG_NO_LAYER: "L'attività %s non è assegnata a nessuno strato del conto economico.",
    MSG_NO_ACTIVITY: "Il cliente %s ha ricavi ma nessuna attività: verifica i driver del cliente.",
    MSG_FULL_SERVICE: "Costo pieno di servizio (include capacità inutilizzata e SG&A a tasso): non usare per decisioni di eliminazione",
}
LAYERED_KEYS = [
    "revenue", "off_invoice", "variable_cost", "product_sustaining", "product_margin", "distribution_cost", "distribution_margin", "service_cost",
    "customer_margin", "channel_cost", "business_sustaining_cost", "operating_profit", "capital_charge", "economic_profit", "supplier_activity",
    "unassigned_cost", "reconciled_profit",
]


@tagged("post_install", "-at_install")
class TestFs0408Product(A5Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.game = cls._e_game()
        cls.buyer = cls._a5_partner("Music shop")
        cls.cap, cls.glass = (cls.env["product.product"].browse(obj.res_id) for obj in (cls.game.cap, cls.game.glass))
        cls._invoice(cls.buyer, [(cls.cap, 900000, 60.0, 0.0), (cls.glass, 1100000, 60.0, 0.0)], A5_DAY)
        cls.family = cls.env["product.category"].create({"name": "Sound"})
        (cls.cap | cls.glass).categ_id = cls.family
        cls.abc = cls.env["cmc.abc.run"].create(cls._e_game_run_vals(cls.game))
        cls.abc.action_compute()
        cls.abc.with_user(cls.controller).action_cmc_confirm()

    def test_ac01_abc_cost_per_product(self):
        # FS-0408 AC-01 (GAME): 49,406,908.27 and 64,598,091.73; 54.90 and 58.73 a unit against a price of 60
        self._need("cmc.profit.product", "categ_id", "abc_cost", "abc_unit_cost", "unit_margin", "cumulative_profit")
        run = self._a5_run(self.abc).with_user(self.direction)
        for product, cost, unit_cost, unit_margin in ((self.cap, 49406908.27, 54.90, 5.10), (self.glass, 64598091.73, 58.73, 1.27)):
            with self.subTest(product=product.name):
                row = self._product(run, product)
                # why a delta: the ABC engine without a version puts the odd cents of the campaign on CAPlayer (cmc_abc, test_a_oracles)
                self.assertAlmostEqual(row.abc_cost, cost, delta=0.02)
                self.assertAlmostEqual(row.product_margin, row.revenue - row.abc_cost, places=2)
                self.assertAlmostEqual(row.avg_price, 60.0, places=2)
                self.assertAlmostEqual(row.abc_unit_cost, unit_cost, places=2)
                self.assertAlmostEqual(row.unit_margin, unit_margin, places=2)
                self.assertEqual(row.categ_id, product.categ_id)

    def test_ac01_every_level_of_activity_reaches_the_product(self):
        # FS-0408 par. 6, layer 3: unit, batch and product activities, and the campaign the markets passed on; materials and labour are the traced cost
        run = self._a5_run(self.abc)
        self.assertAlmostEqual(self._product(run, self.cap).variable_cost, -37000000.0, places=2)
        self.assertAlmostEqual(self._product(run, self.cap).product_sustaining_cost, -12406908.27, delta=0.02)
        # 120,000,000 - 114,005,000 - 1,995,000: the markets kept nothing, so they are no segment and no channel
        self.assertRecordValues(run, [{
            "revenue_total": 120000000.0, "business_sustaining_cost": -1995000.0, "operating_profit": 4000000.0, "channel_cost_total": 0.0,
            "segment_cost_total": 0.0, "unassigned_cost": 0.0, "reconciled_profit": 4000000.0,
        }])
        self.assertFalse(run.segment_ids)

    def test_ac01_family(self):
        # FS-0408 US-01: "of every product and family": the list of the products groups by the frozen category
        self._need("cmc.profit.product", "categ_id", "abc_cost")
        run = self._a5_run(self.abc)
        groups = self.env["cmc.profit.product"].with_user(self.direction).formatted_read_group([("run_id", "=", run.id)], ["categ_id"], ["abc_cost:sum"])
        self.assertEqual([group["categ_id"][0] for group in groups], self.family.ids)
        self.assertAlmostEqual(groups[0]["abc_cost:sum"], 114005000.0, places=2)
        self.cap.categ_id = self.env["product.category"].create({"name": "Moved later"})
        self.assertEqual(self._product(run, self.cap).categ_id, self.family)

    def test_product_opens_its_bill_of_activities(self):
        # FS-0408 par. 8.6: every row of a layer opens on the bill of activities
        self._need("cmc.profit.product", "action_cmc_open_bill")
        run = self._a5_run(self.abc)
        opened = self._opened(self._product(run, self.cap).with_user(self.direction).action_cmc_open_bill(), self.direction)
        self.assertTrue(opened)
        self.assertEqual(opened.run_id, self.abc)


@tagged("post_install", "-at_install")
class TestFs0408Customer(A5Case):
    """Bryant Manufacturing (Turney): 5,550 - 4,850 = 700; 10 orders at 50, 2 calls at 75, 4 field jobs at 50 = 850; -150."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bryant = cls._a5_partner("Bryant Manufacturing")
        products = cls.env["product.product"].create([{"name": "Bryant %s" % name, "list_price": price} for name, price in (("A", 2500), ("B", 1750), ("C", 1300))])
        cls._invoice(cls.bryant, [(product, 1, product.list_price, 0.0) for product in products], A5_DAY)
        cls.product = products[0]
        cls.standard = cls._a5_standard(dict(zip(products, (2200.0, 1500.0, 1150.0))))
        cls._a5_activity("ORD", "Handle the orders", 500, layer="distribution")
        cls._a5_activity("CALL", "Assist by phone", 150, layer="service")
        cls._a5_activity("FIELD", "Engineer in the field", 200, layer="service")

    def _bryant_abc(self, order_edges=None, **vals):
        customer = self._a5_customer(self.bryant)
        return self._a5_abc({"ORD": order_edges or [(customer, 10)], "CALL": [(customer, 2)], "FIELD": [(customer, 4)]}, **vals)

    def _assert_bryant(self, run):
        self.assertRecordValues(self._customer(run, self.bryant), [{
            "revenue": 5550.0, "product_margin": 700.0, "distribution_cost": -500.0, "service_cost": -350.0, "cost_to_serve": -850.0, "customer_profit": -150.0,
            "customer_margin_pct": -2.7, "net_margin_pct": 12.61, "cost_to_serve_pct": 15.32,
        }])

    def test_oracle_bryant_layered(self):
        # FS-0408 AC-02 on the statement of FS-0312: no version, no confirmation, same figures
        run = self._a5_run(self._bryant_abc(confirm=False), "layered", cost_version_id=self.standard.id)
        self._assert_bryant(run)
        self.assertEqual([line["key"] for line in run._cmc_layered_statement()], LAYERED_KEYS, "no new row without the ABC method")

    def test_ac02_customer_statement(self):
        # FS-0408 AC-02: product margin 700, cost to serve 850, profit -150 (-2.7 %)
        run = self._a5_run(self._bryant_abc(), cost_version_id=self.standard.id)
        self._assert_bryant(run.with_user(self.direction))

    def test_ac03_activities_behind_the_customer(self):
        # FS-0408 par. 13: one row per activity with quantity and rate, on the layer of the activity
        self._need("cmc.profit.activity", "customer_row_id", "activity_id", "process_id", "layer", "driver_qty", "rate", "amount")
        run = self._a5_run(self._bryant_abc(), cost_version_id=self.standard.id)
        lines = self._customer(run, self.bryant).with_user(self.direction).activity_line_ids
        self.assertRecordValues(lines.sorted("amount"), [
            {"partner_id": self.bryant.id, "activity_id": self.acts[code].activity.id, "process_id": self.acts[code].process.id, "layer": layer,
             "driver_qty": qty, "rate": rate, "amount": amount}
            for code, layer, qty, rate, amount in (
                ("ORD", "distribution", 10.0, 50.0, -500.0), ("FIELD", "service", 4.0, 50.0, -200.0), ("CALL", "service", 2.0, 75.0, -150.0))
        ])

    def test_ac03_opens_the_orders(self):
        # FS-0408 AC-03: "Handle the orders" opens the ten sales orders, 50.00 each; the cost of an order is of its commercial partner
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        self._need("cmc.profit.activity", "customer_row_id", "action_cmc_open_documents")
        contact = self.env["res.partner"].create({"name": "Bryant buyer", "parent_id": self.bryant.id})
        orders = self.env["sale.order"].sudo().concat(*[self._a5_order(contact, self.product, 1) for _index in range(10)])
        abc = self._bryant_abc([(obj, 1) for obj in self._a5_order_objects(orders)])
        run = self._a5_run(abc, cost_version_id=self.standard.id)
        self._assert_bryant(run)
        line = run.activity_line_ids.filtered(lambda row: row.activity_id == self.acts["ORD"].activity)
        self.assertRecordValues(line, [{"partner_id": self.bryant.id, "driver_qty": 10.0, "rate": 50.0, "amount": -500.0}])
        action = line.with_user(self.direction).action_cmc_open_documents()
        self.assertEqual(action["res_model"], "sale.order")
        self.assertEqual(self._opened(action).sudo().sorted("id"), orders.sorted("id"))

    def test_ac03_opens_the_documents_of_the_counting_rule(self):
        # FS-0408 AC-03 when the quantity was counted per customer (lot A3): the documents of the rule, of that customer and of the period
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        self._need("cmc.profit.activity", "action_cmc_open_documents")
        self._need("cmc.cost.driver", "count_rule_ids")
        self.acts["ORD"].driver.write({"source": "documents", "count_rule_ids": [Command.create({
            "document_model": "sale.order", "document_domain": "[('state', '=', 'sale')]", "date_field": "date_order", "count_kind": "documents",
            "object_path": "partner_id",
        })]})
        orders = self.env["sale.order"].sudo().concat(*[self._a5_order(self.bryant, self.product, 1) for _index in range(2)])
        self._a5_order(self._a5_partner("Somebody else"), self.product, 1)
        run = self._a5_run(self._bryant_abc(), cost_version_id=self.standard.id)
        line = run.activity_line_ids.filtered(lambda row: row.activity_id == self.acts["ORD"].activity)
        self.assertEqual(self._opened(line.action_cmc_open_documents()).sudo().sorted("id"), orders.sorted("id"))

    def test_ac12_abc_run_not_confirmed(self):
        # FS-0408 AC-12: a computed and not confirmed ABC run blocks; confirmed, the same run computes
        abc = self._bryant_abc(confirm=False)
        run = self._a5_run(abc, compute=False, cost_version_id=self.standard.id)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(str(caught.exception), MSG_CONFIRMED)
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.customer_ids)
        abc.with_user(self.controller).action_cmc_confirm()
        run.action_compute()
        self._assert_bryant(run)

    def test_the_abc_run_under_a_confirmed_profitability_stays(self):
        # FS-0404 AC-13 end to end: the real consumer holds the ABC run it read
        abc = self._bryant_abc()
        run = self._a5_run(abc, cost_version_id=self.standard.id)
        run.with_user(self.controller).action_cmc_confirm()
        for method in ("action_reset_to_draft", "action_cmc_unconfirm"):
            with self.subTest(method=method), self.assertRaises(UserError) as caught:
                getattr(abc.with_user(self.controller), method)()
            self.assertIn("Customer profitability 2026", str(caught.exception))
        self.assertEqual((abc.state, abc.cmc_confirmed), ("done", True))

    def test_ac12_abc_run_is_needed(self):
        # FS-0408 par. 5.1: the ABC run is mandatory with this method; the shortcuts of the layered one do not replace it
        run = self._a5_run(False, compute=False, without_service_costs=True)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(str(caught.exception), MSG_CONFIRMED)

    def test_a_model_version_makes_the_run_abc(self):
        # DL-366: the rules belong to the runs of a model version, and nobody turns them off
        self._need("cmc.profit.run", "statement_method")
        self._need("cmc.abc.run", "model_id")
        model = self.env["cmc.abc.model"].create({
            "name": "Model 1", "company_id": self.company.id, "kind": "strategic", "date_from": A5_FROM, "date_to": A5_TO, "assumptions": "None",
        })
        versioned = self.env["cmc.abc.run"].create({
            "name": "Of a version", "company_id": self.company.id, "date_from": A5_FROM, "date_to": A5_TO, "model_id": model.id,
        })
        vals = {"name": "R", "company_id": self.company.id, "date_from": A5_FROM, "date_to": A5_TO, "abc_run_id": versioned.id}
        Run = self.env["cmc.profit.run"].with_user(self.analyst)
        self.assertEqual(Run.create(vals).statement_method, "abc")
        self.assertEqual(Run.create({**vals, "abc_run_id": False}).statement_method, "layered")
        try:
            forced = Run.create({**vals, "statement_method": "layered"})
        except ValidationError:
            return  # refusing it is as good as ignoring it
        self.assertEqual(forced.statement_method, "abc")

    # ---- layers -------------------------------------------------------------

    def test_ac05_structure_in_a_customer_layer(self):
        # FS-0408 AC-05: the compute refuses a structure activity that somebody put on the customers, and names nobody else
        self._a5_activity("GEN", "Manage the company", 90, level="facility", layer="service")
        customer = self._a5_customer(self.bryant)
        abc = self._a5_abc({"ORD": [(customer, 10)], "GEN": []})
        run = self._a5_run(abc, compute=False)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(str(caught.exception), MSG_LEVEL)

    def test_ac05_refused_at_save_in_a_version(self):
        # FS-0408 AC-05: "when he saves": inside a model version the Controller cannot save it, from either side
        self._need("cmc.abc.activity", "model_id")
        model = self.env["cmc.abc.model"].create({
            "name": "Model 1", "company_id": self.company.id, "kind": "strategic", "date_from": A5_FROM, "date_to": A5_TO, "assumptions": "None",
        })
        process = self._e_process("A5V", model)
        structure = self._e_activity("Manage", "A5V-01", process, self.g, "facility", model=model).with_user(self.controller)
        with self._refused(ValidationError, MSG_LEVEL):
            structure.cmc_profit_layer = "service"
        served = self._e_activity("Serve", "A5V-02", process, self.g, "customer", self.orders, model, cmc_profit_layer="service").with_user(self.controller)
        with self._refused(ValidationError, MSG_LEVEL):
            served.write({"cost_level": "facility", "driver_id": False})

    def test_oracle_structure_layer_outside_a_version(self):
        # DL-366: outside a version the same save goes through, as today
        gen = self._a5_activity("GEN", "Manage the company", 90, level="facility", layer="service")
        self.assertEqual(gen.activity.cmc_profit_layer, "service")

    def test_activity_without_a_layer(self):
        # FS-0408 par. 7.2: neither a level nor a layer says where the cost goes: blocked, with its name; one of the two is enough
        self._a5_activity("LOST", "Do something", 70, level=False)
        self._need_layers("product", "distribution", "channel", "service")
        customer = self._a5_customer(self.bryant)
        abc = self._a5_abc({"ORD": [(customer, 10)], "LOST": [(customer, 1)]})
        run = self._a5_run(abc, compute=False, cost_version_id=self.standard.id)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(str(caught.exception), MSG_NO_LAYER % "Do something")
        self.acts["LOST"].activity.with_user(self.controller).cmc_profit_layer = "service"
        run.action_compute()
        self.assertAlmostEqual(self._customer(run, self.bryant).service_cost, -70.0, places=2)

    def test_ac09_cost_of_a_box(self):
        # FS-0408 AC-09 (Kaplan & Cooper): 60 % by layer at 0.080, 40 % by pallet at 0.015 -> 0.054 a box, against 0.040 on average
        self._need("cmc.profit.activity", "process_unit_cost", "process_unit_cost_company")
        boxes = self._driver("A5BOX", "transaction")
        layer = self._a5_activity("PICKL", "Prepare by layer", 400, layer="distribution", driver=boxes)
        self._a5_activity("PICKP", "Prepare by pallet", 120, layer="distribution", driver=boxes, process=layer.process)
        other = self._a5_customer(self._a5_partner("The others"))
        customer = self._a5_customer(self.bryant)
        abc = self._a5_abc({"PICKL": [(customer, 600), (other, 4400)], "PICKP": [(customer, 400), (other, 7600)]})
        run = self._a5_run(abc, cost_version_id=self.standard.id)
        lines = self._customer(run, self.bryant).activity_line_ids
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertAlmostEqual(line.process_unit_cost, 0.054, places=6)
            self.assertAlmostEqual(line.process_unit_cost_company, 0.040, places=6)
        self.assertEqual({round(line.rate, 3) for line in lines}, {0.08, 0.015})

    def test_ac09_no_unit_cost_across_drivers(self):
        # AC-09, edge: orders and calls do not add up: a process that mixes them has no cost per unit
        self._need("cmc.profit.activity", "process_unit_cost")
        self.acts["CALL"].activity.parent_id = self.acts["ORD"].process
        run = self._a5_run(self._bryant_abc(), cost_version_id=self.standard.id)
        mixed = run.activity_line_ids.filtered(lambda row: row.process_id == self.acts["ORD"].process)
        self.assertEqual(mixed.mapped("process_unit_cost"), [0.0, 0.0])


@tagged("post_install", "-at_install")
class TestFs0408Company(PortfolioCase):
    def test_oracle_portfolio_layered(self):
        # DL-366: without the ABC method unused capacity stays among the unassigned costs, 646 - 400 = 246, and nothing asks for a confirmation
        run = self._portfolio_run("layered")
        self.assertRecordValues(run, [{
            "revenue_total": 12300.0 * K, "cost_to_serve_total": -2666.0 * K, "whale_total": 646.0 * K, "business_sustaining_cost": -400.0 * K,
            "operating_profit": 246.0 * K, "unassigned_cost": -146.0 * K, "reconciled_profit": 100.0 * K, "compute_warning": False,
        }])

    def test_ac04_customers_reconcile_with_the_company(self):
        # FS-0408 AC-04: 646 - 400 - 146 = 100, difference 0, green
        self._need("cmc.profit.run", "unused_capacity_cost", "check_ids")
        run = self._portfolio_run()
        self.assertRecordValues(run, [{
            "whale_total": 646.0 * K, "business_sustaining_cost": -400.0 * K, "unused_capacity_cost": -146.0 * K, "operating_profit": 100.0 * K,
            "unassigned_cost": 0.0, "reconciled_profit": 100.0 * K,
        }])
        self.assertRecordValues(self._check(run.with_user(self.analyst), "operating_profit"), [
            {"expected": 100.0 * K, "actual": 100.0 * K, "difference": 0.0, "status": "ok"},
        ])
        amounts = self._amounts(run)
        self.assertAlmostEqual(amounts["customer_margin"], 646.0 * K, places=2)
        self.assertAlmostEqual(amounts["unused_capacity_cost"], -146.0 * K, places=2)
        self.assertAlmostEqual(amounts["operating_profit"], 100.0 * K, places=2)

    def test_ac04_the_columns_of_the_statement_close(self):
        # FS-0408 US-03: the transposed table shows the unused capacity as a row of the company, on no customer
        run = self._portfolio_run()
        rows = {row["label"]: row for row in run.cmc_reclass_json["rows"]}
        self.assertIn("Unused capacity", rows)
        self.assertAlmostEqual(rows["Unused capacity"]["total"], -146.0 * K, places=2)
        self.assertFalse(rows["Unused capacity"]["values"])

    def test_cost_of_a_product_nobody_bought(self):
        # FS-0408 US-03: an ABC cost on a product without sales is a loss of the company, on its own rows and never lost
        design = self._a5_activity("DESIGN", "Design the product", 7 * K, level="product")
        unsold = self.env["product.product"].create({"name": "Not launched"})
        obj = self.env["cmc.cost.object"]._cmc_ensure_objects(unsold, company=self.company)
        serve = [(self._a5_customer(self.partners["C01"]), 2666)]
        abc = self._a5_abc({"SERVE": serve, "MGMT": [], "DESIGN": [(obj, 1)]}, capacity={"SERVE": 2812})
        self.assertTrue(design)
        run = self._portfolio_run(abc=abc)
        self.assertRecordValues(self._product(run, unsold), [{"revenue": 0.0, "product_margin": -7.0 * K}])
        self.assertAlmostEqual(self._customer(run, self.env["res.partner"]).customer_profit, -7.0 * K, places=2)
        self.assertAlmostEqual(run.operating_profit, 93.0 * K, places=2)
        self.assertEqual(self._check(run, "operating_profit").status, "ok")

    def test_ac13_customer_without_activities(self):
        # FS-0408 AC-13: C11 has 30,000 of revenue and no driver quantity: a warning with its name only
        self._invoice(self._a5_partner("C11"), [(self.products["C01"], 1, 30.0 * K, 0.0)], A5_DAY)
        run = self._portfolio_run()
        self.assertEqual(run.compute_warning, MSG_NO_ACTIVITY % "C11")
        self.assertFalse(self._portfolio_run("layered").compute_warning)

    def test_ac14_revenue_check(self):
        # FS-0408 AC-14: 12,300 on the customers = 12,300 of the ledger; revenue without a customer is a warning with its amount
        self._need("cmc.profit.run", "check_ids")
        self.assertRecordValues(self._check(self._portfolio_run(), "revenue"), [
            {"expected": 12300.0 * K, "actual": 12300.0 * K, "difference": 0.0, "status": "ok"},
        ])
        self._entry(A5_DAY, [(self.bank_account, 50.0 * K, False), (self.revenue_account, -50.0 * K, False)])
        self.assertRecordValues(self._check(self._portfolio_run(), "revenue"), [
            {"expected": 12350.0 * K, "actual": 12300.0 * K, "difference": 50.0 * K, "status": "warning"},
        ])

    # ---- segments -----------------------------------------------------------

    def test_segment_cost_stays_on_the_segment(self):
        # FS-0405 AC-15 / plan "the segment layer": 56,000 for the seasonal customers: on their segment, on no customer, before the operating profit
        seasonal = self._a5_value("customer_segment", "Seasonal", "A5SEA")
        self.partners["C04"].cmc_attribute_value_ids = [Command.link(seasonal.id)]
        self._a5_activity("SEG", "Keep the peak capacity", 56 * K)
        edges = [(self._a5_customer(self.partners[code]), serve) for code, serve in (("C01", 1000), ("C04", 1666))]
        abc = self._a5_abc({"SERVE": edges, "MGMT": [], "SEG": [(self._a5_value_object(seasonal), 1)]}, capacity={"SERVE": 2812})
        old = self._portfolio_run("layered", abc)
        self.assertAlmostEqual(old.channel_cost_total, -56.0 * K, msg="without the ABC method it is a channel row, as today")
        self._need("cmc.profit.segment", "segment_value_id", "revenue", "served_margin", "segment_cost", "capacity_cost", "segment_margin")
        run = self._portfolio_run(abc=abc)
        self.assertAlmostEqual(self._customer(run, self.partners["C04"]).customer_profit, (300.0 - 1666.0) * K, places=2)
        self.assertRecordValues(run.segment_ids.with_user(self.direction).filtered("segment_cost"), [{
            "segment_value_id": seasonal.id, "revenue": 900.0 * K, "served_margin": -1366.0 * K, "segment_cost": -56.0 * K, "segment_margin": -1422.0 * K,
        }])
        self.assertRecordValues(run, [{"channel_cost_total": 0.0, "segment_cost_total": -56.0 * K, "operating_profit": 44.0 * K}])
        self.assertAlmostEqual(self._amounts(run)["segment_cost"], -56.0 * K, places=2)

    def test_segment_peak_capacity_of_the_abc_run(self):
        # FS-0405 AC-15 (lot A4): 1,000 of the 5,000 orders are held for the seasonal customers and stay unused: 56,000 of theirs
        self._need("cmc.profit.segment", "capacity_cost")
        self._need("cmc.abc.result", "capacity_cost")
        self._need("cmc.abc.capacity.sheet", "peak_object_ids")
        model = self.env["cmc.abc.model"].create({
            "name": "Desk", "company_id": self.company.id, "kind": "strategic", "date_from": date(2028, 1, 1), "date_to": date(2028, 12, 31), "assumptions": "None",
        })
        desk = self._e_desk(cost=280000, model=model)
        seasonal = self._a5_value("customer_segment", "Seasonal", "A5SEA")
        self.env["cmc.abc.capacity.sheet"].with_user(self.controller).create({
            "model_id": model.id, "activity_id": desk.activity.id, "practical_method": "manual", "manual_reason": "Ten people", "capacity_practical": 5000,
            "budget_cost": 280000, "extra_reason": "peak", "peak_qty": 1000, "peak_object_ids": [Command.set(self._a5_value_object(seasonal).ids)],
        })
        abc = self.env["cmc.abc.run"].create(self._e_desk_run_vals(desk, (3000, 1000)))
        abc.action_compute()
        model.with_user(self.controller).action_cmc_approve()
        abc.with_user(self.controller).action_cmc_confirm()
        run = self._a5_run(abc, date_from=date(2028, 1, 1), date_to=date(2028, 1, 31))
        self.assertRecordValues(run.segment_ids.filtered("segment_cost"), [
            {"segment_value_id": seasonal.id, "segment_cost": -56000.0, "capacity_cost": -56000.0},
        ])
        self.assertAlmostEqual(run.cost_to_serve_total, -224000.0, places=2)

    # ---- roles, texts, access cost ------------------------------------------

    def test_results_are_read_only_and_inside_the_company(self):
        # FS-0408 par. 3 / AD-113 / AD-115: everybody reads, only Compute writes, nobody outside the company or the CMC groups sees anything
        for model in ("cmc.profit.activity", "cmc.profit.check", "cmc.profit.segment", "cmc.profit.order", "cmc.profit.full.service"):
            self._need(model, "run_id", "company_id")
        run = self._portfolio_run()
        env_b = self.env(user=self.cmc_user_b, context={"allowed_company_ids": self.company_b.ids})
        for rows in (run.activity_line_ids, run.check_ids):
            with self.subTest(model=rows._name):
                self.assertTrue(rows.with_user(self.direction).read(["run_id"]))
                with self.assertRaises(UserError):
                    rows[:1].with_user(self.analyst).write({"run_id": run.id})
                with self.assertRaises(AccessError):
                    rows.with_user(self.outsider).read(["run_id"])
                self.assertFalse(env_b[rows._name].search([("run_id", "=", run.id)]))
        for model in ("cmc.profit.segment", "cmc.profit.order", "cmc.profit.full.service"):
            with self.subTest(model=model):
                self.env[model].with_user(self.direction).check_access("read")
                with self.assertRaises(AccessError):
                    self.env[model].with_user(self.outsider).check_access("read")

    def test_responsible_reads_the_activities_of_his_customers(self):
        # FS-0408 par. 3: his perimeter only: the activities of his customers, no check, no segment, no order of the company
        self._need("cmc.profit.activity", "customer_row_id")
        web = self._a5_value("channel", "Web", "A5WEB")
        self.partners["C02"].cmc_attribute_value_ids = [Command.link(web.id)]
        run = self._portfolio_run()
        self.env["cmc.responsibility.center"].create({
            "name": "Web sales", "owner_id": self.responsible.id, "company_id": self.company.id, "profit_channel_ids": [Command.set(web.ids)],
        })
        self.env.invalidate_all()
        env = self.env(user=self.responsible, su=False)
        self.assertEqual(env["cmc.profit.activity"].search([("run_id", "=", run.id)]).partner_id, self.partners["C02"])
        for model in ("cmc.profit.check", "cmc.profit.segment", "cmc.profit.order", "cmc.profit.full.service"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                env[model].search([])
        # DL-498: the activities behind the customer are ABC costs: closed while the judgements are collected blind
        model = self.env["cmc.abc.model"].create({"name": "Next", "company_id": self.company.id, "date_from": "2028-01-01", "date_to": "2028-12-31"})
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create({"name": "Judge", "model_id": model.id, "blind": True})
        campaign.action_cmc_open()
        self.env.invalidate_all()
        self.assertFalse(env["cmc.profit.activity"].search([("run_id", "=", run.id)]))
        self.assertTrue(env["cmc.profit.customer"].search([("run_id", "=", run.id)]), "his margins stay")

    def test_direction_computes_nothing(self):
        # FS-0408 par. 3: the Direction reads; it is the Analyst who computes, and the Controller who confirms
        run = self._portfolio_run(compute=False)
        with self.assertRaises(AccessError):
            run.with_user(self.direction).action_compute()
        run.action_compute()
        with self.assertRaises(AccessError):
            run.action_cmc_confirm()
        run.with_user(self.controller).action_cmc_confirm()
        self.assertTrue(run.cmc_confirmed)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0408 par. 11, read from the catalogue
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)

    def test_compute_query_count(self):
        # access cost: compute and customer list of 30 customers, each with an activity, cost the queries of 3
        self._need("cmc.profit.activity", "customer_row_id")

        def volume(count, month):
            day, last = date(2025, month, 10), date(2025, month, 31)
            partners = self.env["res.partner"].create([{"name": "Vol %s-%s" % (count, index), "is_company": True} for index in range(count)])
            for partner in partners:
                self._invoice(partner, [(self.products["C01"], 1, 100.0, 0.0)], day)
            self._a5_activity("V%s" % count, "Serve %s" % count, 10 * count, layer="distribution", day=day)
            abc = self._a5_abc({"V%s" % count: [(obj, 1) for obj in self._a5_customer(partners)]}, date_from=day.replace(day=1), date_to=last)
            return self._a5_run(abc, compute=False, date_from=day.replace(day=1), date_to=last)

        def queries(run):
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            run.action_compute()
            self.env.flush_all()
            self.env.invalidate_all()
            run.customer_ids.read(["partner_id", "customer_profit", "quadrant", "activity_line_ids"])
            run.activity_line_ids.read(["activity_id", "rate", "amount", "process_unit_cost"])
            return self.cr.sql_log_count - start

        small, big = volume(3, 1), volume(30, 3)
        budget = queries(small) + 5
        self.assertLessEqual(queries(big), budget)
        self.assertEqual(len(big.activity_line_ids), 30)


@tagged("post_install", "-at_install")
class TestFs0408Order(A5Case):
    """Kanthal (K4): 56 % proportional cost, 1,000 per order, 2,000 per item not in stock."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.has_sale = "sale.order" in cls.env
        if cls.has_sale:
            cls._build_kanthal()

    @classmethod
    def _build_kanthal(cls):
        cls.kanthal = cls._a5_partner("Kanthal customer")
        cls.product = cls.env["product.product"].create({"name": "Heating wire", "list_price": 100.0})
        cls.standard = cls._a5_standard({cls.product: 56.0})
        cls.big, cls.small, cls.stock = (cls._a5_order(cls.kanthal, cls.product, quantity) for quantity in (100, 25, 25))
        cls._invoice(cls.kanthal, [(cls.product, 150, 100.0, 0.0)], A5_DAY)
        cls._a5_activity("ORD", "Handle an order", 3000, layer="distribution")
        cls._a5_activity("NOSTOCK", "Buy an item not in stock", 4000, layer="distribution")
        big, small, stock = cls._a5_order_objects(cls.big | cls.small | cls.stock)
        cls.abc = cls._a5_abc({"ORD": [(big, 1), (small, 1), (stock, 1)], "NOSTOCK": [(big, 1), (small, 1)]})

    def setUp(self):
        super().setUp()
        if not self.has_sale:
            self.skipTest("sale is not installed")

    def _order_row(self, run, order):
        return run.order_ids.filtered(lambda row: (row.cost_object_id.res_model, row.cost_object_id.res_id) == ("sale.order", order.id))

    def test_ac06_big_order(self):
        # FS-0408 AC-06: 10,000 - 5,600 - 1,000 - 2,000 = 1,400
        self._need("cmc.profit.order", "cost_object_id", "partner_id", "date", "revenue", "product_cost", "product_margin", "activity_cost", "order_profit")
        run = self._a5_run(self.abc, cost_version_id=self.standard.id).with_user(self.direction)
        self.assertRecordValues(self._order_row(run, self.big), [{
            "partner_id": self.kanthal.id, "date": A5_DAY, "revenue": 10000.0, "product_cost": -5600.0, "product_margin": 4400.0, "activity_cost": -3000.0,
            "order_profit": 1400.0,
        }])

    def test_ac07_small_orders(self):
        # FS-0408 AC-07: 2,500 not in stock loses 1,900; from stock it makes 100
        self._need("cmc.profit.order", "revenue", "activity_cost", "order_profit")
        run = self._a5_run(self.abc, cost_version_id=self.standard.id).with_user(self.direction)
        self.assertRecordValues(self._order_row(run, self.small) | self._order_row(run, self.stock), [
            {"revenue": 2500.0, "activity_cost": -3000.0, "order_profit": -1900.0}, {"revenue": 2500.0, "activity_cost": -1000.0, "order_profit": 100.0},
        ])

    def test_orders_are_part_of_their_customer(self):
        # FS-0408 US-03: 1,400 - 1,900 + 100 = -400 is the profit of the customer: the cost of the orders is counted once
        self._need("cmc.profit.order", "order_profit")
        run = self._a5_run(self.abc, cost_version_id=self.standard.id)
        self.assertRecordValues(self._customer(run, self.kanthal), [{"product_margin": 6600.0, "distribution_cost": -7000.0, "customer_profit": -400.0}])
        self.assertAlmostEqual(sum(run.order_ids.mapped("order_profit")), -400.0, places=2)
        self.assertRecordValues(run, [{"operating_profit": -400.0, "unassigned_cost": 0.0}])

    def test_orders_in_the_menu(self):
        # FS-0408 par. 6: "Order profitability" is a menu the Direction sees
        self._need("cmc.profit.order", "order_profit")
        Menu = self.env["ir.ui.menu"]
        visible = Menu.browse(Menu.with_user(self.direction)._visible_menu_ids()).sudo()
        self.assertIn("cmc.profit.order", {menu.action.res_model for menu in visible if menu.action and menu.action._name == "ir.actions.act_window"})

    def test_order_rows_query_count(self):
        # access cost: orders grow with use: 20 orders cost the queries of 2, lines included
        self._need("cmc.profit.order", "order_profit")

        def compute(count):
            orders = self.env["sale.order"].sudo().concat(*[self._a5_order(self.kanthal, self.product, 1, confirm=False) for _index in range(count)])
            abc = self._a5_abc({"ORD": [(obj, 1) for obj in self._a5_order_objects(orders)]})
            run = self._a5_run(abc, compute=False, cost_version_id=self.standard.id)
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            run.action_compute()
            self.env.flush_all()
            self.assertEqual(len(run.order_ids), count)
            return self.cr.sql_log_count - start

        budget = compute(2) + 5
        self.assertLessEqual(compute(20), budget)


@tagged("post_install", "-at_install")
class TestFs0408ChannelAndLine(A5Case):
    def _web(self):
        """Two customers on the Web: 200,000 - 120,000 = 80,000; 25,000 to serve them, 30,000 for the site and its campaigns."""
        web = self._a5_value("channel", "Web", "A5WEB")
        first, second = (self._a5_partner(name, web) for name in ("Web 1", "Web 2"))
        product = self.env["product.product"].create({"name": "Web item", "list_price": 100.0})
        self._invoice(first, [(product, 1200, 100.0, 0.0)], A5_DAY)
        self._invoice(second, [(product, 800, 100.0, 0.0)], A5_DAY)
        self._a5_activity("SERVE", "Serve the customers", 25000)
        self._a5_activity("SITE", "Run the site", 30000, level=False, layer="channel")
        abc = self._a5_abc({"SERVE": list(zip(self._a5_customer(first | second), (10, 15))), "SITE": [(self._a5_value_object(web), 1)]})
        return web, first | second, abc, self._a5_standard({product: 60.0})

    def _assert_web(self, run, web, customers):
        row = run.with_user(self.direction).channel_ids.filtered(lambda r: r.channel_value_id == web)
        self.assertRecordValues(row, [{"revenue": 200000.0, "served_margin": 55000.0, "channel_cost": -30000.0, "channel_margin": 25000.0}])
        self.assertEqual([self._customer(run, partner).customer_profit for partner in customers], [38000.0, 17000.0])
        self.assertEqual([self._customer(run, partner).channel_cost for partner in customers], [0.0, 0.0])

    def test_oracle_channel_layered(self):
        # FS-0408 AC-08 on the statement of FS-0312: already so since DL-308
        web, customers, abc, standard = self._web()
        self._assert_web(self._a5_run(abc, "layered", cost_version_id=standard.id), web, customers)

    def test_ac08_channel(self):
        # FS-0408 AC-08: margin of the channel 25,000; no customer takes a share of the 30,000
        self._need_layers("channel")
        web, customers, abc, standard = self._web()
        self._assert_web(self._a5_run(abc, cost_version_id=standard.id), web, customers)

    def test_ac10_capital_charge_per_line(self):
        # FS-0408 AC-10 (Kaplan & Cooper): 12 % on 420,000 = 50,400 -> -150,400 and +135,600, -14,800 in all; both methods
        self._need("cmc.profit.sbu", "capital_charge", "economic_profit")
        lines, costs, sold = [], {}, []
        for name, revenue, cost, opening, closing in (("Line 1", 686000.0, 500000.0, 400000.0, 440000.0), ("Line 2", 500000.0, 600000.0, 420000.0, 420000.0)):
            value = self.env["cmc.attribute.value"].create({"attribute_id": self.sbu_attribute.id, "name": name, "code": "A5%s" % name[-1]})
            product = self.env["product.product"].create({"name": name, "list_price": revenue, "cmc_attribute_value_ids": [Command.set(value.ids)]})
            costs[product] = cost
            sold.append((product, 1, revenue, 0.0))
            lines.append(Command.create({"sbu_value_id": value.id, "coin_open": opening, "coin_close": closing}))
        self._invoice(self._a5_partner("Buyer"), sold, A5_DAY)
        run = self._a5_run(False, "layered", without_service_costs=True, capital_rate=12.0, sbu_line_ids=lines, cost_version_id=self._a5_standard(costs).id)
        rows = run.sbu_ids.sorted(lambda row: row.sbu_value_id.name)
        self.assertRecordValues(rows, [
            {"mslc": 186000.0, "capital_charge": -50400.0, "economic_profit": 135600.0},
            {"mslc": -100000.0, "capital_charge": -50400.0, "economic_profit": -150400.0},
        ])
        self.assertAlmostEqual(sum(rows.mapped("economic_profit")), -14800.0, places=2)

    def _loan_run(self, **vals):
        """Frost: 30,000,000 of spending, 25,500,000 of ABC cost, 4,500,000 unused; granting a loan costs 90."""
        customer = self._a5_customer(self._a5_partner("Borrower"))
        self._a5_activity("LOAN", "Grant a loan", 10800000)
        self._a5_activity("BANK", "Run the accounts", 19200000)
        abc = self._a5_abc({"LOAN": [(customer, 100000)], "BANK": [(customer, 16500)]}, capacity={"LOAN": 120000, "BANK": 19200})
        self.assertAlmostEqual(abc.unused_capacity_cost, 4500000.0, msg="guard: the case of the book")
        return self._a5_run(abc, **vals)

    def test_ac11_full_service_cost(self):
        # FS-0408 AC-11: 4.5 / 25.5 = 17.65 % on the ABC cost, not 15 % on the spending: 90.00 + 15.88 + 13.50 = 119.38, with the caveat
        self._need("cmc.profit.run", "full_service_cost", "sga_rate", "unused_capacity_rate", "full_service_note", "full_service_ids")
        run = self._loan_run(full_service_cost=True, sga_rate=15.0).with_user(self.controller)
        self.assertAlmostEqual(run.unused_capacity_rate, 17.65, places=2)
        self.assertEqual(run.full_service_note, MSG_FULL_SERVICE)
        row = run.full_service_ids.filtered(lambda r: r.activity_id == self.acts["LOAN"].activity)
        self.assertRecordValues(row, [{"abc_cost": 90.0, "unused_cost": 15.88, "sga_cost": 13.5, "full_service_cost": 119.38}])

    def test_ac11_a_view_and_nothing_else(self):
        # FS-0408 par. 5.1: off by default; on, it moves no margin
        self._need("cmc.profit.run", "full_service_cost", "full_service_note", "full_service_ids")
        plain = self._loan_run()
        self.assertFalse(plain.full_service_ids)
        self.assertFalse(plain.full_service_note)
        viewed = self._a5_run(plain.abc_run_id, full_service_cost=True, sga_rate=15.0)
        self.assertAlmostEqual(viewed.operating_profit, plain.operating_profit, places=2)
        self.assertAlmostEqual(viewed.cost_to_serve_total, -25500000.0, places=2)
