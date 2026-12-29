"""Shared fixture of the lot E4 tests (FS-0108 stock consumptions, FS-0110 row H, QC-04, QC-10; AD-200, AD-201, AD-206).

Contract: docs/plans/2026-12-21-lotto-E4-contract.md. On top of ``F201bCommon`` («Alfa Meccanica», centres MON, MAN, MAG,
COM, the job C-101, the accounts 60.01 / 60.90, the natures N.MAT.01 / N.MAT.02, Analyst, Controller, Accountant):

- natures of the stock consumptions: Consumables (N.MAT.03), Goods (N.MAT.04), Inventory differences (N.INV.01);
- product categories (periodic valuation, standard cost): Spare parts and Consumables (at picking, Consumables), Raw
  materials (at picking, Direct raw materials), Goods (at customer delivery, Goods), Finished goods (at picking, with a
  nature: only the timing keeps the delivery out), Unconfigured (no nature);
- products at their stock cost: R1 30.00, K1 50.00, MR 40.00, M1 20.00, P1 45.00, R7 0.00, U1 10.00;
- a consumption location (usage ``production``: a return from it is possible, from an ``inventory`` location it is not);
- the actors of FS-0108 §3 without any CdG group: a Warehouse user (``stock.group_stock_user``) and a Stock manager
  (``stock.group_stock_manager``).

Everything the contract adds (category natures and timing, the «internal pick for center» picking type, the company
centres) is written in ``setUp`` through ``_e4_configure``: ``setUpClass`` uses core fields only, so each test goes red on
its own instead of the whole class erroring.
"""

from odoo import Command, fields
from odoo.tests.common import new_test_user

from odoo.addons.cmc_account.tests.f2_01b_common import F201bCommon
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

NO_LIMIT = 1e9
PICK_NO_CENTER = r"Indicate the destination cost center of the internal pick"
ZERO_COST = r"The product R7 was picked with cost 0: check the stock cost"


class E4Common(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env.user)
        cls.month = month_start(cls.today)
        cls.month_end = month_end(cls.today)
        Element = cls.env["cmc.cost.element"]
        cls.n_cons = Element.create({"name": "Materiali di consumo", "code": "N.MAT.03", "company_id": cls.company.id})
        cls.n_goods = Element.create({"name": "Merci", "code": "N.MAT.04", "company_id": cls.company.id})
        cls.n_inv = Element.create({"name": "Differenze inventariali", "code": "N.INV.01", "company_id": cls.company.id})

        Category = cls.env["product.category"].sudo()
        cls.categ_spare, cls.categ_cons, cls.categ_raw, cls.categ_goods, cls.categ_finished, cls.categ_plain = Category.create([
            {"name": "E4 Ricambi"}, {"name": "E4 Materiali di consumo"}, {"name": "E4 Materie prime"}, {"name": "E4 Merci"},
            {"name": "E4 Prodotti finiti"}, {"name": "E4 Non configurata"},
        ])
        categories = cls.categ_spare | cls.categ_cons | cls.categ_raw | cls.categ_goods | cls.categ_finished | cls.categ_plain
        categories.with_company(cls.company).write({"property_cost_method": "standard", "property_valuation": "periodic"})

        Product = cls.env["product.product"].sudo()
        specs = (
            ("r1", "R1", "E4 Ricambio R1", cls.categ_spare, 30.0),
            ("k1", "K1", "E4 Consumo K1", cls.categ_cons, 50.0),
            ("mr", "MR", "E4 Materia MR", cls.categ_raw, 40.0),
            ("m1", "M1", "E4 Merce M1", cls.categ_goods, 20.0),
            ("p1", "P1", "E4 Finito P1", cls.categ_finished, 45.0),
            ("r7", "R7", "E4 Ricambio R7", cls.categ_spare, 0.0),
            ("u1", "U1", "E4 Non configurato U1", cls.categ_plain, 10.0),
        )
        for key, code, name, categ, cost in specs:
            product = Product.create({"name": name, "default_code": code, "is_storable": True, "categ_id": categ.id})
            # standard_price is company dependent
            product.with_company(cls.company).standard_price = cost
            setattr(cls, key, product)

        cls.warehouse = cls._e4_warehouse(cls.company)
        cls.stock_loc = cls.warehouse.lot_stock_id
        cls.consumption_loc = cls.env["stock.location"].sudo().create({
            "name": "E4 Consumi interni", "usage": "production", "company_id": cls.company.id,
        })
        cls.customer_loc = cls.env.ref("stock.stock_location_customers")
        for product in (cls.r1, cls.k1, cls.mr, cls.m1, cls.p1, cls.r7, cls.u1):
            cls._e4_stock(product, 1000.0)

        cls.bianchi = cls.env["res.partner"].create({"name": "Bianchi Srl", "is_company": True})
        cls.rossi = cls.env["res.partner"].create({"name": "Rossi Spa", "is_company": True})
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.warehouse_user = new_test_user(
            cls.env, login="e4_warehouse", name="E4 Magazziniere", groups="base.group_user,stock.group_stock_user", **common,
        )
        cls.stock_manager = new_test_user(
            cls.env, login="e4_stock_manager", name="E4 Responsabile magazzino",
            groups="base.group_user,stock.group_stock_manager", **common,
        )

    def setUp(self):
        super().setUp()
        self._e4_configure()

    # ---- fixtures -----------------------------------------------------------------------------------------------------

    @classmethod
    def _e4_warehouse(cls, company):
        Warehouse = cls.env["stock.warehouse"].sudo()
        return Warehouse.search([("company_id", "=", company.id)], limit=1) or Warehouse.create(
            {"name": "E4 %s" % company.name, "code": "E4W%s" % company.id, "company_id": company.id}
        )

    @classmethod
    def _e4_stock(cls, product, qty, location=None):
        # why _update_available_quantity: on-hand stock without a stock move, so no consumption line is produced
        cls.env["stock.quant"].sudo()._update_available_quantity(product, location or cls.stock_loc, qty)

    def _e4_configure(self):
        """The CdG configuration of FS-0108 §5.1, §5.3 and of the company (contract §1-§3)."""
        company = self.company
        for categ, nature, timing in (
            (self.categ_spare, self.n_cons, "pick"), (self.categ_cons, self.n_cons, "pick"), (self.categ_raw, self.n_mat, "pick"),
            (self.categ_goods, self.n_goods, "delivery"), (self.categ_finished, self.n_mat, "pick"),
        ):
            # the nature is company dependent: each company of a shared category has its own
            categ.sudo().with_company(company).write({"cmc_consumption_element_id": nature.id, "cmc_consumption_timing": timing})
        company.sudo().write({
            "cmc_inventory_center_id": self.mag.id, "cmc_inventory_element_id": self.n_inv.id, "cmc_goods_center_id": self.com.id,
        })
        self.pick_type = self.env["stock.picking.type"].sudo().create({
            "name": "E4 Prelievo interno per centro", "code": "internal", "sequence_code": "E4PI", "company_id": company.id,
            "warehouse_id": self.warehouse.id, "default_location_src_id": self.stock_loc.id,
            "default_location_dest_id": self.consumption_loc.id, "cmc_center_pick": True,
        })
        self.out_type = self.warehouse.out_type_id

    # ---- operations of the warehouse (run as the real users) ----------------------------------------------------------

    def _transfer(self, lines, picking_type=None, center=None, job=None, partner=None, user=None, validate=True, dest=None):
        """A transfer of `lines` [(product, qty)], validated by the Warehouse user unless ``validate=False``."""
        picking_type = picking_type or self.pick_type
        src = picking_type.default_location_src_id or self.stock_loc
        dest = dest or picking_type.default_location_dest_id
        vals = {
            "picking_type_id": picking_type.id, "location_id": src.id, "location_dest_id": dest.id,
            "move_ids": [
                Command.create({"product_id": product.id, "product_uom_qty": qty, "location_id": src.id, "location_dest_id": dest.id})
                for product, qty in lines
            ],
        }
        if center:
            vals["cmc_center_id"] = center.id
        if job:
            vals["cmc_job_id"] = job.id
        if partner:
            vals["partner_id"] = partner.id
        picking = self.env["stock.picking"].with_user(user or self.warehouse_user).create(vals)
        if validate:
            self._validate(picking, user=user)
        return picking

    def _validate(self, picking, user=None):
        picking = picking.with_user(user or self.warehouse_user)
        if picking.state == "draft":
            picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        result = picking.button_validate()
        self.assertIs(result, True, "precondition: the transfer is validated without a wizard")
        self.assertEqual(picking.state, "done", "precondition: the transfer is done")
        return picking

    def _deliver(self, product, qty, partner, user=None):
        return self._transfer([(product, qty)], picking_type=self.out_type, partner=partner, user=user, dest=self.customer_loc)

    def _return(self, picking, qty, user=None):
        """The core return wizard on `picking` for `qty` of its first move, validated."""
        user = user or self.warehouse_user
        wizard = self.env["stock.return.picking"].with_user(user).with_context(
            active_id=picking.id, active_ids=picking.ids, active_model="stock.picking",
        ).create({})
        wizard.product_return_moves.filtered(lambda line: line.move_id == picking.move_ids[:1]).quantity = qty
        action = wizard.action_create_returns()
        return self._validate(self.env["stock.picking"].browse(action["res_id"]), user=user)

    def _scrap(self, product, qty, user=None):
        scrap = self.env["stock.scrap"].with_user(user or self.warehouse_user).create({
            "product_id": product.id, "scrap_qty": qty, "company_id": self.company.id, "location_id": self.stock_loc.id,
        })
        scrap.action_validate()
        self.assertEqual(scrap.state, "done", "precondition: the scrap is done")
        return scrap

    def _inventory(self, product, counted, accounting_date=None, user=None):
        """An inventory adjustment of `product` in the stock location to `counted`, applied by the Stock manager."""
        Quant = self.env["stock.quant"].with_user(user or self.stock_manager).with_context(inventory_mode=True)
        quant = Quant.search([("product_id", "=", product.id), ("location_id", "=", self.stock_loc.id)], limit=1)
        vals = {"inventory_quantity": counted}
        if accounting_date:
            vals["accounting_date"] = accounting_date
        quant.write(vals)
        quant.action_apply_inventory()
        return self.env["stock.move"].sudo().search(
            [("product_id", "=", product.id), ("is_inventory", "=", True)], order="id desc", limit=1,
        )

    # ---- readers ----------------------------------------------------------------------------------------------------

    def _lines(self, moves):
        """The consumption lines of `moves` (sudo: they are checked as stored, whoever validated the moves)."""
        return self.env["account.analytic.line"].sudo().search([("cmc_stock_move_id", "in", moves.ids)], order="id")

    def _anomalies(self, moves):
        return self.env["cmc.operational.anomaly"].sudo().search([("stock_move_id", "in", moves.ids)])
