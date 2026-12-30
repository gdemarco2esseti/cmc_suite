"""Acceptance FS-0209, comparison with the stock of Odoo and update of the standard cost (spec 02, lot G4)."""

from datetime import timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import freeze_time, tagged

from odoo.addons.cmc_base.models.cmc_utils import company_bounds
from odoo.addons.cmc_base.tests.day_common import CompanyDayMixin
from odoo.addons.cmc_full_costing.tests.sheet_common import SheetCommon


@tagged("post_install", "-at_install")
class TestStockComparison(CompanyDayMixin, SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1) or cls.env["stock.warehouse"].create(
            {"name": "SH", "code": "SHWH", "company_id": cls.company.id})
        cls.category = cls.env["product.category"].create({"name": "Finished"})
        cls.category.with_company(cls.company).property_cost_method = "standard"
        (cls.p1 | cls.p2).write({"is_storable": True, "categ_id": cls.category.id})
        cls.p1.with_company(cls.company).standard_price = 50
        cls.p2.with_company(cls.company).standard_price = 115
        cls.env["stock.quant"].with_company(cls.company)._update_available_quantity(cls.p1, cls.warehouse.lot_stock_id, 200)

    def _valued(self, confirm=True):
        run = self._costing()
        if confirm:
            run.closing_run_id.with_user(self.users["controller"]).action_cmc_confirm()
            run.with_user(self.users["controller"]).action_cmc_confirm()
        valuation = self.env["cmc.inventory.valuation"].with_user(self.users["analyst"]).create({"costing_run_id": run.id, "company_id": self.company.id})
        valuation.action_compute()
        return valuation

    def _line(self, valuation, product):
        return valuation.line_ids.filtered(lambda line: line.product_id == product)

    def test_comparison(self):
        valuation = self._valued()
        p1, p2 = self._line(valuation, self.p1), self._line(valuation, self.p2)
        self.assertEqual((p1.odoo_value, p1.value, p1.difference_value, round(p1.difference_percent, 2)), (10000.0, 10593.28, 593.28, 5.93))
        self.assertEqual((round(p2.difference_unit, 4), p2.value, p2.odoo_value), (-3.9759, 0.0, 0.0))

    def _receive(self, product, quantity, moment):
        move = self.env["stock.move"].with_company(self.company).create({
            "product_id": product.id, "product_uom_qty": quantity, "company_id": self.company.id,
            "location_id": self.env.ref("stock.stock_location_suppliers").id, "location_dest_id": self.warehouse.lot_stock_id.id})
        move._action_confirm()
        move.quantity = quantity
        move.picked = True
        move._action_done()
        move.date = moment
        return move

    def test_stock_at_midnight_of_the_company(self):
        """RN-001 (DL-547): Odoo ends a plain date at midnight UTC; the comparison ends it where the company works."""
        self._set_company_zone(self.company)
        run = self._costing()
        for record in (run.closing_run_id, run):
            record.with_user(self.users["controller"]).action_cmc_confirm()
        day = run.date_to
        _start, stop = company_bounds(self.company, day, day)
        self._receive(self.p1, 5, stop - timedelta(minutes=1))
        self._receive(self.p1, 7, stop)
        for env in self._callers(self.users["analyst"]):
            with freeze_time(stop + timedelta(days=10)):  # why: Odoo reads the stock of today when the date is not past
                valuation = env["cmc.inventory.valuation"].create({"costing_run_id": run.id, "company_id": self.company.id})
                valuation.action_compute()
            line = self._line(valuation, self.p1)
            self.assertEqual((line.odoo_quantity, line.odoo_value), (205.0, 10250.0))

    def test_approved_update_revalues_the_stock(self):
        valuation = self._valued()
        valuation.action_propose_standard_costs()
        proposal = valuation.proposal_ids.filtered(lambda proposal: proposal.product_id == self.p1)
        self.assertEqual((proposal.current_cost, proposal.proposed_cost, proposal.quantity, proposal.revaluation), (50.0, 52.97, 200.0, 594.0))
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            proposal.with_user(self.users["analyst"]).action_approve()
        proposal.with_user(self.users["controller"]).action_approve()
        product = self.p1.with_company(self.company)
        self.assertEqual((proposal.state, product.standard_price, product.total_value), ("done", 52.97, 10594.0))
        self.assertEqual((proposal.product_value_id.product_id, proposal.product_value_id.value), (self.p1, 52.97))
        with self.assertRaises(UserError):
            valuation.action_propose_standard_costs()

    def test_reset_keeps_the_decided_proposals(self):
        valuation = self._valued()
        valuation.action_propose_standard_costs()
        applied, other = valuation.proposal_ids.sorted("product_id")
        applied.with_user(self.users["controller"]).action_approve()
        valuation.action_reset_to_draft()
        self.assertFalse(other.exists())
        self.assertEqual((applied.exists().state, applied.product_id, applied.revaluation), ("done", self.p1, 594.0))

    def test_nobody_types_a_proposal(self):
        for user in ("direction", "analyst", "controller"):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                self.env["cmc.standard.cost.proposal"].with_user(self.users[user]).create(
                    {"product_id": self.p1.id, "company_id": self.company.id, "current_cost": 50, "proposed_cost": 1})

    def test_a_standard_prime_cost_is_not_proposed(self):
        # RN-150: standard + centers written back as the new standard would grow every month
        run = self._costing(prime_cost_source="standard")
        for record in (run.closing_run_id, run):
            record.with_user(self.users["controller"]).action_cmc_confirm()
        valuation = self.env["cmc.inventory.valuation"].with_user(self.users["analyst"]).create({"costing_run_id": run.id, "company_id": self.company.id})
        valuation.action_compute()
        with self.assertRaisesRegex(UserError, "would add the center costs again"):
            self._line(valuation, self.p1).action_propose_standard_cost()
        self.assertEqual(self.p1.with_company(self.company).standard_price, 50)

    def test_one_refused_product_does_not_stop_the_others(self):
        # RN-153
        self.env["account.analytic.line"].search([("cmc_cost_object_id", "=", self.objects[self.p2].id)]).unlink()
        valuation = self._valued()
        self.assertIn("No direct cost booked in the period for P2", valuation.warning_text)
        action = valuation.action_propose_standard_costs()
        self.assertEqual(valuation.proposal_ids.product_id, self.p1)
        self.assertIn("The prime cost of P2 is its standard cost", action["params"]["message"])

    def test_nobody_changes_a_proposal(self):
        valuation = self._valued()
        valuation.action_propose_standard_costs()
        with self.assertRaises(AccessError):
            valuation.proposal_ids[0].with_user(self.users["controller"]).proposed_cost = 1

    def test_below_the_threshold(self):
        self.company.cmc_standard_cost_threshold = 6
        with self.assertRaisesRegex(UserError, "differs by more than 6%"):
            self._valued().action_propose_standard_costs()

    def test_average_cost_is_refused(self):
        self.category.with_company(self.company).property_cost_method = "average"
        line = self._line(self._valued(), self.p1)
        with self.assertRaisesRegex(UserError, "P1 is valued in Odoo at .*verage.*: the update of the standard cost does not apply"):
            line.action_propose_standard_cost()

    def test_costing_must_be_confirmed(self):
        valuation = self._valued(confirm=False)
        valuation.action_propose_standard_costs()
        with self.assertRaisesRegex(UserError, "Confirm the full costing run of January 2027 first"):
            valuation.proposal_ids[0].with_user(self.users["controller"]).action_approve()

    def test_cost_changed_meanwhile(self):
        valuation = self._valued()
        valuation.action_propose_standard_costs()
        self.p1.with_company(self.company).standard_price = 51
        with self.assertRaisesRegex(UserError, "changed after the proposal"):
            valuation.proposal_ids.filtered(lambda proposal: proposal.product_id == self.p1).with_user(self.users["controller"]).action_approve()
