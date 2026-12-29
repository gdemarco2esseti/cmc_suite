"""Lot F6: the driver «Sold quantity» (SOLD_QTY) and its collection from the customer invoices (FS-0104 §6, §7.1 step 1; RF-BAS-020).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F6: shared driver ``cmc_account.cmc_measure_sold_qty``, feeder
key ``account_sold_qty``; quantity of the posted customer invoice lines with a product, in the unit of the product, per product; credit
notes subtract. Fixed here where the contract leaves it open:
- the month is the accounting date of the invoice (``date``), as the driver INVOICE_LINES and the revenues of FS-0108;
- a credit note of a later month subtracts in its own month, which may be negative (FS-0108 AC-10: -5 pcs in November);
- ``measure_type``: empty or transaction, never duration or intensity (the contract says "empty as MRP_PRODUCED_QTY", which is
  transaction).
The invoices are posted by the accountant, the collection is run by the Analyst.
"""

from odoo import Command
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .e7_common import E7Common
from .f2_01b_common import NOV, NOV_DAY, OCT, OCT_28

DRIVER = "cmc_account.cmc_measure_sold_qty"
KEY = "account_sold_qty"
NO_LIMIT = 1e9


@tagged("post_install", "-at_install")
class TestF6SoldQuantity(E7Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.dozen = cls.env.ref("uom.product_uom_dozen")

    # ---- helpers ----------------------------------------------------------------------------------------------------

    def _sell(self, *rows, **kwargs):
        """A posted customer invoice of ``rows`` = [(product, quantity)] at 10.00."""
        return self._invoice([(product, quantity, 10.0, None, None) for product, quantity in rows], **kwargs)

    def _collect(self, month=OCT, date_to=None, company=None, user=None, keys=(KEY,)):
        self.env["cmc.measure.quantity"].with_user(user or self.analyst)._cmc_refresh_feeders(
            month, date_to or month_end(month), company=company or self.company, keys=keys and list(keys),
        )

    def _facts(self, company=None):
        # why sudo: the measures are checked as they are stored, whoever reads them
        return self.env["cmc.measure.quantity"].sudo().search(
            [("feeder_key", "=", KEY), ("company_id", "=", (company or self.company).id)], order="id",
        )

    def _sold(self, company=None, month=OCT):
        """{product: quantity} of the month."""
        facts = self._facts(company).filtered(lambda fact: fact.date == month)
        self.assertEqual(set(facts.cost_object_id.mapped("res_model")), {"product.product"} if facts else set())
        sold = {self.env["product.product"].browse(fact.cost_object_id.res_id): fact.quantity for fact in facts}
        self.assertEqual(len(sold), len(facts), "one measure per product")
        return sold

    # ---- driver -----------------------------------------------------------------------------------------------------

    def test_driver_is_shared_and_fed(self):
        """RF-BAS-020: the driver exists, shared by the companies, collected by the bridge, kept by an upgrade (noupdate)."""
        driver = self.env.ref(DRIVER, raise_if_not_found=False)
        self.assertTrue(driver, "the driver %s is missing" % DRIVER)
        self.assertRecordValues(driver, [{
            "code": "SOLD_QTY", "name": "Sold quantity", "company_id": False, "measure_kind": "statistical", "source": "feeder", "feeder_key": KEY,
        }])
        self.assertNotIn(driver.measure_type, ("duration", "intensity"))
        module, name = DRIVER.split(".")
        self.assertTrue(self.env["ir.model.data"].sudo().search([("module", "=", module), ("name", "=", name)]).noupdate)

    # ---- quantities -------------------------------------------------------------------------------------------------

    def test_quantity_per_product(self):
        """FS-0104 §6: October sold 100 + 20 pcs of P1 to two customers and 7 of P2: P1 120, P2 7, one measure per product of the
        Actual, without center."""
        self._sell((self.p1, 100.0), (self.p2, 7.0))
        self._sell((self.p1, 20.0), partner=self.bianchi, day=OCT_28)
        self._collect()
        self.assertEqual(self._sold(), {self.p1: 120.0, self.p2: 7.0})
        driver = self.env.ref(DRIVER)
        for fact in self._facts():
            self.assertRecordValues(fact, [{
                "driver_id": driver.id, "date": OCT, "center_id": False, "version_id": False, "origin": "automatic", "author_id": self.analyst.id,
            }])
            self.assertEqual(fact.cost_object_id.object_type, "product")

    def test_only_posted_customer_invoices_with_a_product(self):
        """Contract F6: a draft, a cancelled invoice, a vendor bill and a line without a product do not count."""
        self._sell((self.p1, 10.0))
        self._sell((self.p1, 1000.0), post=False)
        cancelled = self._sell((self.p1, 2000.0))
        cancelled.button_draft()
        cancelled.button_cancel()
        self._invoice([(None, 3000.0, 1.0, None, None), (self.p2, 4.0, 10.0, None, None)])
        self.env["account.move"].with_user(self.accountant).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": OCT_28, "date": OCT_28,
            "journal_id": self.company_data["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create({
                "product_id": self.p1.id, "quantity": 4000.0, "price_unit": 1.0, "account_id": self.acc_materials.id, "tax_ids": [Command.clear()],
            })],
        }).action_post()
        self._collect()
        self.assertEqual(self._sold(), {self.p1: 10.0, self.p2: 4.0})

    def test_credit_note_of_the_month_subtracts(self):
        """Contract F6: 100 pcs sold and 5 returned in October: 95."""
        self._sell((self.p1, 100.0))
        self._sell((self.p1, 5.0), move_type="out_refund", day=OCT_28)
        self._collect()
        self.assertEqual(self._sold(), {self.p1: 95.0})

    def test_credit_note_of_the_next_month_subtracts_there(self):
        """FS-0108 AC-10: the return of November is -5 pcs in November, October keeps its 100."""
        self._sell((self.p1, 100.0))
        self._sell((self.p1, 5.0), move_type="out_refund", day=NOV_DAY)
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._sold(month=OCT), self._sold(month=NOV)), ({self.p1: 100.0}, {self.p1: -5.0}))

    def test_quantity_in_the_unit_of_the_product(self):
        """Contract F6: 2 dozens and 3 units of P1 are 27 units; 1 dozen returned is -12; a product kept in dozens sold by 24 units
        is 2 dozens."""
        boxed = self.env["product.product"].create({"name": "F6 In dozzine", "default_code": "F6D", "uom_id": self.dozen.id})
        for product, quantity, uom, move_type in (
            (self.p1, 2.0, self.dozen, "out_invoice"), (self.p1, 3.0, self.unit, "out_invoice"), (self.p1, 1.0, self.dozen, "out_refund"),
            (boxed, 24.0, self.unit, "out_invoice"),
        ):
            move = self._sell((product, quantity), move_type=move_type, post=False)
            move.invoice_line_ids.product_uom_id = uom
            move.action_post()
            self.assertEqual((move.invoice_line_ids.quantity, move.invoice_line_ids.product_uom_id), (quantity, uom), "precondition")
        self._collect()
        self.assertEqual(self._sold(), {self.p1: 15.0, boxed: 2.0})

    # ---- companies, closed months, who collects, twice ----------------------------------------------------------------

    def test_company_isolation(self):
        """Contract: each company counts its own invoices."""
        other = self.setup_other_company(name="F6 other")["company"]
        self._sell((self.p1, 10.0))
        self._sell((self.p1, 70.0), company=other, user=self.env.user)
        self._collect()
        self.assertFalse(self._facts(other), "the collection of a company writes nothing on another one")
        self._collect(company=other, user=self.env.user)
        self.assertEqual((self._sold(), self._sold(other)), ({self.p1: 10.0}, {self.p1: 70.0}))
        self.assertEqual(self._facts(other).cost_object_id.company_id, other)

    def test_i1_closed_month_keeps_its_measure(self):
        """I1: October collected and closed, then an invoice of October and one of November: October keeps its 10, November is collected."""
        self._sell((self.p1, 10.0))
        self._collect()
        october = self._facts()
        self.assertEqual(october.mapped("quantity"), [10.0], "precondition: October is collected")
        self._close(OCT, threshold=NO_LIMIT)
        self._sell((self.p1, 500.0), day=OCT_28)
        self._sell((self.p1, 3.0), day=NOV_DAY)
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._sold(month=OCT), self._sold(month=NOV)), ({self.p1: 10.0}, {self.p1: 3.0}))
        self.assertFalse(october.history_ids)

    def test_i1_month_closed_before_the_first_collection(self):
        """I1: October closed without the measure: it does not appear later, November does."""
        self._sell((self.p1, 10.0))
        self._sell((self.p1, 3.0), day=NOV_DAY)
        self._close(OCT, threshold=NO_LIMIT)
        self._collect(OCT, date_to=month_end(NOV))
        self.assertEqual((self._sold(month=OCT), self._sold(month=NOV)), ({}, {self.p1: 3.0}))

    def test_analyst_without_accounting_rights_collects(self):
        """FS-0104 US-02: the Analyst has no invoicing group and runs the whole collection, as the engines do (no key given)."""
        self.assertFalse(self.analyst.has_group("account.group_account_invoice"), "precondition")
        self.assertFalse(self.env["account.move"].with_user(self.analyst).has_access("write"), "precondition")
        self._sell((self.p1, 10.0))
        self._collect(keys=None)
        self.assertEqual(self._sold(), {self.p1: 10.0})
        seen = self._facts().with_user(self.analyst)
        self.assertEqual((seen.quantity, seen.author_id), (10.0, self.analyst))
        self.assertIn("E7 P1", seen.cost_object_id.display_name)

    def test_second_collection_gives_the_same_figures(self):
        """AD-209: the same measures, no history; a cancelled invoice leaves at the next collection."""
        self._sell((self.p1, 10.0))
        cancelled = self._sell((self.p2, 6.0))
        self._collect()
        facts = self._facts()
        self.assertEqual(self._sold(), {self.p1: 10.0, self.p2: 6.0})
        self._collect()
        self.assertEqual((self._facts(), self._sold()), (facts, {self.p1: 10.0, self.p2: 6.0}))
        self.assertFalse(facts.history_ids)
        cancelled.button_draft()
        cancelled.button_cancel()
        self._collect()
        self.assertEqual(self._sold(), {self.p1: 10.0})

    def test_query_count_independent_of_the_lines(self):
        """NFR (AD-209): a collection over 2 lines or over 62 costs the same queries."""
        self._sell((self.p1, 1.0), (self.p2, 1.0))
        self._collect()
        self._sell((self.p1, 1.0), (self.p2, 1.0))
        few = self._count_queries(self._collect)
        self._sell(*([(self.p1, 1.0), (self.p2, 1.0)] * 30))
        many = self._count_queries(self._collect)
        self.assertEqual(self._sold(), {self.p1: 32.0, self.p2: 32.0})
        self.assertLessEqual(many, few + 3, "60 more lines must cost the queries of 2")
