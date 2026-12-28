"""Lot E8, the readers of the bridges that build their own domain over the analytic lines (AD-207): budget vs actual and
the tagged ABC pools must not read a figurative line."""

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_budget.tests.common import CmcBudgetCase, d
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestE8OwnDomainReaders(CmcBudgetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.center = cls._center("E8 bva")
        cls.version = cls._version(name="E8 bva 2033")
        cls._line(cls.version, cls.center, 2, 1000.0)
        cls.figurative = cls.env["cmc.cost.element"].create({"name": "E8 figurativo", "code": "E8.BVA.FIG", "cmc_kind": "figurative"})
        cls._cost(cls.center, 900.0, d(2, 10))
        cls.fig_line = cls._cost(cls.center, 500.0, d(2, 10), element=cls.figurative)
        cls.version.with_user(cls.manager).action_approve()

    def test_budget_vs_actual_without_figuratives(self):
        self.env.flush_all()
        rows = self.env["cmc.budget.bva"].search([("version_id", "=", self.version.id), ("center_id", "=", self.center.id)])
        self.assertEqual(sum(rows.mapped("actual_amount")), 900.0)

    def test_tagged_activity_pool_without_figuratives(self):
        activity = self.env["cmc.abc.activity"].create({"name": "E8 attivita", "code": "E8ACT"})
        self.fig_line.cmc_activity_id = activity
        pools = self.env["account.analytic.line"]._cmc_activity_pools(d(2), d(2, 28), self.fig_line.company_id)
        self.assertFalse(pools.get(activity.id))


@tagged("post_install", "-at_install")
class TestE8FigurativeNatureOfTheBridges(TransactionCase):
    """DL-223: the fields of the bridges that give their nature to posted lines, and the timesheet as a source."""

    MESSAGE = "A figurative nature cannot be used for the costs the system posts"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Element = cls.env["cmc.cost.element"]
        cls.figurative = Element.create({"name": "E8 figurativo", "code": "E8.BR.FIG", "cmc_kind": "figurative"})
        cls.real = Element.create({"name": "E8 reale", "code": "E8.BR.REAL"})

    def test_stock_fields_refuse_it(self):
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            self.env["product.category"].create({"name": "E8", "cmc_consumption_element_id": self.figurative.id})
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            self.env.company.cmc_inventory_element_id = self.figurative

    def test_nature_of_a_category_cannot_become_figurative(self):
        self.env["product.category"].create({"name": "E8", "cmc_consumption_element_id": self.real.id})
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            self.real.cmc_kind = "figurative"

    def test_bridges_declare_their_nature_fields_and_sources(self):
        self.assertIn(("cmc.transfer.charge", "element_id"), self.env["cmc.cost.element"]._cmc_nature_fields())
        self.assertLessEqual(
            {"cmc_stock_move_id", "cmc_mrp_move_id", "cmc_transfer_charge_id", "cmc_labour_transfer_id", "cmc_allocation_id", "project_id"},
            set(self.env["account.analytic.line"]._cmc_source_fields()),
        )

    def test_nature_of_a_timesheet_cannot_become_figurative(self):
        project = self.env["project.project"].create({"name": "E8", "allow_timesheets": True})
        employee = self.env["hr.employee"].create({"name": "E8 dipendente"})
        self.env["account.analytic.line"].create({
            "name": "E8 ore", "project_id": project.id, "employee_id": employee.id, "unit_amount": 1.0,
            "cmc_cost_element_id": self.real.id,
        })
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            self.real.cmc_kind = "figurative"

    def _line(self, **links):
        center = self.env["account.analytic.plan"].create({"name": "E8 piano"})
        account = self.env["account.analytic.account"].create({"name": "E8 centro", "plan_id": center.id})
        # why the sentinel: a work-order line is a result of the system, only the system writes it
        return self.env["account.analytic.line"].with_context(cmc_run_state=CMC_RUN_STATE).create({
            "name": "E8 riga", center._column_name(): account.id, "amount": -1.0, "cmc_cost_element_id": self.real.id, **links,
        })

    def _assert_hand_figurative_refused(self, line):
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            line.cmc_cost_element_id = self.figurative

    def test_rn131_line_of_a_stock_move(self):
        product = self.env["product.product"].create({"name": "E8 merce", "is_storable": True})
        move = self.env["stock.move"].create({
            "product_id": product.id, "product_uom_qty": 1.0, "location_id": self.env.ref("stock.stock_location_stock").id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
        })
        self._assert_hand_figurative_refused(self._line(cmc_stock_move_id=move.id))

    def test_rn131_line_of_a_work_order(self):
        product = self.env["product.product"].create({"name": "E8 prodotto", "is_storable": True})
        workcenter = self.env["mrp.workcenter"].create({"name": "E8 reparto"})
        production = self.env["mrp.production"].create({"product_id": product.id, "product_qty": 1.0})
        workorder = self.env["mrp.workorder"].create({
            "name": "E8 fase", "production_id": production.id, "workcenter_id": workcenter.id, "product_uom_id": product.uom_id.id,
        })
        self._assert_hand_figurative_refused(self._line(cmc_workorder_id=workorder.id))

    def test_transfer_charge_refuses_a_figurative_nature(self):
        plan = self.env["account.analytic.plan"].create({"name": "E8 piano servizi"})
        provider = self.env["account.analytic.account"].create({"name": "E8 servizio", "plan_id": plan.id, "cmc_center_type": "auxiliary"})
        with self.assertRaisesRegex(ValidationError, self.MESSAGE), self.env.cr.savepoint():
            self.env["cmc.transfer.charge"].create({
                "name": "E8", "date_from": "2026-10-01", "date_to": "2026-10-31", "provider_id": provider.id,
                "driver_id": self.env.ref("cmc_base.cmc_driver_headcount").id, "element_id": self.figurative.id,
            })
