"""FS-0105 RF-BAS-026 in cmc_account (DL-007/008/013) - the period close meets accounting.

CONTRACT (docs/plans/2026-12-20-fase2-01-lotto-A.md §2.3, §2.5)
- ``res.company.cmc_unclassified_threshold`` (Monetary, default 0).
- ``cmc.control.period._cmc_period_blocking_checks()``: «Unclassified» = |sum amount| of the items of the queue of
  unclassified journal items (``cmc.unclassified.item``) of the month (Actual only); above the threshold the close is
  refused with "The period cannot be closed: %(count)s blocking check(s) not passed (%(checks)s)".
  Lot B1 (DL-034, docs/plans/2026-12-21-fase2-01-lotto-B.md §4.3, §6) rewrote the fixtures of AC-04: before, the queue
  was «cost-base analytic lines without behavior» and the tests fed it with hand analytic lines; now the queue is made
  of journal items without destination or without mapping, so the tests feed it the way production does - a bill
  posted on an unmapped account without distribution, in a company that has at least one mapping (DL-035: without
  mappings the engine is off). A hand analytic line without behavior no longer blocks the close (it stays in the
  non-blocking list «Cost lines without behavior»).
- The classification engine silently skips lines of closed months; ``cmc.manual.classification`` on a line of a
  closed month is refused.
- An analytic line WITH a journal item dated in a closed month of the Actual moves to the first open month, with
  ``cmc_competence_date`` = its original date (AC-12).
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

OCT = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_28 = date(2026, 10, 28)
NOV = date(2026, 11, 1)
NOV_DAY = date(2026, 11, 15)
DEC = date(2026, 12, 1)
CLOSED_OCT = r"The period of October 2026 is closed for version Actual"


@tagged("post_install", "-at_install")
class TestF201PeriodClose(AccountTestInvoicingCommon):
    """AC-04 / AC-12: unclassified costs block the close; a late invoice lands in the first open month."""

    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; he is also the Controller here (DL-002)
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @property
    def Period(self):
        # a property, not a class attribute: setUpClass must not need the model (red per test, not per class)
        return self.env["cmc.control.period"]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "F201 MON", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        # an account no demo rule can match (codes start with a digit class of the chart)
        cls.odd_account = cls.env["account.account"].create(
            {"name": "F201 odd cost", "code": "999201", "account_type": "expense"}
        )

    def _cost(self, amount, day, **vals):
        # why sudo: a hand analytic line of another user trips the timesheet write checks, not the subject here
        return self.env["account.analytic.line"].sudo().create({
            "name": "F201 cost", "account_id": self.center.id, "amount": -amount, "date": day,
            "company_id": self.company.id, **vals,
        })

    def _period(self, month=OCT):
        return self.Period.create({"company_id": self.company.id, "date": month})

    def _threshold(self, amount):
        self.company.sudo().cmc_unclassified_threshold = amount

    def _bill(self, day, amount, post=True):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner_a.id,
            "invoice_date": day,
            "date": day,
            "invoice_line_ids": [Command.create({
                "name": "F201 maintenance", "quantity": 1.0, "price_unit": amount,
                "account_id": self.company_data["default_account_expense"].id, "tax_ids": [Command.clear()],
                "analytic_distribution": {str(self.center.id): 100},
            })],
        })
        if post:
            bill.action_post()
        return bill

    def _engine_on(self, data=None):
        """DL-035: the engine classifies the GL only in a company with a mapping; the mapped account is not the
        one the queue tests post on."""
        data = data or self.company_data
        company = data["company"]
        element = self.env["cmc.cost.element"].create({"name": "F201 mapped", "code": "F201MAP", "company_id": company.id})
        mapped = self.env["account.account"].with_company(company).create(
            {"name": "F201 mapped cost", "code": "999202", "account_type": "expense"}
        )
        self.env["cmc.account.mapping"].create({
            "company_id": company.id, "account_id": mapped.id, "outcome": "mapped", "element_id": element.id,
            "date_from": date(2026, 1, 1),
        })

    def _queue_bill(self, amount, day, data=None):
        """DL-034: a cost in the queue = a bill posted on an unmapped account without distribution."""
        data = data or self.company_data
        account = self.env["account.account"].with_company(data["company"]).search(
            [("code", "=", "999203"), ("company_ids", "in", data["company"].id)], limit=1
        ) or self.env["account.account"].with_company(data["company"]).create(
            {"name": "F201 unmapped cost", "code": "999203", "account_type": "expense"}
        )
        bill = self.env["account.move"].with_company(data["company"]).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": data["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create({
                "name": "F201 unclassified", "quantity": 1.0, "price_unit": amount, "account_id": account.id,
                "tax_ids": [Command.clear()],
            })],
        })
        bill.action_post()
        items = self.env["cmc.unclassified.item"].sudo().search([("move_id", "=", bill.id)])
        self.assertAlmostEqual(sum(items.mapped("amount")), amount, places=2, msg="precondition: the bill is in the queue")
        return bill

    @staticmethod
    def _analytic_of(bill):
        return bill.sudo().line_ids.analytic_line_ids

    # ---- AC-04 blocking check --------------------------------------------------------------

    def test_close_blocked_by_unclassified_costs(self):
        # AC-04: unclassified queue 1,500.00 with threshold 0 -> «1 blocking check not passed (Unclassified: 1,500.00)»
        # (DL-034: the queue is now the journal items without destination or mapping, fed by a posted bill)
        self._engine_on()
        self._queue_bill(1500.00, OCT_DAY)
        period = self._period()
        with self.assertRaises(UserError) as caught:
            period.action_close()
        message = str(caught.exception)
        self.assertIn("The period cannot be closed: 1 blocking check(s) not passed", message)
        self.assertIn("Unclassified", message)
        self.assertIn("1,500.00", message)
        self.assertEqual(period.state, "open")

    def test_close_passes_under_threshold(self):
        # DL-013: below the company threshold the unclassified queue does not block
        self._engine_on()
        self._queue_bill(1500.00, OCT_DAY)
        self._threshold(2000.00)
        period = self._period()
        period.action_close()
        self.assertEqual(period.state, "closed")

    def test_threshold_defaults_to_zero(self):
        # DL-013: no tolerance unless the company sets one
        self.assertEqual(self.company.cmc_unclassified_threshold, 0.0)

    def test_classified_costs_do_not_block(self):
        # AC-05 precondition: a month without open blocking checks closes
        self._cost(1500.00, OCT_DAY, cmc_behavior="fixed")
        period = self._period()
        period.action_close()
        self.assertEqual(period.state, "closed")

    def test_cost_without_behavior_no_longer_blocks(self):
        # DL-034: «senza comportamento» is not «non classificato» any more; it stays a non-blocking list until FS-0102
        self._engine_on()
        line = self._cost(1500.00, OCT_DAY)
        self.assertFalse(line.cmc_behavior)
        period = self._period()
        period.action_close()
        self.assertEqual(period.state, "closed")

    def test_unclassified_of_other_month_does_not_block(self):
        # DL-013: only the items of the month count
        self._engine_on()
        self._queue_bill(1500.00, NOV_DAY)
        period = self._period()
        period.action_close()
        self.assertEqual(period.state, "closed")

    def test_unclassified_of_other_company_does_not_block(self):
        # RF-BAS-031: the queue of another company is not this company's check
        other = self.setup_other_company(name="F201 other")
        self._engine_on(other)
        self._queue_bill(1500.00, OCT_DAY, data=other)
        period = self._period()
        period.action_close()
        self.assertEqual(period.state, "closed")

    # ---- classification on a closed month ------------------------------------------------------------

    def test_auto_classification_skips_closed_month(self):
        # DL-007: the engine leaves the lines of a closed month alone, without error
        oct_line = self._cost(500.00, OCT_DAY, general_account_id=self.odd_account.id)
        nov_line = self._cost(500.00, NOV_DAY, general_account_id=self.odd_account.id)
        self.assertFalse(any((oct_line | nov_line).mapped("cmc_behavior")), "precondition: no rule matches yet")
        self._threshold(10000.00)
        self._period().action_close()
        self.env["cmc.classification.rule"].create({
            "name": "F201 odd cost", "general_account_id": self.odd_account.id, "company_id": self.company.id,
            "cmc_behavior": "variable", "cmc_directness": "indirect",
        })
        (oct_line | nov_line)._cmc_auto_classify()
        self.assertFalse(oct_line.cmc_behavior)
        self.assertEqual(nov_line.cmc_behavior, "variable")

    def test_manual_classification_refused_in_closed_month(self):
        # DL-007 (c): a forced classification of a closed month's line is refused
        bill = self._bill(OCT_DAY, 1500.00)
        line = self._analytic_of(bill)
        self.assertEqual(len(line), 1)
        self._threshold(10000.00)
        self._period().action_close()
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            # why sudo: the override is stored by the engine in sudo (_cmc_store_manual_classification)
            self.env["cmc.manual.classification"].sudo().create({
                "move_line_id": line.move_line_id.id, "center_id": self.center.id, "cmc_behavior": "fixed",
            })
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            line.write({"cmc_behavior": "semi_variable"})

    def test_existing_manual_classification_frozen_in_closed_month(self):
        # DL-007 (c): an override recorded before the close cannot change or vanish after it
        bill = self._bill(OCT_DAY, 1500.00)
        line = self._analytic_of(bill)
        manual = self.env["cmc.manual.classification"].sudo().create({
            "move_line_id": line.move_line_id.id, "center_id": self.center.id, "cmc_behavior": "fixed",
        })
        self._threshold(10000.00)
        self._period().action_close()
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            manual.cmc_behavior = "variable"
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            manual.unlink()

    # ---- AC-12 late invoice --------------------------------------------------------------------

    def test_late_bill_lands_in_first_open_month(self):
        # AC-12: a bill dated 28/10/2026 posted with October closed: the analytic line is in November,
        # competence October
        self._period().action_close()
        bill = self._bill(OCT_28, 1200.00)
        self.assertEqual(bill.date, OCT_28, "the accounting date is not ours to move")
        self.assertRecordValues(
            self._analytic_of(bill), [{"date": NOV, "cmc_competence_date": OCT_28, "amount": -1200.00}]
        )

    def test_late_bill_skips_every_closed_month(self):
        # DL-008: October and November closed -> December
        self._period(OCT).action_close()
        self._period(NOV).action_close()
        bill = self._bill(OCT_28, 1200.00)
        self.assertRecordValues(self._analytic_of(bill), [{"date": DEC, "cmc_competence_date": OCT_28}])

    def test_bill_in_open_month_keeps_its_date(self):
        # DL-008: nothing moves while the month is open
        bill = self._bill(OCT_28, 1200.00)
        self.assertRecordValues(self._analytic_of(bill), [{"date": OCT_28, "cmc_competence_date": False}])
