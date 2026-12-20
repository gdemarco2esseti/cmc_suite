"""FS-0105 RF-BAS-026 (DL-021, RN-001) - the CdG close does not block the general ledger.

CONTRACT (docs/decisioni.md DL-021, twin of DL-008)
- When accounting deletes or recreates the analytic lines of a closed month of the Actual (Reset to Draft, change of
  analytic distribution), the original line STAYS in the closed month, detached from its journal item
  (``move_line_id`` empty) and linked to its reversal through ``account.analytic.line.cmc_reversal_id``.
- The reversal is born in the first open month: opposite amount, same center / behavior / directness / element /
  general account, ``cmc_competence_date`` = the original date.
- The lines recreated by accounting land in the first open month (DL-008).
- Still refused: direct writes of cost fields on a closed month's line, unlink of a closed month's line without
  journal item (timesheets, hand costs).
- The accountant needs no CdG group: an ``account.group_account_manager`` user resets and reposts the bill.

Numbers: a maintenance bill of 1,200.00 dated 15/10/2026 on MON, October closed, November the first open month.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

OCT = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_END = date(2026, 10, 31)
NOV = date(2026, 11, 1)
NOV_END = date(2026, 11, 30)
AMOUNT = 1200.00
CLOSED_OCT = r"The period of October 2026 is closed for version Actual"


@tagged("post_install", "-at_install")
class TestF201GlCorrection(AccountTestInvoicingCommon):
    """DL-021: accounting corrects a bill of a closed month; October stays as it was, the correction shows in November."""

    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; he is also the Controller here (DL-002) and closes October
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        Center = cls.env["account.analytic.account"]
        cls.center = Center.create({"name": "F201 GL MON", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.center_other = Center.create(
            {"name": "F201 GL WELD", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        # a dedicated account and rule: the bill line is classified (behavior + element), so "same classification" of
        # the reversal is a real check, not False == False
        cls.cost_account = cls.env["account.account"].create({"name": "F201 GL maintenance", "code": "999211", "account_type": "expense"})
        cls.element = cls.env["cmc.cost.element"].create({"name": "F201 GL maintenance", "code": "F201GL"})
        cls.env["cmc.classification.rule"].create({
            "name": "F201 GL maintenance", "sequence": 1, "general_account_id": cls.cost_account.id, "company_id": cls.company.id,
            "cmc_behavior": "fixed", "cmc_directness": "indirect", "cmc_cost_element_id": cls.element.id,
        })
        # the accountant of RN-001: accounting rights only, no CdG group at all
        cls.accountant = new_test_user(
            cls.env, login="f201_gl_accountant", name="F201 GL Accountant",
            groups="base.group_user,account.group_account_manager",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    def setUp(self):
        super().setUp()
        self.bill = self._bill(OCT_DAY, AMOUNT)
        self.original = self._analytic_of(self.bill)
        self.assertEqual(len(self.original), 1, "precondition: one analytic line on MON")
        self.assertRecordValues(self.original, [{"date": OCT_DAY, "amount": -AMOUNT, "cmc_behavior": "fixed"}])
        self.company.sudo().cmc_unclassified_threshold = 10**9
        self.period = self.env["cmc.control.period"].create({"company_id": self.company.id, "date": OCT})
        self.period.action_close()
        self.assertEqual(self.period.state, "closed")
        self.oct_total = self._oct_cost()

    # ---- helpers -----------------------------------------------------------------------------

    def _bill(self, day, amount):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner_a.id,
            "invoice_date": day,
            "date": day,
            "invoice_line_ids": [Command.create({
                "name": "F201 GL maintenance", "quantity": 1.0, "price_unit": amount,
                "account_id": self.cost_account.id, "tax_ids": [Command.clear()],
                "analytic_distribution": {str(self.center.id): 100},
            })],
        })
        bill.action_post()
        return bill

    @staticmethod
    def _analytic_of(bill):
        return bill.sudo().line_ids.analytic_line_ids

    def _lines(self, date_from, date_to, centers=None):
        centers = centers or (self.center | self.center_other)
        return self.env["account.analytic.line"].sudo().search([
            ("account_id", "in", centers.ids), ("company_id", "=", self.company.id),
            ("date", ">=", date_from), ("date", "<=", date_to),
        ])

    def _cost(self, center, date_from, date_to):
        return center._cmc_cost_groups(date_from, date_to, company=self.company).get(center.id, 0.0)

    def _oct_cost(self):
        return self._cost(self.center, OCT, OCT_END)

    def _check_reversal(self, original, center):
        """The original stays in October, detached and linked to its November reversal (DL-021)."""
        self.assertTrue(original.exists(), "the original line of the closed month must survive the accounting change")
        self.assertRecordValues(original, [{
            "date": OCT_DAY, "amount": -AMOUNT, "move_line_id": False, "account_id": center.id,
            "cmc_behavior": "fixed", "cmc_cost_element_id": self.element.id,
        }])
        reversal = original.cmc_reversal_id
        self.assertEqual(len(reversal), 1, "the original points to its reversal")
        self.assertRecordValues(reversal, [{
            "date": NOV, "amount": AMOUNT, "cmc_competence_date": OCT_DAY, "account_id": center.id,
            "general_account_id": original.general_account_id.id, "cmc_behavior": original.cmc_behavior,
            "cmc_directness": original.cmc_directness, "cmc_cost_element_id": original.cmc_cost_element_id.id,
        }])
        return reversal

    # ---- 1) Reset to Draft -------------------------------------------------------------------

    def test_dl021_accountant_resets_bill_of_closed_month(self):
        # DL-021 / RN-001: an accountant without CdG groups resets the bill; October keeps its line, November reverses it
        self.bill.with_user(self.accountant).button_draft()
        self.assertEqual(self.bill.state, "draft")
        self.env.flush_all()
        self._check_reversal(self.original, self.center)
        self.assertFalse(self._analytic_of(self.bill), "a draft bill has no analytic line of its own")

    def test_dl021_reset_leaves_october_total_unchanged(self):
        # DL-021: «ottobre resta com'era» - the closed month's cost on MON is the same before and after the reset
        self.assertAlmostEqual(self.oct_total, AMOUNT, places=2)
        self.bill.with_user(self.accountant).button_draft()
        self.env.flush_all()
        self.assertAlmostEqual(self._oct_cost(), self.oct_total, places=2)
        self.assertAlmostEqual(sum(self._lines(OCT, OCT_END).mapped("amount")), -AMOUNT, places=2)

    # ---- 2) Repost ----------------------------------------------------------------------------

    def test_dl021_repost_lands_in_first_open_month_with_competence(self):
        # DL-021 + DL-008: the reposted bill recreates its lines in November with competence 15/10
        self.bill.with_user(self.accountant).button_draft()
        self.bill.with_user(self.accountant).action_post()
        self.env.flush_all()
        self.assertEqual(self.bill.date, OCT_DAY, "the accounting date is not ours to move")
        self.assertRecordValues(self._analytic_of(self.bill), [{
            "date": NOV, "cmc_competence_date": OCT_DAY, "amount": -AMOUNT, "account_id": self.center.id,
        }])
        self._check_reversal(self.original, self.center)

    def test_dl021_repost_nets_to_zero_in_november(self):
        # DL-021: reversal (+1,200.00) and recreated line (-1,200.00) cancel out in November; October unchanged
        self.bill.with_user(self.accountant).button_draft()
        self.bill.with_user(self.accountant).action_post()
        self.env.flush_all()
        november = self._lines(NOV, NOV_END)
        self.assertEqual(len(november), 2, "November holds the reversal and the recreated line")
        self.assertAlmostEqual(sum(november.mapped("amount")), 0.0, places=2)
        self.assertAlmostEqual(self._cost(self.center, NOV, NOV_END), 0.0, places=2)
        self.assertAlmostEqual(self._oct_cost(), self.oct_total, places=2)

    # ---- 3) Change of analytic distribution ---------------------------------------------------

    def test_dl021_distribution_change_reverses_old_center_and_books_new(self):
        # DL-021: moving the posted line to WELD leaves October on MON; November: reversal on MON, new line on WELD
        line = self.bill.invoice_line_ids.with_user(self.accountant)
        line.write({"analytic_distribution": {str(self.center_other.id): 100}})
        self.env.flush_all()
        self._check_reversal(self.original, self.center)
        self.assertAlmostEqual(self._oct_cost(), self.oct_total, places=2)
        self.assertAlmostEqual(self._cost(self.center_other, OCT, OCT_END), 0.0, places=2)
        self.assertRecordValues(self._analytic_of(self.bill), [{
            "date": NOV, "cmc_competence_date": OCT_DAY, "amount": -AMOUNT, "account_id": self.center_other.id,
        }])
        self.assertAlmostEqual(self._cost(self.center, NOV, NOV_END), -AMOUNT, places=2)
        self.assertAlmostEqual(self._cost(self.center_other, NOV, NOV_END), AMOUNT, places=2)

    # ---- 4) What stays refused -----------------------------------------------------------------

    def test_dl021_direct_cost_write_still_refused(self):
        # DL-021 / DL-007 (a) / DL-016: a direct change of the amount of a closed month's line stays refused, even in sudo
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            self.original.sudo().write({"amount": -1500.0})
        self.assertEqual(self.original.amount, -AMOUNT)

    def test_dl021_unlink_of_line_without_journal_item_still_refused(self):
        # DL-021: only accounting's own lines are reversed; a hand cost of a closed month cannot vanish
        self.period.action_reopen("F201 hand cost")
        hand = self.env["account.analytic.line"].sudo().create({
            "name": "F201 GL hand cost", "account_id": self.center.id, "amount": -300.0, "date": OCT_DAY,
            "company_id": self.company.id, "cmc_behavior": "fixed",
        })
        self.period.action_close()
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            hand.sudo().unlink()
        self.assertTrue(hand.exists())
        self.assertFalse(hand.cmc_reversal_id)

    # ---- RN-005 / RN-004 (ronin, second round) -----------------------------------------------

    def test_rn005_reversal_of_a_moved_line_keeps_the_original_competence(self):
        # RN-005: October closed -> the reposted line lands on 01/11 with competence 15/10; November closed too ->
        # a second reset reverses it in December, and the reversal still says 15/10 (not 01/11)
        bill = self.bill.with_user(self.accountant)
        bill.button_draft()
        bill.action_post()
        moved = self._analytic_of(self.bill)
        self.assertRecordValues(moved, [{"date": NOV, "cmc_competence_date": OCT_DAY}])
        november = self.env["cmc.control.period"].create({"company_id": self.company.id, "date": NOV})
        november.action_close()
        bill.button_draft()
        self.env.flush_all()
        self.assertRecordValues(moved, [{"date": NOV, "move_line_id": False}])
        self.assertRecordValues(moved.cmc_reversal_id, [{"date": date(2026, 12, 1), "cmc_competence_date": OCT_DAY}])

    def test_rn004_blocked_user_without_reopen_right_is_sent_to_the_controller(self):
        # RN-004: who cannot reopen is told who can ("ask a Controlling Manager"), the Controller still reads "reopen it"
        keys = self.original._cmc_period_keys()
        with self.assertRaisesRegex(UserError, "ask a Controlling Manager to reopen it"):
            self.env["cmc.control.period"].with_user(self.accountant)._cmc_check_open_many(keys)
        with self.assertRaisesRegex(UserError, "reopen it to change its data"):
            self.env["cmc.control.period"]._cmc_check_open_many(keys)
