"""Lot F6: the driver «Sales orders» (SALE_ORDERS) and its collection (FS-0104 §6, §7.1 step 1; RF-BAS-020).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F6: shared driver ``cmc_sale.cmc_measure_sale_orders``,
feeder key ``sale_orders``; number of ``sale.order`` in state sale, by ``date_order``, per customer (object type customer,
the commercial partner of ``partner_id``, as INVOICE_LINES and the profitability engine: RN-147).
The orders are made and confirmed by a salesperson, the collection is run by the Analyst.
"""

from datetime import datetime, time
from unittest.mock import patch

from odoo import Command
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_account.tests.e7_common import E7Common
from odoo.addons.cmc_account.tests.f2_01b_common import NOV, NOV_DAY, OCT, OCT_28, OCT_DAY
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start
from odoo.addons.cmc_base.tests.day_common import SUMMER, WINTER, CompanyDayMixin

DRIVER = "cmc_sale.cmc_measure_sale_orders"
KEY = "sale_orders"
NO_LIMIT = 1e9


@tagged("post_install", "-at_install")
class TestF6SaleOrders(CompanyDayMixin, E7Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # a service: with the inventory installed its order makes no transfer
        cls.service = cls.env["product.product"].create({"name": "F6 Assistenza", "type": "service", "list_price": 10.0})
        cls.seller = new_test_user(
            cls.env, login="f6_seller", name="F6 Venditore", groups="base.group_user,sales_team.group_sale_salesman",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    # ---- helpers ----------------------------------------------------------------------------------------------------

    def _order(self, partner, day=OCT_DAY, state="sale", lines=1, company=None, user=None):
        order = self.env["sale.order"].with_user(user or self.seller).with_company(company or self.company).create({
            "partner_id": partner.id, "company_id": (company or self.company).id,
            "order_line": [Command.create({"product_id": self.service.id, "product_uom_qty": 5.0, "price_unit": 10.0}) for _i in range(lines)],
        })
        if state in ("sale", "cancel"):
            order.action_confirm()
        if state == "sent":
            order.action_quotation_sent()
        if state == "cancel":
            order._action_cancel()
        # after the confirmation, that sets it to now; noon, so that no time zone moves the month
        order.date_order = datetime.combine(day, time(12))
        self.assertEqual(order.state, state, "precondition")
        return order

    def _collect(self, month=OCT, date_to=None, company=None, user=None, keys=(KEY,)):
        self.env["cmc.measure.quantity"].with_user(user or self.analyst)._cmc_refresh_feeders(
            month, date_to or month_end(month), company=company or self.company, keys=keys and list(keys),
        )

    def _facts(self, company=None):
        # why sudo: the measures are checked as they are stored, whoever reads them
        return self.env["cmc.measure.quantity"].sudo().search(
            [("feeder_key", "=", KEY), ("company_id", "=", (company or self.company).id)], order="id",
        )

    def _counts(self, company=None, month=OCT):
        """{customer: orders} of the month."""
        facts = self._facts(company).filtered(lambda fact: fact.date == month)
        self.assertEqual(set(facts.cost_object_id.mapped("res_model")), {"res.partner"} if facts else set())
        counts = {self.env["res.partner"].browse(fact.cost_object_id.res_id): fact.quantity for fact in facts}
        self.assertEqual(len(counts), len(facts), "one measure per customer")
        return counts

    # ---- driver -----------------------------------------------------------------------------------------------------

    def test_driver_is_shared_and_fed(self):
        """RF-BAS-020: the driver exists, shared by the companies, collected by the bridge, kept by an upgrade (noupdate)."""
        driver = self.env.ref(DRIVER, raise_if_not_found=False)
        self.assertTrue(driver, "the driver %s is missing" % DRIVER)
        self.assertRecordValues(driver, [{
            "code": "SALE_ORDERS", "name": "Sales orders", "company_id": False, "measure_kind": "statistical", "measure_type": "transaction",
            "source": "feeder", "feeder_key": KEY,
        }])
        module, name = DRIVER.split(".")
        self.assertTrue(self.env["ir.model.data"].sudo().search([("module", "=", module), ("name", "=", name)]).noupdate)

    # ---- counts -----------------------------------------------------------------------------------------------------

    def test_orders_per_customer(self):
        """FS-0104 §6: October has 2 orders of Rossi (one of three lines) and 1 of Bianchi: 2 and 1, orders and not lines."""
        self._order(self.rossi, lines=3)
        self._order(self.rossi, day=OCT_28)
        self._order(self.bianchi)
        self._collect()
        self.assertEqual(self._counts(), {self.rossi: 2.0, self.bianchi: 1.0})
        driver = self.env.ref(DRIVER)
        for fact in self._facts():
            self.assertRecordValues(fact, [{
                "driver_id": driver.id, "date": OCT, "center_id": False, "version_id": False, "origin": "automatic", "author_id": self.analyst.id,
            }])
            self.assertEqual(fact.cost_object_id.object_type, "customer")

    def test_only_confirmed_orders(self):
        """Contract F6: a draft, a quotation sent and a cancelled order do not count; a locked order is a confirmed one."""
        self._order(self.rossi)
        self._order(self.rossi).sudo().action_lock()
        for state in ("draft", "sent", "cancel"):
            self._order(self.rossi, state=state)
        self._order(self.bianchi, state="draft")
        self._collect()
        self.assertEqual(self._counts(), {self.rossi: 2.0})

    def test_month_of_the_order_date(self):
        """Contract F6: the month is that of ``date_order``."""
        self._order(self.rossi)
        self._order(self.rossi, day=NOV_DAY)
        self._order(self.bianchi, day=NOV_DAY)
        self._collect(OCT)
        self.assertEqual((self._counts(month=OCT), self._counts(month=NOV)), ({self.rossi: 1.0}, {}))
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._counts(month=OCT), self._counts(month=NOV)), ({self.rossi: 1.0}, {self.rossi: 1.0, self.bianchi: 1.0}))

    def test_month_of_the_company_whoever_collects(self):
        """DL-547: an order of 00:30 of the first of the month is of that month, once, for every caller."""
        self._set_company_zone(self.company)
        for moment, day in (WINTER, SUMMER):
            self._order(self.rossi).date_order = moment
            before = month_start(moment.date())
            for env in self._callers(self.analyst):
                for month in (before, day):
                    env["cmc.measure.quantity"]._cmc_refresh_feeders(month, month_end(month), company=self.company, keys=[KEY])
                self.assertEqual((self._counts(month=before), self._counts(month=day)), ({}, {self.rossi: 1.0}))

    # ---- RN-147: the customer is the commercial partner ---------------------------------------------------------------

    def _orders_of_company_contact_and_person(self):
        """October: 2 orders of Rossi Spa, 1 of its contact, 1 of a private person. Gives the order of the contact and the person."""
        person = self.env["res.partner"].create({"name": "F6 Anna Neri", "is_company": False})
        self.assertEqual(self.rossi_contact.commercial_partner_id, self.rossi, "precondition")
        self.assertEqual(person.commercial_partner_id, person, "precondition")
        self._order(self.rossi)
        self._order(self.rossi, day=OCT_28)
        self._order(person)
        return self._order(self.rossi_contact), person

    def test_rn147_contact_counts_on_its_company(self):
        """RN-147: 3 orders for Rossi Spa, the one of the contact included, and 1 for the person; the same at the second collection
        and after the order of the contact is moved to the company."""
        order, person = self._orders_of_company_contact_and_person()
        expected = {self.rossi: 3.0, person: 1.0}
        self._collect()
        facts = self._facts()
        self.assertEqual(self._counts(), expected)
        self._collect()
        self.assertEqual((self._facts(), self._counts()), (facts, expected), "the second collection changes nothing")
        order.partner_id = self.rossi
        self._collect()
        self.assertEqual((self._facts(), self._counts()), (facts, expected), "the customer is the same")
        self.assertFalse(facts.history_ids)

    def test_rn147_old_measure_of_the_contact_goes(self):
        """RN-147: a collection made before the fix left a measure on the contact: the next one of an open month removes it and gives
        its order to the company."""
        _order, person = self._orders_of_company_contact_and_person()
        Measure = self.env.registry["cmc.measure.quantity"]
        profiles = Measure._cmc_feeder_profiles

        def before_the_fix(model):
            return [{**profile, "object_field": "partner_id"} if profile["key"] == KEY else profile for profile in profiles(model)]

        with patch.object(Measure, "_cmc_feeder_profiles", before_the_fix):
            self._collect()
        self.assertEqual(self._counts(), {self.rossi: 2.0, self.rossi_contact: 1.0, person: 1.0}, "precondition: the old collection")
        self._collect()
        self.assertEqual(self._counts(), {self.rossi: 3.0, person: 1.0})

    # ---- companies, closed months, who collects, twice ----------------------------------------------------------------

    def test_company_isolation(self):
        """Contract: each company counts its own orders."""
        other = self.setup_other_company(name="F6 other")["company"]
        seller = new_test_user(
            self.env, login="f6_seller_other", name="F6 Venditore altra", groups="base.group_user,sales_team.group_sale_salesman",
            company_id=other.id, company_ids=[Command.set(other.ids)],
        )
        self._order(self.rossi)
        for _i in range(3):
            self._order(self.rossi, company=other, user=seller)
        self._collect()
        self.assertFalse(self._facts(other), "the collection of a company writes nothing on another one")
        self._collect(company=other, user=self.env.user)
        self.assertEqual((self._counts(), self._counts(other)), ({self.rossi: 1.0}, {self.rossi: 3.0}))
        self.assertEqual(self._facts(other).cost_object_id.company_id, other)

    def test_i1_closed_month_keeps_its_measure(self):
        """I1: October collected and closed, then two more orders dated October and one of November: only November is collected."""
        self._order(self.rossi)
        self._collect()
        october = self._facts()
        self.assertEqual(october.mapped("quantity"), [1.0], "precondition: October is collected")
        self._close(OCT, threshold=NO_LIMIT)
        self._order(self.rossi)
        self._order(self.bianchi)
        self._order(self.rossi, day=NOV_DAY)
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._counts(month=OCT), self._counts(month=NOV)), ({self.rossi: 1.0}, {self.rossi: 1.0}))
        self.assertFalse(october.history_ids)

    def test_i1_month_closed_before_the_first_collection(self):
        """I1: October closed without the measure: it does not appear later, November does."""
        self._order(self.rossi)
        self._order(self.rossi, day=NOV_DAY)
        self._close(OCT, threshold=NO_LIMIT)
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._counts(month=OCT), self._counts(month=NOV)), ({}, {self.rossi: 1.0}))

    def test_analyst_without_sales_rights_collects(self):
        """FS-0104 US-02: the Analyst cannot read a sales order and runs the whole collection, as the engines do (no key given)."""
        self.assertFalse(self.env["sale.order"].with_user(self.analyst).has_access("read"), "precondition")
        self._order(self.rossi)
        self._collect(keys=None)
        self.assertEqual(self._counts(), {self.rossi: 1.0})
        seen = self._facts().with_user(self.analyst)
        self.assertEqual((seen.quantity, seen.author_id), (1.0, self.analyst))
        self.assertIn("E7 Rossi Spa", seen.cost_object_id.display_name)

    def test_second_collection_gives_the_same_figures(self):
        """AD-209: the same measures, no history; an order cancelled later leaves at the next collection."""
        self._order(self.rossi)
        cancelled = self._order(self.bianchi)
        self._collect()
        facts = self._facts()
        self.assertEqual(self._counts(), {self.rossi: 1.0, self.bianchi: 1.0})
        self._collect()
        self.assertEqual((self._facts(), self._counts()), (facts, {self.rossi: 1.0, self.bianchi: 1.0}))
        self.assertFalse(facts.history_ids)
        cancelled._action_cancel()
        self._collect()
        self.assertEqual(self._counts(), {self.rossi: 1.0})

    def test_query_count_independent_of_the_orders(self):
        """NFR (AD-209): a collection over 2 more orders or over 20 more costs the same queries."""
        self._order(self.rossi)
        self._order(self.bianchi)
        self._collect()
        self._order(self.rossi)
        self._order(self.bianchi)
        few = self._count_queries(self._collect)
        for _i in range(10):
            self._order(self.rossi)
            self._order(self.bianchi)
        many = self._count_queries(self._collect)
        self.assertEqual(self._counts(), {self.rossi: 12.0, self.bianchi: 12.0})
        self.assertLessEqual(many, few + 3, "20 more orders must cost the queries of 2")
