"""Lot F, piece F5 - FS-0103 §7.2: a center closed while classification rules still send costs to it.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5. ``account.analytic.account.cmc_rule_warning``: computed Text, not stored,
on the form of the center: «2 classification rule(s) point to center MAG after 10/31/2026: update them» and the names of the
rules. It counts the active rules with the center as destination or in the split, still valid after ``cmc_date_to``; it is a
warning: the center is saved.
"""

from odoo import Command
from odoo.tests import Form
from odoo.tests.common import tagged

from .f2_01b_common import NOV, NOV_END, OCT, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestF5CenterRulesWarning(F201bCommon):
    def _split(self, code, shares, **vals):
        return self._rule(
            code, rule_type="split", split_line_ids=[Command.create({"destination_id": c.id, "percentage": p}) for c, p in shares], **vals,
        )

    def _warning(self, center, date_to=OCT_END):
        """The warning after the Controller ends the center at `date_to`."""
        self.assertIn("cmc_rule_warning", center._fields, "account.analytic.account.cmc_rule_warning is missing")
        center = center.with_user(self.controller)
        center.cmc_date_to = date_to
        return center.cmc_rule_warning or ""

    def _message(self, count, code="MAG", day="10/31/2026"):
        return "%s classification rule(s) point to center %s after %s: update them" % (count, code, day)

    def test_destination_and_split_counted_with_names(self):
        """FS-0103 §7.2: a rule on MAG and a split with MAG in it: two rules, by name; the rule on MON is not listed."""
        one = self._rule("R-ENE", self.mag, sequence=10, account=self.acc_energy)
        two = self._split("R-RENT", [(self.mag, 40.0), (self.mon, 60.0)], sequence=20, account=self.acc_rent)
        other = self._rule("R-CON", self.mon, sequence=30, account=self.acc_consulting)
        warning = self._warning(self.mag)
        self.assertIn(self._message(2), warning)
        self.assertIn(one.name, warning)
        self.assertIn(two.name, warning)
        self.assertNotIn(other.name, warning)

    def test_center_twice_in_a_split_is_one_rule(self):
        self._split("R-RENT", [(self.mag, 40.0), (self.mag, 30.0), (self.mon, 30.0)], account=self.acc_rent)
        self.assertIn(self._message(1), self._warning(self.mag))

    def test_archived_and_ended_rules_not_counted(self):
        """Contract F5: an archived rule and the rules that end by the last day of the center are fine; one day more is not."""
        self._rule("R-OLD", self.mag, sequence=10, account=self.acc_energy, active=False)
        self._rule("R-END", self.mag, sequence=20, account=self.acc_rent, date_to=OCT_END)
        self._split("R-SPL", [(self.mag, 100.0)], sequence=25, account=self.acc_other, date_to=OCT)
        self.assertFalse(self._warning(self.mag))
        late = self._rule("R-NOV", self.mag, sequence=30, account=self.acc_consulting, date_to=NOV)
        self.env.invalidate_all()
        warning = self._warning(self.mag)
        self.assertIn(self._message(1), warning)
        self.assertIn(late.name, warning)

    def test_rule_starting_after_the_end_counts(self):
        """A rule that only starts in December sends costs to a center that no longer exists."""
        self._rule("R-DEC", self.mag, account=self.acc_energy, date_from=NOV_END)
        self.assertIn(self._message(1), self._warning(self.mag))

    def test_center_without_end_date_no_warning(self):
        self._rule("R-ENE", self.mag, account=self.acc_energy)
        self.assertFalse(self._warning(self.mag, date_to=False))

    def test_on_the_form_and_saved_anyway(self):
        """Contract F5: the Controller types the end date, reads the warning before saving, and saves."""
        rule = self._rule("R-ENE", self.mag, account=self.acc_energy)
        with Form(self.mag.with_user(self.controller)) as form:
            self.assertFalse(form.cmc_rule_warning)
            form.cmc_date_to = OCT_END
            self.assertIn(self._message(1), form.cmc_rule_warning)
            self.assertIn(rule.name, form.cmc_rule_warning)
        self.assertEqual(self.mag.cmc_date_to, OCT_END)

    def test_query_count_independent_of_centers(self):
        """Cost of access: a computed field ends up in lists: 12 centers and their rules cost the queries of 2."""
        self.assertIn("cmc_rule_warning", self.mag._fields, "account.analytic.account.cmc_rule_warning is missing")
        centers = self.env["account.analytic.account"].create([
            {"name": "F5 C%s" % i, "code": "F5C%s" % i, "plan_id": self.plan.id, "cmc_center_type": "final",
             "company_id": self.company.id, "cmc_date_to": OCT_END} for i in range(14)
        ])
        for index, center in enumerate(centers):
            self._rule("R-Q%s" % index, center, sequence=100 + index, account=self.acc_energy)
        counts = []
        for batch in (centers[:2], centers[2:]):
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            warnings = batch.with_user(self.controller).mapped("cmc_rule_warning")
            counts.append(self.env.cr.sql_log_count - before)
            self.assertTrue(all(warnings))
        self.assertLessEqual(counts[1], counts[0] + 1, counts)
