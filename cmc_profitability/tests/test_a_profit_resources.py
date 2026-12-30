"""ABC statement (FS-0408): resources read by the ABC run without a resource line, and orders in a foreign currency."""
from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from odoo.addons.cmc_base.tests.day_common import SUMMER, CompanyDayMixin

from .a5_common import A5_DAY, A5_FROM, A5_TO, A5Case


@tagged("post_install", "-at_install")
class TestAbcStatementSources(CompanyDayMixin, A5Case):
    def test_resource_with_flows_and_no_line_is_not_counted_twice(self):
        # a resource driven by a time survey, timesheets or a measure has no line: its ledger cost is read by the ABC run all the same
        customer = self._a5_partner("Served")
        self._a5_activity("SERVE", "Serve the customers", 100, layer="service")
        survey = self._a5_activity("SURVEY", "Serve by survey", 0, layer="service")
        product = self.env["product.product"].create({"name": "Surveyed item"})
        line = self._cost(survey.center, 40, day=A5_DAY, behavior="variable")
        line.product_id = product
        abc = self._a5_abc({"SERVE": [(self._a5_customer(customer), 1)]})
        self.assertAlmostEqual(self._a5_run(abc).booked_variable_cost, -40.0, places=2, msg="guard: not read without a flow")
        # why sudo and sentinel: a hand-made flow of the engine, the resource drivers that write it belong to another module version
        self.env["cmc.abc.flow"].sudo().with_context(cmc_run_state=CMC_RUN_STATE).create({
            "run_id": abc.id, "stage": "resource", "source_resource_id": survey.resource.id, "target_activity_id": survey.activity.id,
        })
        self.assertAlmostEqual(self._a5_run(abc).booked_variable_cost, 0.0, places=2)

    def test_order_in_a_foreign_currency_is_converted_at_its_date(self):
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        currency = self.setup_other_currency("CHF", rates=[("2026-01-01", 2.0), ("2026-07-01", 4.0)])
        customer = self._a5_partner("Abroad")
        product = self.env["product.product"].create({"name": "Exported item", "list_price": 100.0})
        standard = self._a5_standard({product: 30.0})
        first = self._a5_order(customer, product, 1, confirm=False)  # prepares the warehouse of the company
        first.unlink()
        pricelist = self.env["product.pricelist"].sudo().create({"name": "CHF", "currency_id": currency.id, "company_id": self.company.id})
        with freeze_time("2026-06-15 10:00:00"):
            order = self.env["sale.order"].sudo().with_company(self.company).create({
                "partner_id": customer.id, "company_id": self.company.id, "pricelist_id": pricelist.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 10, "price_unit": 100.0, "tax_ids": [Command.clear()]})],
            })
            order.action_confirm()
        self.assertEqual(order.currency_id, currency)
        self._a5_activity("ORD", "Handle an order", 50, layer="distribution")
        abc = self._a5_abc({"ORD": [(self._a5_order_objects(order), 1)]})
        run = self._a5_run(abc, cost_version_id=standard.id)
        self.assertRecordValues(run.order_ids, [{"revenue": 500.0, "product_cost": -300.0, "activity_cost": -50.0, "order_profit": 150.0}])

    def test_order_after_midnight_takes_the_cost_of_the_month_of_the_company(self):
        # DL-547: 00:30 of 1 July in Italy: the date and the standard cost are those of July, not of June
        if "sale.order" not in self.env:
            self.skipTest("sale is not installed")
        self._set_company_zone(self.company)
        customer = self._a5_partner("Night buyer")
        product = self.env["product.product"].create({"name": "Night item", "list_price": 100.0})
        standard = self.env["cmc.plan.version"].create({
            "name": "Two costs", "version_type": "budget", "company_id": self.company.id, "date_from": A5_FROM, "date_to": A5_TO})
        self.env["cmc.rate"]._cmc_publish(standard, [
            {"holder": self.env["cmc.cost.object"]._cmc_ensure_objects(product, company=self.company), "driver": self.units, "component": component,
             "date": month, "value": cost}
            for month, cost in ((date(2026, 6, 1), 30.0), (date(2026, 7, 1), 40.0)) for component in ("variable", "total")])
        standard.action_approve()
        order = self._a5_order(customer, product, 10)
        order.date_order = SUMMER[0]
        self._a5_activity("ORD", "Handle an order", 50, layer="distribution")
        abc = self._a5_abc({"ORD": [(self._a5_order_objects(order), 1)]})
        for env in self._callers(self.analyst):
            run = self._a5_run(abc, cost_version_id=standard.id, compute=False).with_env(env)
            run.action_compute()
            self.assertRecordValues(run.order_ids, [{"date": SUMMER[1], "product_cost": -400.0}])
