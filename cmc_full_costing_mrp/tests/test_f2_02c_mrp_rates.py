"""Acceptance FS-0206 AC-12 and the manufacturing sources of the base per product (spec 02, lot G3)."""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_full_costing.tests.sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestMrpRates(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.workcenter = cls.env["mrp.workcenter"].create({"name": "Cutting", "costs_hour": 40.0, "company_id": cls.company.id, "cmc_center_id": cls.tag.id})

    def test_hourly_cost_needs_the_approval(self):
        pool = self.pools["TAG"].with_user(self.users["controller"])
        with self.assertRaises(UserError):
            pool.action_propose_hourly_cost()
        pool.workcenter_id = self.workcenter
        self._costing()
        proposal = self.env["cmc.workcenter.rate"].browse(pool.action_propose_hourly_cost()["res_id"])
        self.assertEqual((proposal.current_cost, proposal.proposed_cost, self.workcenter.costs_hour), (40.0, 48.04, 40.0))
        with self.assertRaises(AccessError):
            proposal.with_user(self.users["analyst"]).action_approve()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            proposal.with_user(self.users["controller"]).proposed_cost = 99
        proposal.with_user(self.users["controller"]).action_approve()
        self.assertEqual((self.workcenter.costs_hour, proposal.state, proposal.approved_by_id), (48.04, "done", self.users["controller"]))
        self.assertTrue(proposal.approved_on)
        with self.assertRaises(UserError):
            proposal.with_user(self.users["controller"]).action_approve()

    def test_standard_use_from_the_routing(self):
        for product, minutes in ((self.p1, 24), (self.p2, 36)):
            self.env["mrp.bom"].create({
                "product_tmpl_id": product.product_tmpl_id.id, "product_qty": 1, "company_id": self.company.id,
                "operation_ids": [(0, 0, {"name": "Cut", "workcenter_id": self.workcenter.id, "time_mode": "manual", "time_cycle_manual": minutes})]})
        self.pools["TAG"].consumption_source = "standard"
        run = self._costing(capacity_reference="actual")
        self.assertEqual((self._unit(run, self.p1), self._unit(run, self.p2)), (31.5143, 56.2513))

    def test_actual_hours_from_the_work_orders(self):
        hours = self.env.ref("cmc_mrp.cmc_measure_machine_hours")
        self.env["cmc.measure.quantity"].search([("driver_id", "=", self.measures["MACHINE"].id)]).unlink()
        absorbed = self.env.ref("cmc_mrp.cmc_element_absorbed_processing")
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1) or self.env["stock.warehouse"].create(
            {"name": "SH", "code": "SHWH", "company_id": self.company.id})
        for product, quantity in ((self.p1, 800), (self.p2, 600)):
            order = self.env["mrp.production"].create({
                "product_id": product.id, "product_qty": 1, "company_id": self.company.id, "picking_type_id": warehouse.manu_type_id.id,
                "workorder_ids": [(0, 0, {"name": "Cut", "workcenter_id": self.workcenter.id, "product_uom_id": product.uom_id.id})]})
            # the pair a done order posts, at the hourly cost of the work center; only the system writes it
            common = {
                "name": "hours", "unit_amount": quantity, "date": "2027-01-15", "company_id": self.company.id, "cmc_workorder_id": order.workorder_ids[:1].id,
                "cmc_is_relocation": True}
            self.env["account.analytic.line"].with_context(cmc_run_state=CMC_RUN_STATE).create([
                {**common, "account_id": self.mon.id, "amount": -40 * quantity, "cmc_cost_element_id": self.env.ref("cmc_mrp.cmc_element_internal_processing").id,
                 "cmc_cost_object_id": self.objects[product].id, "cmc_behavior": "variable", "cmc_directness": "direct"},
                {**common, "account_id": self.tag.id, "amount": 40 * quantity, "cmc_cost_element_id": absorbed.id, "cmc_behavior": "fixed"},
            ])
        self.pools["TAG"].driver_id = hours
        self.capacity["TAG"].driver_id = hours
        run = self._costing(capacity_reference="actual")
        # same products as without the transfer: the hours are charged once, at the rate of the period
        self.assertEqual((self._unit(run, self.p1), self._unit(run, self.p2)), (31.5143, 56.2513))
        self.assertEqual((self._sheet(run, self.p1).unit_prime, self._sheet(run, self.p2).unit_prime), (24.5, 60.0))

    def test_new_run_reads_the_production(self):
        values = self.env["cmc.costing.run"].with_context(default_base="pools").default_get(["base", "produced_measure_id"])
        self.assertEqual(values["produced_measure_id"], self.env.ref("cmc_mrp.cmc_measure_produced_qty").id)
        self.assertFalse(self.env["cmc.costing.run"].default_get(["base", "produced_measure_id"]).get("produced_measure_id"))
