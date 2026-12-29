"""Lot E6: the proposal of the centre labour rate (FS-0107 AC-03, §5.1, §5.2 «Base della tariffa del centro»; contract §4).

``cmc.labour.rate._cmc_propose_rates(company, month)`` → (rates, warnings): for every centre of the company with a practical
capacity covering the month (E2 ``cmc.capacity.analysis.capacity_practical``, pro rata of the whole months of its span), rate =
personnel cost of the centre in the base / practical hours, state Proposed. Base = company ``cmc_labour_rate_base``: ``budget``
(default; tested in cmc_suite/tests/test_e6_rate_budget.py, it needs cmc_budget) or ``actual`` (gross personnel cost of the
month: natures of class Personnel, transfer legs out). Runs as the user. A proposed rate is updated in place, an approved one is
never touched.
"""

from datetime import date

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from .e6_common import OCT, OCT_END, E6Mixin


@tagged("post_install", "-at_install")
class TestE6RateProposal(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Rate")
        cls.hours = cls.env["cmc.cost.driver"].create({"name": "E6 Ore MOD", "code": "E6RATEH", "company_id": cls.company.id})
        # a non-personnel cost of MON: it is not part of the rate
        cls.env["account.analytic.line"].create({
            "name": "Manutenzione MON", "date": OCT_END, "company_id": cls.company.id, "amount": -3000.0,
            "account_id": cls.mon.id, "cmc_behavior": "fixed", "cmc_cost_element_id": cls.services.id,
        })

    def _capacity(self, center=None, practical=1200.0, date_from=OCT, date_to=OCT_END):
        Capacity = self.env["cmc.capacity.analysis"]
        vals = {"practical_method": "manual"} if "practical_method" in Capacity._fields else {}
        return Capacity.create({
            "company_id": self.company.id, "center_id": (center or self.mon).id, "driver_id": self.hours.id,
            "date_from": date_from, "date_to": date_to, "capacity_theoretical": practical * 1.25, "capacity_practical": practical, **vals,
        })

    def _propose(self, user=None):
        return self.env["cmc.labour.rate"].with_user(user or self.analyst)._cmc_propose_rates(self.company, OCT)

    def test_settings_rate_base(self):
        """FS-0107 §5.2: «Base della tariffa del centro» Budget (default) / Actual of the month, per company, in the settings."""
        self.assertEqual(self.company.cmc_labour_rate_base, "budget")
        self.assertIn("cmc_labour_rate_base", self.env["res.config.settings"]._fields)
        keys = dict(self.env["res.company"]._fields["cmc_labour_rate_base"].selection)
        self.assertEqual(set(keys), {"budget", "actual"})

    def test_ac03_actual_base_personnel_over_practical_hours(self):
        """FS-0107 AC-03 on the actual base: personnel of MON in October 45.000,00 (the 3.000,00 of services out) / 1.200
        practical hours → 37,50 €/h, Proposed, no base version."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        rates, warnings = self._propose()
        self.assertFalse(warnings)
        self.assertRecordValues(rates.sudo(), [{
            "center_id": self.mon.id, "date": OCT, "personnel_cost": 45000.0, "practical_hours": 1200.0, "hourly_rate": 37.5,
            "state": "proposed", "version_id": False,
        }])

    def test_ac03_practical_hours_of_a_yearly_capacity_pro_rata(self):
        """Contract §4: a capacity of the year 2026 (14.400 practical hours) gives October 1.200 hours."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity(practical=14400.0, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))
        rates, _warnings = self._propose()
        self.assertRecordValues(rates.sudo(), [{"practical_hours": 1200.0, "hourly_rate": 37.5}])

    def test_ac03_transfer_legs_are_not_personnel_cost(self):
        """AD-136 / AC-03: the relief of a previous transfer (MOD absorbed on MON) does not lower the base: still 45.000,00."""
        self.company.cmc_labour_rate_base = "actual"
        anna = self._employee("A. Bianchi")
        self._log(anna, self.c101, 100.0)
        self._run()
        self._capacity()
        rates, _warnings = self._propose()
        self.assertRecordValues(rates.sudo(), [{"personnel_cost": 45000.0}])

    def test_ac03_second_proposal_updates_the_proposed_rate(self):
        """Contract §4: one rate per centre and month (unique index): proposing again rewrites the proposed rate in place."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        first, _warnings = self._propose()
        self.env["account.analytic.line"].create({
            "name": "Straordinari MON", "date": OCT_END, "company_id": self.company.id, "amount": -3000.0,
            "account_id": self.mon.id, "cmc_behavior": "fixed", "cmc_cost_element_id": self.personnel.id,
        })
        second, _warnings = self._propose()
        self.assertEqual(second, first)
        self.assertRecordValues(second.sudo(), [{"personnel_cost": 48000.0, "hourly_rate": 40.0, "state": "proposed"}])

    def test_ac03_approved_rate_is_never_touched(self):
        """FS-0107 §5.1 «Stato Proposta / Approvata»: an approved rate stays as the Controller approved it."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        approved = self.env["cmc.labour.rate"].create({
            "center_id": self.mon.id, "date": OCT, "company_id": self.company.id, "personnel_cost": 40000.0, "practical_hours": 1000.0,
        })
        approved.with_user(self.manager).action_approve()
        self._propose()
        self.assertRecordValues(approved, [{"state": "approved", "personnel_cost": 40000.0, "practical_hours": 1000.0}])

    def test_ac03_centre_without_capacity_is_reported(self):
        """Contract §4: a centre without practical capacity of the month gets no rate and the warning
        "MON has no practical capacity for October 2026: no labour rate proposed." (only centres that receive hours are read:
        MON has employees)."""
        self.company.cmc_labour_rate_base = "actual"
        self._employee("A. Bianchi")
        rates, warnings = self._propose()
        self.assertFalse(rates)
        self.assertIn("MON has no practical capacity for October 2026: no labour rate proposed.", warnings)

    # ---- rights ------------------------------------------------------------------------------------------------------

    def test_ac03_analyst_proposes_controller_approves(self):
        """FS-0107 §3: the Analyst proposes (the rate is born Proposed), only the Controller approves it."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        rates, _warnings = self._propose(user=self.analyst)
        with self.assertRaises(AccessError):
            rates.with_user(self.analyst).action_approve()
        rates.with_user(self.manager).action_approve()
        self.assertEqual(rates.sudo().state, "approved")

    def test_ac03_user_without_cdg_cannot_propose(self):
        """FS-0107 §3: an internal user without CdG groups cannot propose rates."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        with self.assertRaises(AccessError):
            self._propose(user=self.outsider)

    # ---- cost of access ----------------------------------------------------------------------------------------------

    def test_proposal_queries_independent_of_the_number_of_centres(self):
        """AD NFR: one aggregate for the costs, one search for the capacities: 1 or 12 centres cost the same queries."""
        self.company.cmc_labour_rate_base = "actual"
        self._capacity()
        small = self._count_queries(self._propose)
        Account, Line = self.env["account.analytic.account"], self.env["account.analytic.line"]
        for index in range(11):
            center = Account.create({
                "name": "Reparto %s" % index, "code": "R%02d" % index, "plan_id": self.plan.id, "cmc_center_type": "final",
                "company_id": self.company.id,
            })
            Line.create({
                "name": "Personale", "date": OCT_END, "company_id": self.company.id, "amount": -1000.0, "account_id": center.id,
                "cmc_behavior": "fixed", "cmc_cost_element_id": self.personnel.id,
            })
            self._capacity(center=center, practical=100.0)
        large = self._count_queries(self._propose)
        self.assertLessEqual(large, small + 4, "per-centre queries (%s -> %s)" % (small, large))
