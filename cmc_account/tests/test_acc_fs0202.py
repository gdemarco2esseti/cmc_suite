"""Acceptance FS-0202 / FS-0101 (E3, accounting side) - an income-account line never enters the cost base.

Fase 1 «Numeri giusti», lotto L1, error E3 (docs/plans/2026-12-17-fase1-numeri-giusti.md §2;
gap_02 RF-CDC-001; 21_audit_tecnico_trasversale.md R2).

CONTRACT
- ``account.analytic.line._cmc_cost_base_domain()`` (cmc_account): a line whose GL account is of a revenue type
  (``REVENUE_TYPES`` = income / income_other) is OUT of the cost base whatever its ``cmc_behavior``
  (given by a classification rule, by a bridge or by hand). Today the first OR branch
  (``cmc_behavior != False``) comes before the account-type check and brings it back.
- The responsibility centers read the same base: a customer credit note (income account, amount < 0) is
  a revenue reduction, not a cost; a vendor refund (expense account, amount > 0) reduces the cost.

Constructed oracle (no manual example, declared as such): Meccanica §A.5, primo totale of TAG 45.200,00
(FS-0202 AC-01) booked by a real vendor bill. Posting a customer invoice of 10.000,00 (and a credit note of
300,00) whose analytic distribution goes to TAG, classified on TAG, leaves the primo totale at 45.200,00.
"""

from datetime import date

from odoo import Command
from odoo.fields import Domain
from odoo.tests.common import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

DAY = date(2027, 1, 15)
SPAN = (date(2027, 1, 1), date(2027, 1, 31))
TAG_PRIMARY = 45200.0  # FS-0202 AC-01, primo totale TAG


@tagged("post_install", "-at_install")
class TestAccFs0202IncomeOutOfCostBase(AccountTestInvoicingCommon):
    """FS-0202 AC-01 (constructed): the primo totale of a center does not move when revenue is posted on it."""

    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; the responsibility report needs CMC access
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL = cls.env["account.analytic.line"]
        cls.company = cls.company_data["company"]
        # why: only the rule of the test may classify the fixture lines
        cls.env["cmc.classification.rule"].sudo().with_context(active_test=False).search([]).write({"active": False})
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.tag = cls.env["account.analytic.account"].create(
            {"name": "ACC0202 TAG", "plan_id": plan.id, "cmc_center_type": "intermediate", "company_id": cls.company.id}
        )
        cls.dist = {str(cls.tag.id): 100}
        cls.revenue = cls.company_data["default_account_revenue"]
        cls.expense = cls.company_data["default_account_expense"]
        cls.bill_line = cls._post("in_invoice", TAG_PRIMARY, cls.expense, cls.company_data["default_journal_purchase"])

    @classmethod
    def _post(cls, move_type, price, account, journal):
        move = cls.env["account.move"].with_company(cls.company).create({
            "move_type": move_type, "partner_id": cls.partner_a.id, "invoice_date": DAY, "date": DAY,
            "journal_id": journal.id,
            "invoice_line_ids": [Command.create({
                "name": "ACC0202 %s" % move_type, "quantity": 1.0, "price_unit": price, "account_id": account.id,
                "tax_ids": [Command.clear()], "analytic_distribution": cls.dist,
            })],
        })
        move.action_post()
        line = move.line_ids.analytic_line_ids
        assert len(line) == 1, "fixture: %s must produce one analytic line" % move_type
        return line

    def _sale(self, move_type, price):
        return self._post(move_type, price, self.revenue, self.company_data["default_journal_sale"])

    def _center_rule(self):
        # a rule that filters on the center only: it matches every line of TAG, revenue included
        return self.env["cmc.classification.rule"].create({
            "name": "ACC0202 TAG fixed", "center_id": self.tag.id, "cmc_behavior": "fixed", "company_id": self.company.id,
        })

    def _primary(self):
        return self.tag._cmc_cost_groups(*SPAN, company=self.company).get(self.tag.id, 0.0)

    def test_fixture_primary_total(self):
        """FS-0202 AC-01: guard - the vendor bill books the primo totale of TAG, 45.200,00."""
        self.assertEqual(self.bill_line.general_account_id.account_type, "expense")
        self.assertAlmostEqual(self._primary(), TAG_PRIMARY, places=2)

    def test_invoice_classified_by_rule_leaves_primary_unchanged(self):
        """FS-0202 AC-01 (constructed) + E3: a customer invoice of 10.000 on TAG, classified by a center rule,
        does not lower the primo totale (today 45.200 - 10.000 = 35.200)."""
        self._center_rule()
        self._sale("out_invoice", 10000.0)
        self.assertAlmostEqual(self._primary(), TAG_PRIMARY, places=2)

    def test_invoice_classified_by_hand_leaves_primary_unchanged(self):
        """FS-0202 AC-01 (constructed) + E3: same invoice, classified by hand as fixed: still 45.200,00."""
        line = self._sale("out_invoice", 10000.0)
        line.write({"cmc_behavior": "fixed"})
        self.assertEqual(line.cmc_behavior, "fixed")  # guard: the classification is really there
        self.assertEqual(line.general_account_id.account_type, "income")
        self.assertAlmostEqual(self._primary(), TAG_PRIMARY, places=2)

    def test_credit_note_classified_by_rule_is_not_a_cost(self):
        """FS-0202 AC-01 (constructed) + E3: a customer credit note of 300 on TAG, classified by the rule, is a
        revenue reduction: primo totale still 45.200,00 (today 45.500,00)."""
        self._center_rule()
        self._sale("out_refund", 300.0)
        self.assertAlmostEqual(self._primary(), TAG_PRIMARY, places=2)

    def test_cost_base_domain_excludes_classified_income_lines(self):
        """FS-0101 + E3: the one cost-base domain leaves out every income-account line, classified or not."""
        self._center_rule()
        inv = self._sale("out_invoice", 10000.0)
        refund = self._sale("out_refund", 300.0)
        found = self.AL.search(
            Domain(self.AL._cmc_cost_base_domain()) & Domain("id", "in", (inv | refund | self.bill_line).ids)
        )
        self.assertEqual(found, self.bill_line)

    def test_responsibility_reads_the_same_cost_base(self):
        """FS-0202 §8.3 + E3: the responsibility center of TAG shows cost 45.000 (bill 45.200 - vendor refund 200)
        and revenue 9.700 (invoice 10.000 - credit note 300). Today: cost 45.500, revenue 10.200."""
        self._sale("out_invoice", 10000.0)
        self._sale("out_refund", 300.0)
        self._post("in_refund", 200.0, self.expense, self.company_data["default_journal_purchase"])
        resp = self.env["cmc.responsibility.center"].create({
            "name": "ACC0202 resp TAG", "company_id": self.company.id, "responsibility_type": "profit",
            "owner_id": self.env.user.id, "center_ids": [Command.set(self.tag.ids)],
        })
        figures = resp._cmc_responsibility_summary(*SPAN)[resp.id]
        cost = figures["controllable_cost"] + figures["non_controllable_cost"]
        self.assertAlmostEqual(cost, self._primary(), places=2)
        self.assertAlmostEqual(cost, 45000.0, places=2)
        self.assertAlmostEqual(figures["revenue"], 9700.0, places=2)
