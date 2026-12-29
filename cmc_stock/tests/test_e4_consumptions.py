"""Lot E4: stock consumptions become analytic lines (FS-0108 AC-04, AC-05, AC-07, AC-08, AC-11, AC-12, §7.2, §11; AD-200).

Contract: docs/plans/2026-12-21-lotto-E4-contract.md. One consumption line per done move, created in sudo at the
validation (``stock.move._cmc_create_consumption_lines()``), linked by ``account.analytic.line.cmc_stock_move_id``:
pick for a centre -> the centre; pick for a job -> the job; scrap and inventory adjustment -> the company inventory
centre with the inventory nature; customer delivery of a category «at customer delivery» -> the company goods centre,
nature of the category, product cost object and customer; anything else (finished goods delivered) -> nothing.
Returns (``origin_returned_move_id``) give the opposite line. A move at zero cost gives no line and one anomaly.
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged

from .e4_common import PICK_NO_CENTER, ZERO_COST, E4Common


@tagged("post_install", "-at_install")
class TestE4Consumptions(E4Common):
    """FS-0108 US-01, US-03, US-05: the warehouse documents give consumptions valued at stock cost."""

    # ---- 1. pick for a centre / a job (AC-04, AC-05) ----------------------------------------------------------------

    def test_ac04_pick_without_center_is_refused(self):
        """FS-0108 AC-04 / §11: the Warehouse user validates an internal pick for centre without centre: refused."""
        picking = self._transfer([(self.r1, 100)], validate=False)
        with self.assertRaisesRegex(UserError, PICK_NO_CENTER), self.env.cr.savepoint():
            self._validate(picking)
        self.assertNotEqual(picking.state, "done", "the pick stays to do")
        self.assertFalse(self._lines(picking.move_ids), "no consumption without a centre")

    def test_ac04_pick_for_center_books_the_center(self):
        """FS-0108 AC-04: with centre MAN the validation succeeds and MAN receives 3,000.00 «Materiali di consumo»."""
        picking = self._transfer([(self.r1, 100)], center=self.man)
        move = picking.move_ids
        self.assertRecordValues(self._lines(move), [{
            "account_id": self.man.id, "company_id": self.company.id, "amount": -3000.00, "unit_amount": 100.0,
            "product_id": self.r1.id, "cmc_cost_element_id": self.n_cons.id, "cmc_stock_source": "pick",
            "cmc_stock_move_id": move.id, "general_account_id": False,
        }])

    def test_ac04_line_is_valued_at_the_move_value(self):
        """FS-0108 §11 «consumption valued at the stock cost of the move»: the line amount is the core move value."""
        move = self._transfer([(self.k1, 100)], center=self.mon).move_ids
        self.assertAlmostEqual(move.sudo().value, 5000.00, 2, msg="precondition: core values the move at done")
        self.assertAlmostEqual(self._lines(move).amount, -move.sudo().value, 2)

    def test_ac05_pick_for_job_books_the_job_only(self):
        """FS-0108 AC-05: a pick of 4,000.00 for the job C-101: C-101 receives «Materie prime dirette», no centre does."""
        move = self._transfer([(self.mr, 100)], job=self.c101).move_ids
        lines = self._lines(move)
        self.assertRecordValues(lines, [{
            "account_id": self.c101.id, "amount": -4000.00, "cmc_cost_element_id": self.n_mat.id, "cmc_stock_source": "pick",
        }])
        self.assertFalse(lines.cmc_center_id, "no centre receives the cost of the job")

    def test_ac05_job_on_a_center_pick_type_needs_no_center(self):
        """FS-0108 AC-05 / §5.3: the job is an alternative destination: the pick for a job is not refused for lack of centre."""
        picking = self._transfer([(self.mr, 10)], job=self.c101)
        self.assertEqual(picking.state, "done")

    def test_pick_type_flag_drives_the_requirement(self):
        """FS-0108 §5.3: only a type «internal pick for centre» requires the centre; a plain internal transfer does not."""
        plain = self.pick_type.sudo().copy({"name": "E4 Interno semplice", "sequence_code": "E4IS", "cmc_center_pick": False})
        picking = self._transfer([(self.r1, 5)], picking_type=plain)
        self.assertEqual(picking.state, "done")

    def test_unconfigured_category_gives_nothing(self):
        """Contract §1: the nature of the category switches the bridge on: a product of a category without nature gives no
        line and no anomaly (a company that has not configured the categories is untouched)."""
        move = self._transfer([(self.u1, 10)], center=self.mon).move_ids
        self.assertFalse(self._lines(move))
        self.assertFalse(self._anomalies(move))

    # ---- 2. inventory and scrap (AC-12) ---------------------------------------------------------------------------

    def test_ac12_inventory_loss_on_the_inventory_center(self):
        """FS-0108 AC-12: an inventory adjustment lowers the stock by 800.00: MAG receives «Differenze inventariali» 800.00."""
        move = self._inventory(self.m1, 960.0)
        self.assertRecordValues(self._lines(move), [{
            "account_id": self.mag.id, "amount": -800.00, "unit_amount": 40.0, "cmc_cost_element_id": self.n_inv.id,
            "cmc_stock_source": "inventory",
        }])

    def test_ac12_inventory_gain_is_a_negative_cost(self):
        """FS-0108 §7.2: an inventory gain of 10 x 30.00 is an inventory difference of the opposite sign on MAG."""
        move = self._inventory(self.r1, 1010.0)
        self.assertRecordValues(self._lines(move), [{
            "account_id": self.mag.id, "amount": 300.00, "cmc_cost_element_id": self.n_inv.id, "cmc_stock_source": "inventory",
        }])

    def test_scrap_on_the_inventory_center(self):
        """FS-0108 §2 / contract §2: a scrap of 5 R1 (150.00) by the Warehouse user goes to MAG as an inventory difference."""
        scrap = self._scrap(self.r1, 5)
        self.assertRecordValues(self._lines(scrap.move_ids), [{
            "account_id": self.mag.id, "amount": -150.00, "cmc_cost_element_id": self.n_inv.id, "cmc_stock_source": "scrap",
        }])

    # ---- 3. deliveries (AC-07, AC-08) -------------------------------------------------------------------------------

    def test_ac07_goods_at_delivery_with_customer(self):
        """FS-0108 AC-07: «Merci» at customer delivery, M1 at 20.00: the delivery of 50 M1 to Bianchi Srl gives a consumption of
        1,000.00, nature Merci, product M1 (cost object) and customer Bianchi Srl, on the goods centre of the company."""
        move = self._deliver(self.m1, 50, self.bianchi).move_ids
        line = self._lines(move)
        product_object = self.env["cmc.cost.object"]._cmc_ensure_objects(self.m1, company=self.company)
        self.assertRecordValues(line, [{
            "account_id": self.com.id, "amount": -1000.00, "unit_amount": 50.0, "product_id": self.m1.id,
            "partner_id": self.bianchi.id, "cmc_cost_element_id": self.n_goods.id, "cmc_stock_source": "delivery",
            "cmc_cost_object_id": product_object.id,
        }])

    def test_ac07_goods_delivery_without_goods_center_is_an_anomaly(self):
        """Contract §2 / AD-206: no goods centre in the company: the delivery is validated, no line, one anomaly."""
        self.company.sudo().cmc_goods_center_id = False
        move = self._deliver(self.m1, 5, self.bianchi).move_ids
        self.assertFalse(self._lines(move))
        self.assertRecordValues(self._anomalies(move), [{"kind": "missing_center", "company_id": self.company.id}])
        self.assertRegex(self._anomalies(move).name, "has no cost center")

    def test_ac08_finished_goods_delivery_gives_no_consumption(self):
        """FS-0108 AC-08: P1 (Prodotti finiti, at picking) delivered to Rossi Spa: no consumption; the delivery keeps its stock
        cost for the margins (core move value)."""
        move = self._deliver(self.p1, 100, self.rossi).move_ids
        self.assertFalse(self._lines(move), "the cost of finished goods is on the manufacturing orders")
        self.assertAlmostEqual(move.sudo().value, 4500.00, 2, msg="the delivered quantity keeps its stock cost")

    # ---- 4. returns (invariant contract) ----------------------------------------------------------------------------

    def test_return_of_a_pick_is_a_negative_consumption(self):
        """Invariant contract (returns via origin_returned_move_id): 10 R1 picked for MAN (300.00), 4 returned: the return
        gives +120.00 on MAN with the same nature; MAN nets 180.00 and the return line stays in the cost base."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        back = self._return(picking, 4)
        self.assertEqual(back.move_ids.origin_returned_move_id, picking.move_ids, "precondition: a core return")
        line = self._lines(back.move_ids)
        self.assertRecordValues(line, [{
            "account_id": self.man.id, "amount": 120.00, "unit_amount": -4.0, "cmc_cost_element_id": self.n_cons.id,
            "cmc_stock_source": "pick",
        }])
        both = self._lines(picking.move_ids | back.move_ids)
        self.assertAlmostEqual(sum(both.mapped("amount")), -180.00, 2)
        AnalyticLine = self.env["account.analytic.line"].sudo()
        self.assertEqual(AnalyticLine.search(Domain(AnalyticLine._cmc_cost_base_domain()) & Domain("id", "=", line.id)), line,
                         "the return nets the pick in the cost base")

    def test_return_of_goods_delivery_mirrors_the_line(self):
        """AC-07 + returns: 50 M1 delivered to Bianchi (1,000.00), 10 returned: +200.00 on the goods centre, same customer."""
        delivery = self._deliver(self.m1, 50, self.bianchi)
        back = self._return(delivery, 10)
        self.assertRecordValues(self._lines(back.move_ids), [{
            "account_id": self.com.id, "amount": 200.00, "partner_id": self.bianchi.id, "cmc_cost_element_id": self.n_goods.id,
        }])

    # ---- 5. zero cost (AC-11) ---------------------------------------------------------------------------------------

    def test_ac11_zero_cost_pick_is_an_anomaly(self):
        """FS-0108 AC-11 / §7.2: R7 at cost 0 picked (10 pz) for MON: the pick is validated, no line, and the anomalies report
        «The product R7 was picked with cost 0: check the stock cost»."""
        move = self._transfer([(self.r7, 10)], center=self.mon).move_ids
        self.assertFalse(self._lines(move), "a zero line is not a consumption")
        anomaly = self._anomalies(move)
        self.assertRecordValues(anomaly, [{
            "kind": "zero_cost", "company_id": self.company.id, "product_id": self.r7.id, "quantity": 10.0, "date": self.today,
            "stock_move_id": move.id,
        }])
        self.assertRegex(anomaly.name, ZERO_COST)

    def test_ac11_anomaly_opens_the_transfer(self):
        """FS-0108 AC-11: the anomaly of a picked product opens the transfer to correct, as the Analyst who works it."""
        move = self._transfer([(self.r7, 10)], center=self.mon).move_ids
        action = self._anomalies(move).with_user(self.analyst).action_open_source()
        self.assertEqual((action["res_model"], action["res_id"]), ("stock.picking", move.picking_id.id))
        move.picking_id.with_user(self.analyst).check_access("read")

    def test_ac11_anomaly_is_not_duplicated(self):
        """US-05: running the collection again on the same move does not duplicate lines nor anomalies."""
        moves = self._transfer([(self.r7, 10), (self.r1, 10)], center=self.mon).move_ids
        moves.sudo()._cmc_create_consumption_lines()
        self.assertEqual(len(self._lines(moves)), 1)
        self.assertEqual(len(self._anomalies(moves)), 1)

    # ---- 6. batch and cost of access --------------------------------------------------------------------------------

    def _bulk_products(self, count, prefix):
        products = self.env["product.product"].sudo().create([
            {"name": "E4 %s %s" % (prefix, index), "is_storable": True, "categ_id": self.categ_spare.id} for index in range(count)
        ])
        for product in products:
            product.with_company(self.company).standard_price = 2.0
            self._e4_stock(product, 50.0)
        return products

    def _bridge_queries(self, count, prefix):
        """Queries of the collection of a pick of `count` moves, re-run on moves whose lines were removed."""
        products = self._bulk_products(count, prefix)
        moves = self._transfer([(product, 5) for product in products], center=self.mon).move_ids
        self.assertEqual(len(self._lines(moves)), count, "precondition: one line per move")
        # why sudo: the test removes the lines (open month) to measure the collection alone, not the core validation
        self._lines(moves).unlink()
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        moves.sudo()._cmc_create_consumption_lines()
        self.env.flush_all()
        queries = self.cr.sql_log_count - before
        self.assertEqual(len(self._lines(moves)), count, "the collection recreated one line per move")
        return queries

    def test_collection_query_count_independent_of_moves(self):
        """ADR NFR (batched readers) / AD-200: collecting 3 moves and 30 moves costs the same queries (+2 noise)."""
        small = self._bridge_queries(3, "S")
        large = self._bridge_queries(30, "L")
        self.assertLessEqual(large, small + 2, "the collection grows with the moves: %s -> %s" % (small, large))

    # ---- 7. rights with the real users ------------------------------------------------------------------------------

    def test_rights_warehouse_user_never_gets_a_controlling_error(self):
        """FS-0108 §3 / AD-206: the Warehouse user (no CdG group) validates a pick for MAN and a scrap: no error, the lines exist;
        he cannot read the anomalies of the CdG."""
        self.assertFalse(self.warehouse_user.has_group("cmc_base.group_cmc_user"), "precondition: no CdG group")
        picking = self._transfer([(self.r1, 2)], center=self.man, user=self.warehouse_user)
        scrap = self._scrap(self.k1, 1, user=self.warehouse_user)
        self.assertEqual(len(self._lines(picking.move_ids | scrap.move_ids)), 2)
        with self.assertRaises(AccessError):
            self.env["cmc.operational.anomaly"].with_user(self.warehouse_user).search([])

    def test_rights_analyst_reads_anomalies(self):
        """FS-0108 §3: the Analyst works the anomalies of the operational sources."""
        move = self._transfer([(self.r7, 1)], center=self.mon).move_ids
        self.assertEqual(
            self.env["cmc.operational.anomaly"].with_user(self.analyst).search([("stock_move_id", "=", move.id)]), self._anomalies(move),
        )

    def test_rights_controller_configures_the_category(self):
        """FS-0108 §3 / §5.1: the Controller links a category to its nature and timing."""
        self.categ_plain.with_user(self.controller).with_company(self.company).write(
            {"cmc_consumption_element_id": self.n_mat.id, "cmc_consumption_timing": "pick"}
        )
        self.assertEqual(self.categ_plain.with_company(self.company).cmc_consumption_element_id, self.n_mat)

    def test_rights_stock_manager_cannot_configure_the_nature(self):
        """FS-0108 §3: the nature of a category is CdG configuration: a Stock manager without CdG groups is refused."""
        with self.assertRaises(AccessError):
            self.categ_plain.with_user(self.stock_manager).with_company(self.company).write(
                {"cmc_consumption_element_id": self.n_mat.id}
            )

    def test_rights_stock_manager_applies_inventory(self):
        """FS-0108 §3 «Magazziniere»: an inventory applied by the Stock manager (no CdG) books MAG without error."""
        self.assertFalse(self.stock_manager.has_group("cmc_base.group_cmc_user"), "precondition: no CdG group")
        move = self._inventory(self.k1, 999.0, user=self.stock_manager)
        self.assertEqual(self._lines(move).account_id, self.mag)

    # ---- 8. multi-company ---------------------------------------------------------------------------------------------

    def test_multi_company_nature_and_center_per_company(self):
        """ADR NFR multi-company: the same category carries a different nature in company Beta; a pick of Beta books Beta's
        centre with Beta's nature and company, and never Alfa's."""
        beta = self.setup_other_company(name="E4 Beta")["company"]
        beta_center = self.env["account.analytic.account"].create(
            {"name": "E4 Beta MAN", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        beta_nature = self.env["cmc.cost.element"].create({"name": "Consumi Beta", "code": "N.MAT.03", "company_id": beta.id})
        self.categ_spare.sudo().with_company(beta).write({"cmc_consumption_element_id": beta_nature.id, "cmc_consumption_timing": "pick"})
        self.categ_spare.sudo().with_company(beta).write({"property_cost_method": "standard", "property_valuation": "periodic"})
        self.r1.with_company(beta).standard_price = 33.0
        warehouse = self._e4_warehouse(beta)
        self._e4_stock(self.r1, 100.0, location=warehouse.lot_stock_id)
        beta_type = self.env["stock.picking.type"].sudo().create({
            "name": "E4 Beta prelievo", "code": "internal", "sequence_code": "E4BP", "company_id": beta.id,
            "warehouse_id": warehouse.id, "default_location_src_id": warehouse.lot_stock_id.id,
            "default_location_dest_id": self.env["stock.location"].sudo().create(
                {"name": "E4 Beta consumi", "usage": "production", "company_id": beta.id}
            ).id,
            "cmc_center_pick": True,
        })
        beta_user = new_test_user(
            self.env, login="e4_beta_warehouse", name="E4 Beta Magazziniere", groups="base.group_user,stock.group_stock_user",
            company_id=beta.id, company_ids=[Command.set(beta.ids)],
        )
        move = self._transfer([(self.r1, 10)], picking_type=beta_type, center=beta_center, user=beta_user).move_ids
        self.assertRecordValues(self._lines(move), [{
            "company_id": beta.id, "account_id": beta_center.id, "amount": -330.00, "cmc_cost_element_id": beta_nature.id,
        }])

    def test_multi_company_center_of_another_company_refused(self):
        """ADR NFR multi-company: the centre of the pick must belong to the company of the pick (check_company)."""
        beta = self.setup_other_company(name="E4 Gamma")["company"]
        foreign = self.env["account.analytic.account"].create(
            {"name": "E4 Gamma MAN", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        with self.assertRaisesRegex(UserError, "company inconsistencies"):
            self._transfer([(self.r1, 1)], center=foreign, validate=False, user=self.stock_manager)

    # ---- RN-109 ---------------------------------------------------------------------------------------------------------

    def test_rn109_center_pick_type_needs_a_destination_not_valued(self):
        """RN-109 (a): a type that picks for a center and goes to an internal location would ask the center and book nothing."""
        with self.assertRaisesRegex(ValidationError, "not valued"), self.env.cr.savepoint():
            self.pick_type.sudo().default_location_dest_id = self.stock_loc
        with self.assertRaisesRegex(ValidationError, "not valued"), self.env.cr.savepoint():
            self.pick_type.sudo().default_location_dest_id = False

    def test_rn109_preloaded_internal_pick_for_center(self):
        """RN-109 (a): the type of the spec is preloaded, picks for a center and goes to a location that is not valued."""
        picking_type = self.env.ref("cmc_stock.picking_type_internal_pick_center").sudo()
        self.assertRecordValues(picking_type, [{"cmc_center_pick": True, "code": "internal"}])
        self.assertFalse(picking_type.default_location_dest_id._should_be_valued())

    def test_rn109_not_valued_move_of_a_center_pick_is_an_anomaly(self):
        """RN-109 (a): defensive, a done move of a center pick that the valuation ignores is flagged, once."""
        move = self._transfer([(self.r1, 2)], center=self.man).move_ids
        move.sudo()._cmc_flag_not_valued(move.sudo())
        move.sudo()._cmc_flag_not_valued(move.sudo())
        self.assertRecordValues(self._anomalies(move), [{"kind": "not_valued", "amount": 60.0}])

    def test_rn109_anomaly_carries_the_amount(self):
        """RN-109 (b): the anomaly of a missing center says how much is not booked: 5 M1 at 20.00."""
        self.company.sudo().cmc_goods_center_id = False
        move = self._deliver(self.m1, 5, self.bianchi).move_ids
        self.assertRecordValues(self._anomalies(move), [{"kind": "missing_center", "amount": 100.0}])

    def test_rn109_book_again_after_the_correction(self):
        """RN-109 (b): the goods center is set, the Analyst books again: the line is born and the anomaly is archived."""
        self.company.sudo().cmc_goods_center_id = False
        move = self._deliver(self.m1, 5, self.bianchi).move_ids
        anomaly = self._anomalies(move)
        self.company.sudo().cmc_goods_center_id = self.com
        anomaly.with_user(self.analyst).action_book_again()
        self.assertRecordValues(self._lines(move), [{"account_id": self.com.id, "amount": -100.00, "cmc_stock_source": "delivery"}])
        self.assertFalse(anomaly.active)

    def test_rn109_book_again_without_the_correction_says_what_is_missing(self):
        """RN-109 (b): nothing corrected: the Analyst is told what is still missing, the anomaly stays."""
        self.company.sudo().cmc_goods_center_id = False
        move = self._deliver(self.m1, 5, self.bianchi).move_ids
        anomaly = self._anomalies(move)
        with self.assertRaisesRegex(UserError, "has no cost center"), self.env.cr.savepoint():
            anomaly.with_user(self.analyst).action_book_again()
        self.assertTrue(anomaly.active)
        self.assertEqual(len(self._anomalies(move)), 1, "no duplicate")
        self.assertFalse(self._lines(move))
