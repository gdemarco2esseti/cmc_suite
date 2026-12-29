"""Lot E3 - FS-0102 US-01 in the classification engine: the behaviour of a cost line comes from its nature (DL-034, AD-208).

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §1-§2.
- ``_cmc_auto_classify`` fills (fill-only) ``cmc_behavior`` from ``cmc.cost.behavior`` of (nature of the line, centre),
  centre-specific first, then generic, at the reference date; a step behaviour gives ``fixed``. A rule's behaviour wins.
- Open months only (I1): a closed month keeps its lines as they are.
- Creating a behaviour fills the open-month lines of that nature still without one, in batch.

The bills are posted by the accountant without CdG rights (the engine runs in his posting); the behaviours are
declared by the Controller.
"""

from datetime import date

from odoo.tests.common import tagged

from .f2_01b_common import JAN, NOV, NOV_DAY, OCT, OCT_DAY, F201bCommon


@tagged("post_install", "-at_install")
class TestE3BehaviorEngine(F201bCommon):
    """FS-0102 US-01: «i metodi a valle sanno come trattarlo» without anybody classifying the line by hand."""

    def setUp(self):
        super().setUp()
        self._map(self.acc_energy, self.n_ene)
        self.r_ene = self._rule("R-ENE", self.mon, sequence=40, account=self.acc_energy)

    def _behavior(self, behavior, center=None, date_from=JAN, date_to=False, **vals):
        values = {
            "company_id": self.company.id, "element_id": self.n_ene.id, "center_id": center.id if center else False,
            "behavior": behavior, "date_from": date_from, "date_to": date_to, **vals,
        }
        if behavior != "fixed" and "driver_id" not in vals:
            values["driver_id"] = self.driver.id
        return self.env["cmc.cost.behavior"].with_user(self.controller).create(values)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "E3 machine hours", "code": "E3ENGMH", "company_id": cls.company.id})

    def test_generic_behaviour_of_the_nature(self):
        """FS-0102 US-01 / DL-034: energy is semi-variable for every centre -> the MON line is semi-variable."""
        self._behavior("semi_variable")
        bill = self._bill(self.acc_energy, 1200.00)
        self.assertRecordValues(self._suite(bill), [{"account_id": self.mon.id, "cmc_behavior": "semi_variable"}])

    def test_centre_exception_wins(self):
        """FS-0102 §5.1: SG has its own behaviour (fixed); MON keeps the generic one."""
        self._behavior("semi_variable")
        self._behavior("fixed", center=self.sg)
        self._rule("R-ENE-SG", self.sg, sequence=10, account=self.acc_energy, partner_id=self.partner_gamma.id)
        to_sg = self._bill(self.acc_energy, 500.00, partner=self.partner_gamma)
        to_mon = self._bill(self.acc_energy, 700.00)
        self.assertRecordValues(self._suite(to_sg), [{"account_id": self.sg.id, "cmc_behavior": "fixed"}])
        self.assertRecordValues(self._suite(to_mon), [{"account_id": self.mon.id, "cmc_behavior": "semi_variable"}])

    def test_behaviour_valid_at_the_reference_date(self):
        """FS-0102 RF-BAS-011: variable until 31/10/2026, fixed from 01/11/2026: each bill reads its own date."""
        self._behavior("variable", date_to=date(2026, 10, 31))
        self._behavior("fixed", date_from=NOV)
        october = self._bill(self.acc_energy, 300.00, day=OCT_DAY)
        november = self._bill(self.acc_energy, 300.00, day=NOV_DAY)
        self.assertEqual(self._suite(october).cmc_behavior, "variable")
        self.assertEqual(self._suite(november).cmc_behavior, "fixed")

    def test_step_behaviour_is_fixed_on_the_line(self):
        """AD-208: the line has no step value: inside its step a step cost is fixed."""
        self._behavior("step", step_width=20.0, step_cost=3000.0)
        bill = self._bill(self.acc_energy, 3000.00)
        self.assertEqual(self._suite(bill).cmc_behavior, "fixed")

    def test_rule_behaviour_wins(self):
        """FS-0106: a rule that states the behaviour keeps it; the nature only fills what nobody decided."""
        self._behavior("fixed")
        self.r_ene.with_user(self.controller).write({"cmc_behavior": "variable"})
        bill = self._bill(self.acc_energy, 400.00)
        self.assertEqual(self._suite(bill).cmc_behavior, "variable")

    def test_new_behaviour_fills_open_months_only(self):
        """DL-034 / I1: lines posted before the behaviour existed get it in November (open), not in October (closed)."""
        october = self._bill(self.acc_energy, 250.00, day=OCT_DAY)
        november = self._bill(self.acc_energy, 350.00, day=NOV_DAY)
        self.assertFalse(self._suite(october | november).filtered("cmc_behavior"))
        self._close(OCT, threshold=10**9)
        self._behavior("semi_variable")
        self.assertFalse(self._suite(october).cmc_behavior, "a closed month keeps its photograph")
        self.assertEqual(self._suite(november).cmc_behavior, "semi_variable")

    def test_new_behaviour_query_count_independent_of_lines(self):
        """AD-208 NFR: the lines filled by a new behaviour are read and written in batch: 40 lines cost what 4 cost."""
        Element = self.env["cmc.cost.element"]
        small_nature = Element.create({"name": "E3 small", "code": "E3ENGSMALL", "company_id": self.company.id})
        big_nature = Element.create({"name": "E3 big", "code": "E3ENGBIG", "company_id": self.company.id})
        small_acc = self.env["account.account"].with_company(self.company).create({"code": "62.91", "name": "E3 small", "account_type": "expense"})
        big_acc = self.env["account.account"].with_company(self.company).create({"code": "62.92", "name": "E3 big", "account_type": "expense"})
        self._map(small_acc, small_nature)
        self._map(big_acc, big_nature)
        self._rule("R-E3S", self.mon, sequence=41, account=small_acc)
        self._rule("R-E3B", self.mon, sequence=42, account=big_acc)
        self._entry([(small_acc, 10.0, None)] * 4, day=NOV_DAY)
        big = self._entry([(big_acc, 10.0, None)] * 40, day=NOV_DAY)
        Behavior = self.env["cmc.cost.behavior"].with_user(self.controller)

        def declare(nature):
            Behavior.create({"company_id": self.company.id, "element_id": nature.id, "behavior": "fixed", "date_from": JAN})

        self.env.flush_all()
        self.env.invalidate_all()
        start = self.env.cr.sql_log_count
        declare(small_nature)
        self.env.flush_all()
        budget = self.env.cr.sql_log_count - start
        self.env.invalidate_all()
        with self.assertQueryCount(budget + 2):
            declare(big_nature)
            self.env.flush_all()
        self.assertEqual(set(self._suite(big).mapped("cmc_behavior")), {"fixed"})
        self.assertEqual(len(self._suite(big)), 40)

    # ---- DL-210 RN-105: a corrected or deleted declaration refreshes the open months it filled ---------------------

    def test_changed_behaviour_refreshes_open_lines_only(self):
        """RN-105 / I1: fixed -> semi-variable: the open November line follows, the closed October one stays fixed."""
        declared = self._behavior("fixed")
        october = self._bill(self.acc_energy, 250.00, day=OCT_DAY)
        november = self._bill(self.acc_energy, 350.00, day=NOV_DAY)
        self.assertEqual(self._suite(october | november).mapped("cmc_behavior"), ["fixed", "fixed"])
        self._close(OCT, threshold=10**9)
        declared.with_user(self.controller).write({"behavior": "semi_variable", "driver_id": self.driver.id})
        self.assertEqual(self._suite(october).cmc_behavior, "fixed", "a closed month keeps its photograph")
        self.assertEqual(self._suite(november).cmc_behavior, "semi_variable")

    def test_changed_behaviour_leaves_rule_lines_alone(self):
        """RN-105: the behaviour a rule states is not the declaration's to refresh."""
        declared = self._behavior("fixed")
        self.r_ene.with_user(self.controller).write({"cmc_behavior": "variable"})
        ruled = self._bill(self.acc_energy, 400.00)
        declared.with_user(self.controller).write({"behavior": "semi_variable", "driver_id": self.driver.id})
        self.assertEqual(self._suite(ruled).cmc_behavior, "variable")
        self.assertFalse(self._suite(ruled).cmc_behavior_from_declaration)

    def test_deleted_behaviour_empties_open_lines(self):
        """RN-105: deleting the declaration empties the open lines it filled."""
        declared = self._behavior("fixed")
        bill = self._bill(self.acc_energy, 300.00, day=NOV_DAY)
        self.assertEqual(self._suite(bill).cmc_behavior, "fixed")
        declared.with_user(self.controller).unlink()
        self.assertFalse(self._suite(bill).cmc_behavior)
        self.assertFalse(self._suite(bill).cmc_behavior_from_declaration)

    def test_deleted_exception_falls_back_to_generic(self):
        """RN-105: deleting the centre exception: its lines are reclassified by the generic behaviour."""
        self._behavior("semi_variable")
        exception = self._behavior("fixed", center=self.mon)
        bill = self._bill(self.acc_energy, 300.00, day=NOV_DAY)
        self.assertEqual(self._suite(bill).cmc_behavior, "fixed")
        exception.with_user(self.controller).unlink()
        self.assertEqual(self._suite(bill).cmc_behavior, "semi_variable")
