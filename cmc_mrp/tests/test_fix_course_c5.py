"""Fix anomalie pre-corso, corsia C5, on ``cmc_mrp`` (ADR_fix: M60 via K12, M89, M90, M91).

CONTRACT
- M60 / M90 (K12): the workcenter labour line (MOD) of a work order is DIRECT only when
  ``account.analytic.line._cmc_is_direct_labour()`` holds: cost object set (the finished product of an MO with a CMC
  center) AND center of type ``intermediate`` or ``final``. On an auxiliary center, or without cost object (MO without
  CMC center), the line stays ``cmc_directness = "indirect"``.
- M89: an unbuild reverses the material (MP) cost too: the components returned are booked back on the MO center at
  their value, element MP, cost object = the finished product; after a full unbuild the MP balance of the order on the
  center is 0 (see also ``test_mrp_integration.test_unbuild_reverses_material_cost``).
- M91 (coordinator decision): the exclusion stays entry-wide, WIP item included (lifting it would count the labour
  twice when the WIP account carries an analytic distribution, see ``test_mrp_labour_twin``). The unexplained amount
  of the original anomaly is closed by B3/M30: the excluded cost shows in ``excluded_amount`` of the COGE-COAN
  reconciliation, not in ``unexplained_amount``.
"""

from odoo.tests.common import TransactionCase, tagged

LABOUR_COST = 30.0  # 60 minutes x 30.0 / hour


class C5MrpCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL = cls.env["account.analytic.line"]
        cls.AA = cls.env["account.analytic.account"]
        cls.company = cls.env.company
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.final = cls._center("C5 Reparto finale", "final")
        cls.intermediate = cls._center("C5 Reparto intermedio", "intermediate")
        cls.auxiliary = cls._center("C5 Manutenzione", "auxiliary")
        cls.mp = cls.env.ref("cmc_base.cmc_element_mp")
        cls.mod = cls.env.ref("cmc_base.cmc_element_mod")

    @classmethod
    def _center(cls, name, center_type):
        return cls.AA.create({"name": name, "plan_id": cls.plan.id, "cmc_center_type": center_type})

    def _category(self, name, valuation="periodic"):
        return self.env["product.category"].create(
            {"name": name, "property_cost_method": "standard", "property_valuation": valuation}
        )

    def _mo(self, name, categ, workcenter=None, center=None, price=7.0, qty=3.0):
        comp = self.env["product.product"].create(
            {"name": "Comp %s" % name, "is_storable": True, "categ_id": categ.id, "standard_price": price}
        )
        finished = self.env["product.product"].create(
            {"name": "Fin %s" % name, "is_storable": True, "categ_id": categ.id, "standard_price": 0.0}
        )
        bom_vals = {
            "product_tmpl_id": finished.product_tmpl_id.id, "product_qty": 1.0, "type": "normal",
            "bom_line_ids": [(0, 0, {"product_id": comp.id, "product_qty": qty})],
        }
        if workcenter:
            bom_vals["operation_ids"] = [(0, 0, {"name": "Op", "workcenter_id": workcenter.id, "time_cycle_manual": 60.0})]
        bom = self.env["mrp.bom"].create(bom_vals)
        vals = {"product_id": finished.id, "product_qty": 1.0, "bom_id": bom.id}
        if center:
            vals["cmc_center_id"] = center.id
        return self.env["mrp.production"].create(vals)

    def _mark_done(self, mo, duration=None):
        mo.action_confirm()
        if duration is not None:
            mo.workorder_ids.duration = duration
        mo.qty_producing = 1.0
        for move in mo.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        mo.with_context(skip_consumption=True).button_mark_done()
        mo.invalidate_recordset()
        self.assertEqual(mo.state, "done")
        return mo


@tagged("post_install", "-at_install")
class TestFixCourseC5MrpLabour(C5MrpCase):
    """M60 / M90: one rule for direct labour, shared with the timesheet bridge (K12)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.categ = cls.env["product.category"].create(
            {"name": "C5 labour periodic", "property_cost_method": "standard", "property_valuation": "periodic"}
        )

    def _workcenter(self, center):
        return self.env["mrp.workcenter"].create(
            {"name": "WC %s" % center.name, "costs_hour": 30.0, "analytic_distribution": {str(center.id): 100}}
        )

    def _labour_lines(self, workcenter_center, mo_center):
        mo = self._mo("lab %s" % workcenter_center.name, self.categ, workcenter=self._workcenter(workcenter_center),
                      center=mo_center, price=0.0)
        self._mark_done(mo, duration=60.0)
        lines = mo.workorder_ids.wc_analytic_account_line_ids
        self.assertTrue(lines, "precondition: the workcenter labour line is booked")
        return lines

    def test_m60_labour_on_auxiliary_center_is_indirect(self):
        # M60 / K12: labour of a workcenter distributed on an auxiliary center is indirect, even with a cost object
        lines = self._labour_lines(self.auxiliary, self.final)
        self.assertTrue(all(lines.mapped("cmc_cost_object_id")), "precondition: the MO stamps its product")
        self.assertEqual(set(lines.mapped("cmc_directness")), {"indirect"})

    def test_m90_labour_without_cost_object_is_indirect(self):
        # M90 / K12: an MO without CMC center has no cost object -> its labour is not direct
        lines = self._labour_lines(self.intermediate, None)
        self.assertFalse(any(lines.mapped("cmc_cost_object_id")), "precondition: no cost object without CMC center")
        self.assertEqual(set(lines.mapped("cmc_directness")), {"indirect"})

    def test_m60_labour_on_intermediate_center_with_object_is_direct(self):
        # M60 / K12: productive (intermediate) center + cost object = direct labour, element MOD
        lines = self._labour_lines(self.intermediate, self.final)
        self.assertEqual(set(lines.mapped("cmc_directness")), {"direct"})
        self.assertEqual(lines.cmc_cost_element_id, self.mod)

    def test_m60_labour_on_final_center_with_object_is_direct(self):
        # M60 / K12: final center + cost object = direct labour
        lines = self._labour_lines(self.final, self.final)
        self.assertEqual(set(lines.mapped("cmc_directness")), {"direct"})


@tagged("post_install", "-at_install")
class TestFixCourseC5MrpUnbuild(C5MrpCase):
    """M89: disassembly is symmetric, the material cost goes back with the components."""

    def _unbuild(self, mo):
        unbuild = self.env["mrp.unbuild"].create(
            {"mo_id": mo.id, "product_qty": 1.0, "product_id": mo.product_id.id, "bom_id": mo.bom_id.id}
        )
        unbuild.action_validate()
        return unbuild

    def _mp_lines(self):
        return self.AL.search([("account_id", "=", self.final.id), ("cmc_cost_element_id", "=", self.mp.id)])

    def test_m89_unbuild_books_material_back_on_the_center(self):
        # M89: the components returned (3 x 7 = 21) are booked back as MP on the order center, product object
        mo = self._mark_done(self._mo("m89", self._category("C5 UNB"), center=self.final))
        booked = self._mp_lines()
        self.assertAlmostEqual(sum(booked.mapped("amount")), -21.0, places=2)
        self._unbuild(mo)
        reversal = self._mp_lines() - booked
        self.assertTrue(reversal, "M89: the unbuild must book the material reversal")
        self.assertAlmostEqual(sum(reversal.mapped("amount")), 21.0, places=2)
        self.assertEqual(reversal.cmc_cost_object_id, booked.cmc_cost_object_id)
        self.assertEqual(set(reversal.mapped("cmc_directness")), {"direct"})

    def test_m89_unbuild_reversal_is_idempotent(self):
        # M89: re-running the bridge on the done order does not book the reversal twice
        mo = self._mark_done(self._mo("m89i", self._category("C5 UNBI"), center=self.final))
        self._unbuild(mo)
        total = sum(self._mp_lines().mapped("amount"))
        mo._cmc_create_material_lines()
        self.assertAlmostEqual(sum(self._mp_lines().mapped("amount")), total, places=2)
        self.assertAlmostEqual(total, 0.0, places=2)

    def test_m89_unbuild_of_order_without_center_books_nothing(self):
        # M89 (guard): an MO outside CMC (no center) gets no reversal either
        before = self.AL.search_count([("cmc_cost_element_id", "=", self.mp.id)])
        mo = self._mark_done(self._mo("m89n", self._category("C5 UNBN")))
        self._unbuild(mo)
        self.assertEqual(self.AL.search_count([("cmc_cost_element_id", "=", self.mp.id)]), before)


@tagged("post_install", "-at_install")
class TestFixCourseC5MrpExclusion(C5MrpCase):
    """M91: the labour exclusion hits the labour journal item, not the whole entry (WIP stays in)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rt_categ = cls.env["product.category"].create(
            {"name": "C5 LABOUR RT", "property_cost_method": "standard", "property_valuation": "real_time"}
        )
        cls.labour_account = cls.env["account.account"].create(
            {"name": "C5 Manodopera assorbita", "code": "691955", "account_type": "expense"}
        )
        cls.wip_account = cls.env["account.account"].create(
            {"name": "C5 WIP produzione", "code": "139955", "account_type": "asset_current"}
        )
        location = cls.env["product.product"].with_company(cls.company).new({"categ_id": cls.rt_categ.id}).property_stock_production
        location.valuation_account_id = cls.wip_account
        cls.workcenter = cls.env["mrp.workcenter"].create({
            "name": "C5 WC Manodopera", "costs_hour": 30.0, "expense_account_id": cls.labour_account.id,
            "analytic_distribution": {str(cls.final.id): 100},
        })
        cls.env["account.analytic.distribution.model"].create({
            "account_prefix": cls.labour_account.code, "analytic_distribution": {str(cls.final.id): 100},
            "company_id": cls.company.id,
        })

    def _labour_entry(self):
        mo = self._mark_done(self._mo("m91", self.rt_categ, workcenter=self.workcenter, center=self.final, price=0.0),
                             duration=60.0)
        stamped = mo.workorder_ids.time_ids.account_move_line_id
        self.assertTrue(stamped, "precondition: core _post_labour posted the labour entry")
        return stamped.move_id

    def test_m91_wip_item_stays_excluded_and_is_explained_in_reconciliation(self):
        # M91: the WIP item stays excluded; its amount is explained in the COGE-COAN reconciliation, never unexplained
        entry = self._labour_entry()
        wip_items = entry.line_ids.filtered(lambda item: item.account_id == self.wip_account)
        self.assertTrue(wip_items, "precondition: the entry debits the WIP account")
        self.assertTrue(all(wip_items.mapped("cmc_excluded")))
        rec = self.env["cmc.coge.reconciliation"].create({
            "name": "C5 M91", "company_id": self.company.id,
            "date_from": entry.date.replace(day=1), "date_to": entry.date,
        })
        rec.action_compute()
        # the labour account is credited by the absorption: the excluded cost is negative, COGE carries the same figure
        self.assertAlmostEqual(rec.excluded_amount, -LABOUR_COST, places=2)
        self.assertAlmostEqual(rec.unexplained_amount, 0.0, places=2)

    def test_m91_labour_item_still_excluded(self):
        # M91 / AC4: the labour (expense) item and its analytic twin stay excluded, labour counted once
        entry = self._labour_entry()
        labour_items = entry.line_ids.filtered(lambda item: item.account_id == self.labour_account)
        self.assertTrue(labour_items)
        self.assertTrue(all(labour_items.mapped("cmc_excluded")))
        self.assertTrue(all(labour_items.analytic_line_ids.mapped("cmc_excluded")))
        self.assertAlmostEqual(self.final._cmc_cost_groups().get(self.final.id, 0.0), LABOUR_COST, places=2)
