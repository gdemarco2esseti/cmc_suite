"""Lot E2 - FS-0104 AC-12 (US-06, RF-BAS-030): reminder to review the model when the headcount of a centre moved beyond
the threshold since the last review, at the close of the period.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §9. Headcount = measures of ``cmc_base.cmc_driver_headcount``
(stock); baseline = its month of ``res.company.cmc_model_review_date``; threshold ``cmc_model_review_threshold``
(default 10%). The «new products above 10% of revenue» trigger is out of E2 (revenue routing, E7).
"""

from odoo.tests.common import TransactionCase, tagged

from .e2_common import SEP, E2Mixin
from .f2_01_common import OCT


@tagged("post_install", "-at_install")
class TestE2ModelReview(E2Mixin, TransactionCase):
    """FS-0104 US-06: the Controller is told when the model needs a review."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Rev")
        cls.headcount = cls.env.ref("cmc_base.cmc_driver_headcount")
        cls.company.cmc_model_review_date = SEP
        cls.env["cmc.measure.quantity"].create([
            {"driver_id": cls.headcount.id, "center_id": center.id, "company_id": cls.company.id, "date": month, "quantity": qty,
             "origin": "manual", "note": "Libro unico"}
            for center, month, qty in (
                (cls.mon, SEP, 9.0), (cls.mon, OCT, 11.0),  # +22%
                (cls.ver, SEP, 10.0), (cls.ver, OCT, 10.5),  # +5%, under the threshold
            )
        ])

    def _review_activities(self):
        return self.env["mail.activity"].search([
            ("res_model", "=", "cmc.cost.driver"), ("res_id", "=", self.headcount.id), ("user_id", "=", self.manager.id),
            ("summary", "=like", "Review the model:%"),
        ])

    def test_ac12_headcount_change_beyond_threshold(self):
        """AC-12: MON had 9 people at the last review and 11 in October (+22%) -> the Controller who closes October gets
        «Review the model: the headcount of MON changed by 22% since the last review»; VER (+5%) gets none."""
        self._f201_close(OCT)
        activities = self._review_activities()
        self.assertEqual(activities.mapped("summary"), ["Review the model: the headcount of MON changed by 22% since the last review"])

    def test_ac12_threshold_is_a_parameter(self):
        """FS-0104 §6: the threshold (default 10%) is configurable: at 4% VER asks for a review too."""
        self.assertEqual(self.company.cmc_model_review_threshold, 10.0)
        self.company.cmc_model_review_threshold = 4.0
        self._f201_close(OCT)
        self.assertEqual(len(self._review_activities()), 2)

    def test_ac12_no_review_date_no_reminder(self):
        """Contract §9: without a last review there is nothing to compare."""
        self.company.cmc_model_review_date = False
        self._f201_close(OCT)
        self.assertFalse(self._review_activities())
