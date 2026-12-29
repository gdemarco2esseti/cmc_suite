"""RN-102 - the measure grain of cmc_base includes the ABC activity: one rule for the uniqueness check, the carry-forward
and the missing-measures reminder (QC-08), for a user without superuser rights."""

from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import new_test_user, tagged

from .abc2_common import Abc2Case

SEP, OCT = date(2026, 9, 1), date(2026, 10, 1)


@tagged("post_install", "-at_install")
class TestE2AbcGrain(Abc2Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = new_test_user(
            cls.env, login="e2_abc_grain_ctl", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=cls.company_a.id, company_ids=[(6, 0, cls.company_a.ids)],
        )
        cls.company_a.cmc_measure_carry_forward = True
        cls.Measure = cls.env["cmc.measure.quantity"].with_user(cls.controller).with_context(allowed_company_ids=cls.company_a.ids)

    def _vals(self, activity, day=SEP, quantity=5.0):
        return {
            "driver_id": self.produced.id, "company_id": self.company_a.id, "activity_id": activity.id, "date": day,
            "quantity": quantity, "note": "Counter reading",
        }

    def test_two_activities_same_driver_and_day_are_accepted(self):
        facts = self.Measure.create([self._vals(self.mach), self._vals(self.setup)])
        self.assertEqual(facts.activity_id, self.mach | self.setup)

    def test_duplicate_on_the_same_activity_is_refused(self):
        self.Measure.create(self._vals(self.mach))
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "already exists"):
            self.Measure.create(self._vals(self.mach))

    def test_carry_forward_keeps_one_measure_per_activity(self):
        self.Measure.create([self._vals(self.mach, quantity=3.0), self._vals(self.setup, quantity=4.0)])
        self.assertEqual(len(self.Measure._cmc_missing_measures(self.company_a, OCT)), 2)
        self.Measure._cmc_carry_forward_measures(self.company_a, OCT)
        carried = self.Measure.search([("date", "=", OCT), ("driver_id", "=", self.produced.id), ("origin", "=", "carried_forward")])
        self.assertEqual({(fact.activity_id, fact.quantity) for fact in carried}, {(self.mach, 3.0), (self.setup, 4.0)})

    def test_missing_measures_names_the_activity_still_to_enter(self):
        self.Measure.create([self._vals(self.mach), self._vals(self.setup)])
        self.Measure.create(self._vals(self.mach, day=OCT))
        self.assertEqual(self.Measure._cmc_missing_measures(self.company_a, OCT).activity_id, self.setup)
