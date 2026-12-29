"""DL-057 W6 - the «by employee» rule puts in the queue ONE aggregated item «employees without center (N)».

CONTRACT (docs/decisioni.md DL-057 W6): no names and no share per person in the queue: an Analyst who reads the item
cannot deduce the wage of a colleague. One item for all the employees without center of the journal item, with the
total amount and their count.

Numbers: Mario 3,000 on MON, Luigi 1,000 and Paolo 500 without center; payroll of 4,500.00 on 64.01 -> DL-064: no split,
one item of 4,500.00 «employees without center (2)».
"""

from datetime import date

from odoo.tests.common import tagged

from odoo.addons.cmc_account.tests.f2_01b_common import OCT_DAY, F201bCommon


@tagged("post_install", "-at_install")
class TestF201bEmployeeRulePrivacy(F201bCommon):
    def setUp(self):
        super().setUp()
        self._map(self.acc_salaries, self.n_per)

    def _employee(self, name, wage, center=None):
        # why sudo: employees and wages are HR data set up by HR; the actor of the test is the accountant
        return self.env["hr.employee"].sudo().create({
            "name": name, "company_id": self.company.id, "wage": wage, "date_version": date(2026, 1, 1),
            "cmc_center_id": center.id if center else False,
        })

    def _payroll(self):
        self._employee("F2B Mario", 3000.0, self.mon)
        self._employee("F2B Luigi", 1000.0)
        self._employee("F2B Paolo", 500.0)
        self._rule("R-010", sequence=10, rule_type="employee", account_code_prefix="64.01")
        return self._entry([(self.acc_salaries, 4500.00, None)], day=OCT_DAY, user=self.accountant)

    def test_w6_one_aggregated_item(self):
        # DL-057 W6, updated to DL-064: one item for the two employees without center, with the amount of the rule
        move = self._payroll()
        self.assertFalse(self._suite(move))
        self.assertRecordValues(self._queue(move), [{"reason": "employee_without_center", "amount": 4500.00}])

    def test_w6_item_names_nobody(self):
        # DL-057 W6: the detail gives the count, never a name
        move = self._payroll()
        item = self._queue(move)
        self.assertEqual(len(item), 1)
        detail = item.reason_detail or ""
        self.assertNotIn("Luigi", detail)
        self.assertNotIn("Paolo", detail)
        self.assertIn("(2)", detail)

    def test_w6_analyst_reads_the_item_without_names(self):
        # DL-057 W6: what the Analyst of the queue reads (as himself) names nobody
        move = self._payroll()
        rows = self._queue(move).with_user(self.analyst).read(["reason_detail", "amount"])
        self.assertEqual(len(rows), 1)
        self.assertNotIn("Luigi", rows[0]["reason_detail"] or "")
        self.assertAlmostEqual(rows[0]["amount"], 4500.00, places=2)  # DL-064: the whole share of the rule

    # ---- DL-064: all the weighted employees have a center, or the whole share of the rule waits ----------

    def test_dl064_one_without_center_queues_the_whole_line(self):
        # DL-064 / RN-013: Mario on MON, Luigi without center: the line is not split at all; the whole 4,000.00 of the
        # rule waits as ONE item «employees without center (1)» with the amount of the line, not Luigi's 1,000.00
        self._employee("F2B Mario", 3000.0, self.mon)
        self._employee("F2B Luigi", 1000.0)
        self._rule("R-010", sequence=10, rule_type="employee", account_code_prefix="64.01")
        move = self._entry([(self.acc_salaries, 4000.00, None)], day=OCT_DAY, user=self.accountant)
        self.assertFalse(self._suite(move), "no partial split: the configuration is incomplete")
        item = self._queue(move)
        self.assertRecordValues(item, [{"reason": "employee_without_center", "amount": 4000.00}])
        self.assertIn("(1)", item.reason_detail or "")
        self.assertNotIn("Luigi", item.reason_detail or "")

    def test_dl064_whole_share_of_the_rule_when_core_distributes_part(self):
        # DL-064: the accountant distributed 60% on C-101; the rule governs the other 40%: that whole 400.00 waits
        self._employee("F2B Mario", 3000.0, self.mon)
        self._employee("F2B Luigi", 1000.0)
        self._rule("R-010", sequence=10, rule_type="employee", account_code_prefix="64.01")
        move = self._entry([(self.acc_salaries, 1000.00, [(self.c101, 60)])], day=OCT_DAY, user=self.accountant)
        self.assertFalse(self._suite(move))
        self.assertRecordValues(self._queue(move), [{"reason": "employee_without_center", "amount": 400.00}])

    def test_dl064_all_with_center_split_normally(self):
        # DL-064: when every weighted employee has a center the rule splits as before, nothing waits
        self._employee("F2B Mario", 3000.0, self.mon)
        self._employee("F2B Luigi", 1000.0, self.ver)
        self._rule("R-010", sequence=10, rule_type="employee", account_code_prefix="64.01")
        move = self._entry([(self.acc_salaries, 4000.00, None)], day=OCT_DAY, user=self.accountant)
        lines = self._suite(move)
        self.assertAlmostEqual(-sum(lines.filtered(lambda line: line.account_id == self.mon).mapped("amount")), 3000.00, places=2)
        self.assertAlmostEqual(-sum(lines.filtered(lambda line: line.account_id == self.ver).mapped("amount")), 1000.00, places=2)
        self.assertFalse(self._queue(move))
