"""Lot E6: the centre labour rate proposed from the Budget version (FS-0107 AC-03, §5.1 «Versione base: Budget 2026», §5.2 base
Budget = default; contract §4).

The Budget reader needs ``cmc.budget.line`` (cmc_budget), which cmc_hr_timesheet does not depend on today: only the suite sees
both, so this test lives here and does not force where the reader is implemented (contract §4, DL to confirm).
Base version = the approved reference Budget version (``version_type`` budget, ``state`` done, ``is_reference``) of the company
whose span covers the month; personnel cost = its cost lines of the month on the centre whose nature is of class Personnel
(``amount_company``, sign turned to a positive cost).
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_hr_timesheet.tests.e6_common import OCT, OCT_END, E6Mixin


@tagged("post_install", "-at_install")
class TestE6RateBudget(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Budget")
        # the actual personnel of October is 48.000,00 (fixture 45.000 + 3.000): a rate of 40,00 would mean the actual was read
        cls.env["account.analytic.line"].create({
            "name": "Straordinari MON", "date": OCT_END, "company_id": cls.company.id, "amount": -3000.0,
            "account_id": cls.mon.id, "cmc_behavior": "fixed", "cmc_cost_element_id": cls.personnel.id,
        })
        hours = cls.env["cmc.cost.driver"].create({"name": "E6 Ore MOD budget", "code": "E6BUDH", "company_id": cls.company.id})
        Capacity = cls.env["cmc.capacity.analysis"]
        vals = {"practical_method": "manual"} if "practical_method" in Capacity._fields else {}
        Capacity.create({
            "company_id": cls.company.id, "center_id": cls.mon.id, "driver_id": hours.id, "date_from": OCT, "date_to": OCT_END,
            "capacity_theoretical": 1500.0, "capacity_practical": 1200.0, **vals,
        })
        cls.version = cls.env["cmc.plan.version"].create({
            "name": "Budget 2026", "version_type": "budget", "company_id": cls.company.id,
            "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31),
        })
        Line = cls.env["cmc.budget.line"]
        Line.create([
            {"version_id": cls.version.id, "kind": "cost", "center_id": cls.mon.id, "element_id": element.id, "behavior": "fixed",
             "date": month, "figure": figure}
            for element, month, figure in (
                (cls.personnel, OCT, 45000.0),
                (cls.services, OCT, 2000.0),  # not personnel
                (cls.personnel, date(2026, 11, 1), 50000.0),  # another month
            )
        ])

    def _propose(self):
        return self.env["cmc.labour.rate"].with_user(self.analyst)._cmc_propose_rates(self.company, OCT)

    def test_ac03_budget_base_proposes_37_50(self):
        """FS-0107 AC-03: personnel of MON in Budget 2026 for October 45.000,00 / 1.200 practical hours → 37,50 €/h, Proposed,
        base version Budget 2026 (the default base of a new company)."""
        self.version.with_user(self.manager).action_approve()
        self.assertEqual(self.company.cmc_labour_rate_base, "budget")
        rates, warnings = self._propose()
        self.assertFalse(warnings)
        self.assertRecordValues(rates.sudo(), [{
            "center_id": self.mon.id, "personnel_cost": 45000.0, "practical_hours": 1200.0, "hourly_rate": 37.5,
            "state": "proposed", "version_id": self.version.id,
        }])

    def test_ac03_draft_budget_is_not_a_base(self):
        """Contract §4: a Budget version not approved is no base: no rate and the warning
        "No approved Budget version covers October 2026: no labour rate proposed."."""
        rates, warnings = self._propose()
        self.assertFalse(rates)
        self.assertIn("No approved Budget version covers October 2026: no labour rate proposed.", warnings)

    def test_ac03_actual_base_reads_the_actual(self):
        """FS-0107 §5.2 «Consuntivo del mese»: with the actual base the same centre gets 48.000,00 / 1.200 = 40,00 €/h."""
        self.version.with_user(self.manager).action_approve()
        self.company.cmc_labour_rate_base = "actual"
        rates, _warnings = self._propose()
        self.assertRecordValues(rates.sudo(), [{"personnel_cost": 48000.0, "hourly_rate": 40.0, "version_id": False}])
