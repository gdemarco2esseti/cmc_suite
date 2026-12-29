"""Lot F, piece F5 - FS-0104 AC-12, second half (§7.2): review the model when new products weigh on the revenues.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5. At the close of an Actual month (``_cmc_review_model``):
revenue of the month on products whose first revenue is after ``res.company.cmc_model_review_date`` / revenue of the month with a
product, compared with ``res.company.cmc_new_product_threshold`` (Float, default 10.0, in the settings). Above it, a to-do for who
closes: «Review the model: new products are 12% of the revenues since the last review» (whole percent). It never blocks.
Revenue = posted income journal items, credit notes net: the review works with the revenue routing off too.

Last review on 30/09/2026; P1 is sold since August, P2 for the first time in October unless the test says otherwise.
"""

from datetime import date

from odoo import Command
from odoo.tests.common import tagged

from .e7_common import E7Common
from .f2_01b_common import NOV, NOV_DAY, OCT, OCT_DAY

REVIEW = date(2026, 9, 30)
AUG_DAY = date(2026, 8, 15)
NO_LIMIT = 1e9
TEXT = "Review the model: new products are %s%% of the revenues since the last review"


@tagged("post_install", "-at_install")
class TestF5NewProductReview(E7Common):
    def setUp(self):
        super().setUp()
        self.company.sudo().cmc_model_review_date = REVIEW
        self._sale(self.p1, 100.0, day=AUG_DAY)

    # ---- helpers ---------------------------------------------------------------------------------------------------

    def _sale(self, product, amount, day=OCT_DAY, **vals):
        return self._invoice([(product, 1.0, amount, None, None)], day=day, **vals)

    def _threshold(self, value):
        self.assertIn("cmc_new_product_threshold", self.company._fields, "res.company.cmc_new_product_threshold is missing")
        self.company.sudo().cmc_new_product_threshold = value

    def _reviews(self):
        # why sudo: the to-dos are checked as stored, whoever they are for
        return self.env["mail.activity"].sudo().search([("summary", "=like", "Review the model: new products%")])

    def _close_october(self):
        period = self._close(OCT, threshold=NO_LIMIT)
        self.assertEqual(period.state, "closed", "the review never blocks the close")
        return period

    def _assertReview(self, percent):
        reviews = self._reviews()
        self.assertEqual(reviews.mapped("summary"), [TEXT % percent])
        self.assertEqual(reviews.user_id, self.controller, "the to-do is for who closes")

    # ---- the threshold ---------------------------------------------------------------------------------------------

    def test_above_the_threshold(self):
        """AC-12: 1,200 of 10,000 on a product born after the last review: 12 % > 10 %."""
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 1200.0)
        self._close_october()
        self._assertReview(12)

    def test_at_the_threshold_nothing(self):
        """Contract F5: «>»: exactly 10 % asks for nothing."""
        self._sale(self.p1, 9000.0)
        self._sale(self.p2, 1000.0)
        self._close_october()
        self.assertFalse(self._reviews())

    def test_below_the_threshold_nothing(self):
        self._sale(self.p1, 9500.0)
        self._sale(self.p2, 500.0)
        self._close_october()
        self.assertFalse(self._reviews())

    def test_threshold_is_a_setting_of_the_company(self):
        """FS-0104 §6: default 10 %; at 5 % the same 8 % asks for a review; it is on the settings page."""
        self._threshold(5.0)
        self.assertEqual(self.env["res.company"].create({"name": "F5 fresh"}).cmc_new_product_threshold, 10.0)
        settings = self.env["res.config.settings"]
        self.assertTrue(settings._fields["cmc_new_product_threshold"].related)
        arch = settings.sudo().get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="cmc_new_product_threshold"', arch)
        self._sale(self.p1, 9200.0)
        self._sale(self.p2, 800.0)
        self._close_october()
        self._assertReview(8)

    def test_no_review_date_nothing(self):
        """Contract F5: without a last review no product is new."""
        self.company.sudo().cmc_model_review_date = False
        self._sale(self.p2, 5000.0)
        self._close_october()
        self.assertFalse(self._reviews())

    # ---- what is new, what is revenue ------------------------------------------------------------------------------

    def test_new_is_after_the_review_not_of_the_month(self):
        """The review moved to July: a product first sold in August is new in October as well."""
        self.company.sudo().cmc_model_review_date = date(2026, 7, 31)
        self._sale(self.p1, 1000.0)
        self._close_october()
        self._assertReview(100)

    def test_sold_on_the_review_day_is_not_new(self):
        """«After the last review»: the first sale on 30/09 was there when the model was reviewed."""
        self._sale(self.p2, 10.0, day=REVIEW)
        self._sale(self.p2, 5000.0)
        self._close_october()
        self.assertFalse(self._reviews())

    def test_draft_invoice_is_not_a_first_sale(self):
        """An August invoice never posted is no revenue: P2 is still new in October."""
        self._sale(self.p2, 10.0, day=AUG_DAY, post=False)
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 1200.0)
        self._close_october()
        self._assertReview(12)

    def test_revenue_without_product_left_out(self):
        """Contract F5: the base is the revenue with a product: 90,000 of services typed by hand do not dilute the 12 %."""
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 1200.0)
        self._sale(None, 90000.0)
        self._close_october()
        self._assertReview(12)

    def test_credit_note_is_net(self):
        """AD-111: P2 2,000 less 800 credited = 1,200 of 10,000."""
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 2000.0)
        self._sale(self.p2, 800.0, move_type="out_refund")
        self._close_october()
        self._assertReview(12)

    def test_month_without_positive_revenue_closes(self):
        """No revenue left with a product (invoice fully credited): nothing to divide by, the month closes."""
        self._sale(self.p2, 800.0)
        self._sale(self.p2, 800.0, move_type="out_refund")
        self._close_october()
        self.assertFalse(self._reviews())

    def test_sales_of_another_company_do_not_count(self):
        """Company isolation: P2 sold in August by another company is new here, and its October sales are not in the base."""
        other = self.setup_other_company(name="F5 other")["company"]
        self.accountant.sudo().company_ids = [Command.link(other.id)]
        self._sale(self.p2, 700.0, day=AUG_DAY, company=other)
        self._sale(self.p1, 50000.0, company=other)
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 1200.0)
        self._close_october()
        self._assertReview(12)

    def test_closed_again_no_second_todo(self):
        """Reopened and closed again with the to-do still open: one to-do, as for the headcount."""
        self._sale(self.p1, 8800.0)
        self._sale(self.p2, 1200.0)
        period = self._close_october()
        period.with_user(self.controller).action_reopen("late invoice")
        period.with_user(self.controller).action_close()
        self._assertReview(12)

    # ---- cost of access --------------------------------------------------------------------------------------------

    def test_query_count_independent_of_products(self):
        """The invoices grow with the business: 40 new products cost the queries of 2."""
        products = self.env["product.product"].create([{"name": "F5 N%s" % i, "categ_id": self.valves.id} for i in range(42)])
        self._invoice([(product, 1.0, 100.0, None, None) for product in products[:2]], day=OCT_DAY)
        self._invoice([(product, 1.0, 100.0, None, None) for product in products[2:]], day=NOV_DAY)
        october, november = (self._period(month).with_user(self.controller) for month in (OCT, NOV))
        few = self._count_queries(october._cmc_review_model)
        self._assertReview(100)
        self._reviews().unlink()
        many = self._count_queries(november._cmc_review_model)
        self._assertReview(100)
        self.assertLessEqual(many, few + 2)
