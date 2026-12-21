"""FS-0106 AC-04 (DL-039) - personnel split on the centers of the employees.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.6)
- ``cmc.classification.rule.rule_type`` gains ``("employee", "By employee center")`` here.
- ``account.move.line._cmc_rule_shares(rule)`` override: active employees of the company at the date of the journal
  item, weight = ``employee._get_version(date).wage`` (read in sudo, never shown), center = ``hr.employee.cmc_center_id``.
- DL-064: one weighted employee without center -> no split, the whole share of the rule in the queue
  «employee_without_center» (detail = the count, no name); no wage at all -> the whole residue in the queue
  «no_employee_cost».

Numbers: FS-0106 AC-04 - payroll summary of October 2026, 90,000 + 27,000 + 6,000 = 123,000.00 on 64.01-64.03, without
distribution, posted by the accountant without CdG rights; employees' monthly wages proportional to the cost of the
centers (MON 4,500, VER 2,500, MAN 1,200, MAG 900, COM 1,400, AMM 1,800 = 12,300) -> MON 45,000.00, VER 25,000.00,
MAN 12,000.00, MAG 9,000.00, COM 14,000.00, AMM 18,000.00.
"""

from datetime import date

from odoo.tests.common import tagged

from odoo.addons.cmc_account.tests.f2_01b_common import OCT_DAY, F201bCommon

WAGES = {"mon": 4500.0, "ver": 2500.0, "man": 1200.0, "mag": 900.0, "com": 1400.0, "amm": 1800.0}
EXPECTED = {"mon": 45000.00, "ver": 25000.00, "man": 12000.00, "mag": 9000.00, "com": 14000.00, "amm": 18000.00}


@tagged("post_install", "-at_install")
class TestF201bEmployeeRule(F201bCommon):
    """FS-0106 US-03: the payroll summary entry lands where the people work."""

    def setUp(self):
        super().setUp()
        for account in (self.acc_salaries, self.acc_social, self.acc_tfr):
            self._map(account, self.n_per)

    def _employee(self, name, wage, center=None):
        # why sudo: the employees and their wages are HR data, set up by HR; the actor of these tests is the accountant
        return self.env["hr.employee"].sudo().create({
            "name": name, "company_id": self.company.id, "wage": wage, "date_version": date(2026, 1, 1),
            "cmc_center_id": center.id if center else False,
        })

    def _r010(self):
        return self._rule("R-010", sequence=10, rule_type="employee", account_code_prefix="64.01, 64.02, 64.03")

    def _payroll(self, salaries=90000.00, social=27000.00, tfr=6000.00):
        rows = [(self.acc_salaries, salaries, None), (self.acc_social, social, None), (self.acc_tfr, tfr, None)]
        return self._entry([row for row in rows if row[1]], day=OCT_DAY, user=self.accountant)

    def test_rule_type_selection(self):
        # DL-039: the bridge adds the «by employee center» type
        keys = dict(self.env["cmc.classification.rule"]._fields["rule_type"].selection)
        self.assertEqual(set(keys), {"account", "split", "employee"})

    def test_ac04_payroll_split_on_employee_centers(self):
        # FS-0106 AC-04: MON 45,000 VER 25,000 MAN 12,000 MAG 9,000 COM 14,000 AMM 18,000, total 123,000.00
        for key, wage in WAGES.items():
            self._employee("F2B %s" % key.upper(), wage, getattr(self, key))
        rule = self._r010()
        move = self._payroll()
        lines = self._suite(move)
        self.assertEqual(lines.cmc_rule_id, rule)
        self.assertEqual(lines.cmc_cost_element_id, self.n_per, "nature Personale from the mapping")
        for key, expected in EXPECTED.items():
            center = getattr(self, key)
            cost = -sum(lines.filtered(lambda line, c=center: line.account_id == c).mapped("amount"))
            # each of the three journal items is split on its own: a cent of rounding per item at most
            self.assertAlmostEqual(cost, expected, delta=0.03, msg=key.upper())
        self.assertAlmostEqual(-sum(lines.mapped("amount")), 123000.00, places=2)
        self.assertFalse(self._queue(move))

    def test_ac04_single_line_exact(self):
        # FS-0106 AC-04 on one journal item of 123,000.00: the shares are exact
        for key, wage in WAGES.items():
            self._employee("F2B %s" % key.upper(), wage, getattr(self, key))
        self._r010()
        move = self._payroll(salaries=123000.00, social=0.0, tfr=0.0)
        lines = self._suite(move)
        for key, expected in EXPECTED.items():
            center = getattr(self, key)
            self.assertAlmostEqual(
                -sum(lines.filtered(lambda line, c=center: line.account_id == c).mapped("amount")), expected, places=2
            )

    def test_employee_without_center_goes_to_queue(self):
        # FS-0106 §7.2, updated to DL-064: the whole share of the rule waits with the reason «Employees without center»
        self._employee("F2B Mario", 3000.0, self.mon)
        lost = self._employee("F2B Luigi", 1000.0)
        self._r010()
        move = self._payroll(salaries=4000.00, social=0.0, tfr=0.0)
        self.assertFalse(self._suite(move))
        item = self._queue(move)
        self.assertRecordValues(item, [{"reason": "employee_without_center", "amount": 4000.00}])
        self.assertNotIn(lost.name, item.reason_detail or "")  # DL-057 W6

    def test_no_employee_cost_goes_to_queue(self):
        # DL-039: no wage in the company -> the whole entry in the queue «No employee cost»
        self._r010()
        move = self._payroll(salaries=4000.00, social=0.0, tfr=0.0)
        self.assertFalse(self._suite(move))
        self.assertRecordValues(self._queue(move), [{"reason": "no_employee_cost", "amount": 4000.00}])

    def test_wage_of_the_version_valid_at_the_date(self):
        # DL-039: the weight is the wage of the version valid at the date of the journal item
        mario = self._employee("F2B Mario", 1000.0, self.mon)
        self._employee("F2B Anna", 1000.0, self.ver)
        # why sudo: a new version of the contract is HR data (create_version() writes as the real user)
        self.env["hr.version"].sudo().create({"employee_id": mario.id, "date_version": date(2026, 11, 1), "wage": 3000.0})
        self._r010()
        move = self._payroll(salaries=2000.00, social=0.0, tfr=0.0)
        lines = self._suite(move)
        self.assertAlmostEqual(-sum(lines.filtered(lambda line: line.account_id == self.mon).mapped("amount")), 1000.00, places=2)

    def test_employees_of_other_companies_ignored(self):
        # DL-039: «dipendenti attivi dell'azienda»
        self._employee("F2B Mario", 1000.0, self.mon)
        other = self.setup_other_company(name="F2B hr other")["company"]
        self.env["hr.employee"].sudo().create({"name": "F2B Foreign", "company_id": other.id, "wage": 9000.0, "date_version": date(2026, 1, 1)})
        self._r010()
        move = self._payroll(salaries=2000.00, social=0.0, tfr=0.0)
        self.assertRecordValues(self._suite(move), [{"account_id": self.mon.id, "amount": -2000.00}])
