"""FS-0112: one rule for the system lines of closed months, the common part (AC-12, AC-13; DL-227).

cmc_base has no operational source of its own: where a system line is needed, the hook that a bridge extends
(``_cmc_operational_link_fields``) names ``product_id`` as the link, and the real creation moves the line.
"""

from ast import literal_eval
from datetime import date
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tests.common import TransactionCase, tagged

from .f2_01_common import NOV, NOV_DAY, OCT, OCT_DAY, F201Mixin

CLOSED_OCT = r"The period of October 2026 is closed for version Actual"


@tagged("post_install", "-at_install")
class TestFs0112ClosedMonth(F201Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("Fs0112")
        cls.product = cls.env["product.product"].create({"name": "FS0112 product"})

    def _system_costs(self, days, amount=270.00):
        """Costs of an operational source, one per day of `days`."""
        AL = self.env["account.analytic.line"]
        # why: hr_timesheet, when installed, looks the employee up once per day for a line that does not say it has none
        no_employee = {"employee_id": False} if "employee_id" in AL._fields else {}
        with patch.object(type(AL), "_cmc_operational_link_fields", lambda self: ("product_id",)):
            lines = AL.create([{
                "name": "FS0112 system cost", "account_id": self.center.id, "amount": -amount, "date": day,
                "company_id": self.company.id, "cmc_behavior": "variable", "product_id": self.product.id, **no_employee,
            } for day in days])
            self.env.flush_all()
        return lines

    # ---- acceptance criteria ------------------------------------------------------------------------------------------

    def test_ac12_manual_entries_of_a_closed_month_are_refused(self):
        # FS-0112 AC-12 / DL-007: what a person types in a closed month is refused, whatever the rule of the system lines
        action = self.env["ir.actions.actions"]._for_xml_id("cmc_base.action_cmc_analytic_lines")
        AL = self.env["account.analytic.line"].with_user(self.analyst).with_context(**literal_eval(action["context"]))
        vals = {
            "name": "FS0112 typed", "account_id": self.center.id, "amount": -300.00, "date": OCT_DAY,
            "company_id": self.company.id, "cmc_behavior": "fixed",
        }
        # why his own entry: hr_timesheet, when installed, refuses to edit the lines of another user before any period check
        cost = AL.create(vals)
        self._f201_close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            AL.create(vals)
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            cost.write({"amount": -310.00})
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            cost.unlink()
        lines = self.env["account.analytic.line"].search([("account_id", "=", self.center.id)])
        self.assertRecordValues(lines, [{"amount": -300.00, "date": OCT_DAY, "cmc_competence_date": False}])

    def test_ac13_filter_shows_only_the_costs_of_another_month(self):
        # FS-0112 AC-13 / US-04: the filter of the Cost Entries screen, read from the view the action opens
        own = self._f201_cost(500.00, NOV_DAY)
        self._f201_close(OCT)
        late = self._system_costs([OCT_DAY])
        self.assertRecordValues(late, [{"date": NOV, "cmc_competence_date": OCT_DAY}])
        action = self.env["ir.actions.actions"]._for_xml_id("cmc_base.action_cmc_analytic_lines")
        AL = self.env["account.analytic.line"].with_user(self.analyst)
        arch = etree.fromstring(AL.get_view(action["search_view_id"][0], "search")["arch"])
        filters = arch.xpath("//filter[@name='other_month_competence']")
        self.assertEqual(len(filters), 1, "the Cost Entries search view offers the filter 'other_month_competence'")
        november = (
            Domain(literal_eval(action["domain"])) & Domain("company_id", "=", self.company.id)
            & Domain("date", ">=", NOV) & Domain("date", "<=", date(2026, 11, 30))
        )
        self.assertEqual(AL.search(november), AL.browse((own | late).ids), "precondition: both costs are listed")
        self.assertEqual(AL.search(november & Domain(literal_eval(filters[0].get("domain")))).ids, late.ids)

    # ---- cost of access -----------------------------------------------------------------------------------------------

    def test_query_count_independent_of_the_documents(self):
        # FS-0112 section 11: ten late costs of ten different days cost the queries of one
        self._f201_close(OCT)
        self._system_costs([OCT_DAY])  # warm-up
        counts = {}
        for count in (1, 10):
            self.env.invalidate_all()
            with self._f201_capture_queries() as queries:
                lines = self._system_costs([date(2026, 10, day + 1) for day in range(count)])
            counts[count] = len(queries)
            self.assertEqual(set(lines.mapped("date")), {NOV})
        self.assertLessEqual(counts[10], counts[1] + 2, "the queries grow with the lines: %s" % counts)
