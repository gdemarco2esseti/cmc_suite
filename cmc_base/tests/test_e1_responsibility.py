"""Lot E1 - FS-0103 responsibility centres: dated assignment of the cost centres (AD-210), types, hierarchy.

CONTRACT: docs/plans/2026-12-21-lotto-E1-contract.md §2.
- ``cmc.responsibility.assignment`` (responsibility_id, center_id, date_from, date_to, company_id): one responsibility
  centre per cost centre at a date (non-overlap guard, bounds inclusive, empty end = open).
- ``cmc.responsibility.center.center_ids`` stays on the same relation table, computed stored = the centres assigned
  at ``context_today``; inverse = undated link from 1900-01-01; cron ``_cmc_refresh_current_centers()``.
- ``_cmc_responsibility_summary`` reads the dated assignments.

Numbers of the spec (FS-0103 AC-08, §7.1): MON belongs to RESP-PROD from 01/01/2024; RESP-COM from 01/01/2026 without
closing the first link -> «The center MON already belongs to RESP-PROD in this period.»; RESP-PROD, RESP-COM,
RESP-AMM under RESP-DG; RESP-AMM is «di spesa discrezionale».
"""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged

from .day_common import CompanyDayMixin
from .f2_01_common import NOV_DAY, OCT_DAY, F201Mixin

TODAY = "2026-12-21"
JAN_2024 = date(2024, 1, 1)
DEC_2025 = date(2025, 12, 31)
JAN_2026 = date(2026, 1, 1)
OCT_END = date(2026, 10, 31)
NOV = date(2026, 11, 1)
SPAN = (date(2026, 10, 1), date(2026, 11, 30))
SINCE_EVER = date(1900, 1, 1)
OVERLAP = r"The center MON already belongs to RESP-PROD in this period\."


@tagged("post_install", "-at_install")
@freeze_time(TODAY)
class TestE1Responsibility(CompanyDayMixin, F201Mixin, TransactionCase):
    """FS-0103 US-04: each cost centre answers to one responsibility centre at a date."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("E1R")
        cls.mon = cls.center
        cls.mon.code = "MON"
        cls.ver = cls.env["account.analytic.account"].create({
            "name": "E1R VER", "code": "VER", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id,
        })
        Resp = cls.env["cmc.responsibility.center"]
        cls.resp_prod = Resp.create({"name": "RESP-PROD", "company_id": cls.company.id, "owner_id": cls.manager.id})
        cls.resp_com = Resp.create({
            "name": "RESP-COM", "company_id": cls.company.id, "owner_id": cls.manager.id, "responsibility_type": "revenue",
        })
        cls.refused = new_test_user(
            cls.env, login="e1r_refused", name="E1R no CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _assign(self, resp, center=None, date_from=JAN_2024, date_to=False, user=None):
        return self.env["cmc.responsibility.assignment"].with_user(user or self.manager).create({
            "responsibility_id": resp.id, "center_id": (center or self.mon).id, "date_from": date_from, "date_to": date_to,
        })

    def _assignments(self, center=None):
        return self.env["cmc.responsibility.assignment"].search([("center_id", "=", (center or self.mon).id)], order="date_from")

    # ---- AC-08 non-overlap ------------------------------------------------------------------------------------------

    def test_ac08_second_responsibility_same_period_refused(self):
        """FS-0103 AC-08: MON in RESP-PROD from 01/01/2024, then RESP-COM from 01/01/2026 without closing -> blocked."""
        self._assign(self.resp_prod)
        with self.assertRaisesRegex(ValidationError, OVERLAP), self.env.cr.savepoint():
            self._assign(self.resp_com, date_from=JAN_2026)
        self.assertEqual(self._assignments().responsibility_id, self.resp_prod)

    def test_ac08_overlap_with_a_closed_link_refused(self):
        """FS-0103 AC-08: bounds are inclusive: the new link may start only after the end of the previous one."""
        self._assign(self.resp_prod, date_to=JAN_2026)
        with self.assertRaisesRegex(ValidationError, OVERLAP), self.env.cr.savepoint():
            self._assign(self.resp_com, date_from=JAN_2026)

    def test_ac08_overlap_by_extending_the_end_date_refused(self):
        """FS-0103 AC-08: the guard holds on write as well."""
        first = self._assign(self.resp_prod, date_to=DEC_2025)
        self._assign(self.resp_com, date_from=JAN_2026)
        with self.assertRaisesRegex(ValidationError, OVERLAP), self.env.cr.savepoint():
            first.with_user(self.manager).write({"date_to": False})

    def test_ac08_link_after_closing_the_previous_one(self):
        """FS-0103 AC-08 / US-04: close RESP-PROD on 31/12/2025, then RESP-COM from 01/01/2026 -> accepted."""
        self._assign(self.resp_prod, date_to=DEC_2025)
        self._assign(self.resp_com, date_from=JAN_2026)
        self.assertRecordValues(self._assignments(), [
            {"responsibility_id": self.resp_prod.id, "date_from": JAN_2024, "date_to": DEC_2025, "company_id": self.company.id},
            {"responsibility_id": self.resp_com.id, "date_from": JAN_2026, "date_to": False, "company_id": self.company.id},
        ])

    def test_ac08_one_responsibility_groups_many_centers(self):
        """FS-0103 §5.2 «Centri di costo raggruppati»: MON and VER both under RESP-PROD."""
        self._assign(self.resp_prod)
        self._assign(self.resp_prod, center=self.ver)
        self.assertEqual(self.resp_prod.center_ids, self.mon | self.ver)

    def test_ac08_end_before_start_refused(self):
        """FS-0103 AC-08: an assignment cannot end before it starts."""
        with self.assertRaisesRegex(ValidationError, r"The end date of the assignment cannot be before its start date\."), self.env.cr.savepoint():
            self._assign(self.resp_prod, date_from=JAN_2026, date_to=DEC_2025)

    def test_ac08_center_of_another_company_refused(self):
        """FS-0103 / DL-003: check_company on the assigned centre."""
        other = self.env["res.company"].create({"name": "E1R other"})
        foreign = self.env["account.analytic.account"].create(
            {"name": "E1R foreign", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": other.id}
        )
        with self.assertRaises(UserError):
            self._assign(self.resp_prod, center=foreign)

    # ---- AD-210: the current set keeps the readers working -------------------------------------------------------------

    def test_ad210_current_centers_follow_the_assignments(self):
        """AD-210: center_ids = the centres assigned today; the inverse field on the centre follows."""
        self._assign(self.resp_prod, date_to=DEC_2025)
        self._assign(self.resp_com, date_from=JAN_2026)
        self.assertFalse(self.resp_prod.center_ids)
        self.assertEqual(self.resp_com.center_ids, self.mon)
        self.assertEqual(self.mon.cmc_responsibility_ids, self.resp_com)

    def test_ad210_future_assignment_becomes_current_with_the_cron(self):
        """AD-210: a link starting tomorrow is not current today; the daily refresh makes it current on its day."""
        self._assign(self.resp_prod, date_to=date(2026, 12, 31))
        self._assign(self.resp_com, date_from=date(2027, 1, 1))
        self.assertEqual(self.resp_prod.center_ids, self.mon)
        with freeze_time("2027-01-02"):
            self.env["cmc.responsibility.center"]._cmc_refresh_current_centers()
            self.env.invalidate_all()
            self.assertFalse(self.resp_prod.center_ids)
            self.assertEqual(self.resp_com.center_ids, self.mon)

    def test_rn101_cron_turns_over_after_italian_midnight(self):
        """RN-101: the record rules read the current set, so the daily refresh runs at 23:05 UTC (00:05 CET), not at install time."""
        cron = self.env.ref("cmc_base.ir_cron_cmc_responsibility_current_centers")
        self.assertEqual((cron.interval_number, cron.interval_type), (1, "days"))
        self.assertEqual((cron.nextcall.hour, cron.nextcall.minute), (23, 5))

    def test_daily_refresh_reads_the_new_day_of_the_company(self):
        """DL-547: at 23:05 UTC it is already tomorrow in Italy, also for a scheduled action without a timezone."""
        self._set_company_zone(self.company)
        self._assign(self.resp_prod, date_to=date(2026, 12, 31))
        self._assign(self.resp_com, date_from=date(2027, 1, 1))
        for env in self._callers():
            with freeze_time("2026-12-31 23:05:00"):
                env["cmc.responsibility.center"]._cmc_refresh_current_centers()
                self.env.invalidate_all()
                self.assertEqual(self.resp_com.center_ids, self.mon)
                self.assertFalse(self.resp_prod.center_ids)

    def test_ad210_undated_link_is_an_assignment_since_ever(self):
        """AD-210: writing center_ids (old writers) creates an open assignment from 01/01/1900."""
        resp = self.env["cmc.responsibility.center"].create({
            "name": "E1R undated", "company_id": self.company.id, "owner_id": self.manager.id,
            "center_ids": [Command.set(self.ver.ids)],
        })
        self.assertRecordValues(self._assignments(self.ver), [
            {"responsibility_id": resp.id, "date_from": SINCE_EVER, "date_to": False},
        ])
        self.assertEqual(resp.center_ids, self.ver)

    def test_ad210_removing_a_center_closes_its_assignment(self):
        """AD-210: removing a centre from center_ids closes the assignment yesterday (the history stays)."""
        self._assign(self.resp_prod, center=self.ver)
        self.resp_prod.write({"center_ids": [Command.unlink(self.ver.id)]})
        self.assertRecordValues(self._assignments(self.ver), [
            {"responsibility_id": self.resp_prod.id, "date_from": JAN_2024, "date_to": date(2026, 12, 20)},
        ])
        self.assertFalse(self.resp_prod.center_ids)

    def test_ad210_undated_link_overlapping_refused(self):
        """FS-0103 AC-08 through the old writer: MON already in RESP-PROD, center_ids of RESP-COM -> blocked."""
        self._assign(self.resp_prod)
        with self.assertRaisesRegex(ValidationError, OVERLAP), self.env.cr.savepoint():
            self.resp_com.write({"center_ids": [Command.link(self.mon.id)]})

    # ---- dated responsibility report -------------------------------------------------------------------------------------

    def test_ac08_summary_reads_the_dated_assignment(self):
        """FS-0103 AC-08 / US-05: MON moves from RESP-PROD to RESP-COM on 01/11: October stays with PROD, November goes to COM."""
        self._f201_cost(1000.0, OCT_DAY, center=self.mon)
        self._f201_cost(2000.0, NOV_DAY, center=self.mon)
        self._assign(self.resp_prod, date_to=OCT_END)
        self._assign(self.resp_com, date_from=NOV)
        figures = (self.resp_prod | self.resp_com)._cmc_responsibility_summary(*SPAN)
        prod, com = figures[self.resp_prod.id], figures[self.resp_com.id]
        self.assertAlmostEqual(prod["controllable_cost"] + prod["non_controllable_cost"], 1000.0, places=2)
        self.assertAlmostEqual(com["controllable_cost"] + com["non_controllable_cost"], 2000.0, places=2)

    def test_ac08_summary_queries_do_not_grow_with_lines(self):
        """FS-0103 AC-08 cost of access: the dated perimeter is read in batch (1 vs 31 lines, 2 assignments)."""
        self._f201_cost(1000.0, OCT_DAY, center=self.mon)
        self._assign(self.resp_prod, date_to=OCT_END)
        self._assign(self.resp_com, date_from=NOV)
        resps = self.resp_prod | self.resp_com
        resps._cmc_responsibility_summary(*SPAN)  # warm-up
        self.env.invalidate_all()
        with self._f201_capture_queries() as small:
            resps._cmc_responsibility_summary(*SPAN)
        for index in range(30):
            self._f201_cost(10.0, OCT_DAY if index % 2 else NOV_DAY, center=self.mon)
        self.env.invalidate_all()
        with self._f201_capture_queries() as large:
            figures = resps._cmc_responsibility_summary(*SPAN)
        self.assertEqual(len(large), len(small), "the dated summary must not read line by line")
        prod = figures[self.resp_prod.id]
        self.assertAlmostEqual(prod["controllable_cost"] + prod["non_controllable_cost"], 1150.0, places=2)

    # ---- §5.2 type and hierarchy --------------------------------------------------------------------------------------------

    def test_discretionary_expense_type(self):
        """FS-0103 §5.2: «Di spesa discrezionale» (RESP-AMM)."""
        amm = self.env["cmc.responsibility.center"].create({
            "name": "RESP-AMM", "company_id": self.company.id, "owner_id": self.manager.id,
            "responsibility_type": "discretionary",
        })
        self.assertEqual(amm.responsibility_type, "discretionary")

    def test_parent_responsibility_center(self):
        """FS-0103 §7.1 step 1: PROD and COM under DG."""
        dg = self.env["cmc.responsibility.center"].create({
            "name": "RESP-DG", "company_id": self.company.id, "owner_id": self.manager.id, "responsibility_type": "profit",
        })
        (self.resp_prod | self.resp_com).write({"parent_id": dg.id})
        self.assertEqual(dg.child_ids, self.resp_prod | self.resp_com)

    def test_parent_cycle_refused(self):
        """FS-0103 §5.2: the hierarchy of the responsibility centres has no cycle."""
        self.resp_com.parent_id = self.resp_prod
        with self.assertRaisesRegex(ValidationError, r"The parent responsibility center creates a cycle in the hierarchy\."), self.env.cr.savepoint():
            self.resp_prod.parent_id = self.resp_com

    # ---- rights and companies (DL-003, DL-108) -------------------------------------------------------------------------------

    def test_controller_creates_and_analyst_reads(self):
        """FS-0103 §3: the Controller configures, the Analyst consults."""
        assignment = self._assign(self.resp_prod, user=self.manager)
        self.assertEqual(assignment.with_user(self.analyst).responsibility_id, self.resp_prod)

    def test_analyst_cannot_create(self):
        """FS-0103 §3: the Analyst proposes, he does not configure (ACL user 1,0,0,0, DL-202)."""
        with self.assertRaises(AccessError):
            self._assign(self.resp_prod, user=self.analyst)

    def test_user_without_cdg_refused(self):
        """DL-108: an internal user without CdG groups does not read the assignments."""
        self._assign(self.resp_prod)
        with self.assertRaises(AccessError):
            self.env["cmc.responsibility.assignment"].with_user(self.refused).search([])

    def test_other_company_does_not_see_the_assignments(self):
        """DL-003: configuration rule parent_of: a sister company does not read them."""
        self._assign(self.resp_prod)
        other = self.env["res.company"].create({"name": "E1R sister"})
        outsider = new_test_user(
            self.env, login="e1r_outsider", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=other.id, company_ids=[Command.set(other.ids)],
        )
        self.assertFalse(self.env["cmc.responsibility.assignment"].with_user(outsider).search([]))
