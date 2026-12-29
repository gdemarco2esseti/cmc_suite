"""Merge of lots D and E of area 01 (DL-224): what neither lot could test alone.

- The perimeter of lot D follows the dated assignments and the centre typology of lot E.
- Direction reads the models lot E added; the reminder of a missing measure can be opened by the centre manager.
"""

from datetime import date, timedelta

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import F201kMixin

SINCE_EVER = date(1900, 1, 1)


@tagged("post_install", "-at_install")
class TestF201MergeDE(F201kMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2DE")
        cls.today = fields.Date.context_today(cls.env.user)

    def _seen(self, user):
        lines = self.env(user=user, su=False)["account.analytic.line"].search([("company_id", "=", self.company.id)])
        return lines.sudo().account_id & self.centers

    def _assignment(self, center):
        return self.resp_prod.assignment_ids.filtered(lambda a: a.center_id == center)

    def test_closing_an_assignment_takes_the_center_away(self):
        self.assertEqual(self._seen(self.gialli), self.centers, "cache warm")
        self._assignment(self.mag).date_to = self.today - timedelta(days=1)
        self.assertEqual(self._seen(self.gialli), self.centers - self.mag)

    def test_new_and_deleted_assignment(self):
        other = self.env["cmc.responsibility.center"].create(
            {"name": "RESP-MAG", "owner_id": self.costa.id, "company_id": self.company.id}
        )
        self._assignment(self.mag).unlink()
        self.assertEqual(self._seen(self.gialli), self.centers - self.mag)
        self.assertFalse(self._seen(self.costa), "cache warm")
        self.env["cmc.responsibility.assignment"].create(
            {"responsibility_id": other.id, "center_id": self.mag.id, "date_from": SINCE_EVER}
        )
        self.assertEqual(self._seen(self.costa), self.mag)

    def test_assignment_that_ends_by_itself(self):
        # nobody writes the day after the end date: the daily job recomputes the current set and the perimeters
        assignment = self._assignment(self.mag)
        assignment.date_to = self.today
        self.assertEqual(self._seen(self.gialli), self.centers, "still valid today, cache warm")
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE cmc_responsibility_assignment SET date_to = %s WHERE id = %s", (self.today - timedelta(days=1), assignment.id)
        )
        self.env.invalidate_all()
        self.env["cmc.responsibility.center"]._cmc_refresh_current_centers()
        self.assertEqual(self._seen(self.gialli), self.centers - self.mag)

    def test_account_that_becomes_a_center_by_typology(self):
        Account = self.env(user=self.costa, su=False)["account.analytic.account"]
        self.assertIn(self.neutral.id, Account.search([("company_id", "=", self.company.id)]).ids, "not a center: visible, cache warm")
        self.neutral.write({
            "cmc_center_typology": "functional", "cmc_center_level": "final", "cmc_cost_destination": "period",
        })
        self.assertNotIn(self.neutral.id, Account.search([("company_id", "=", self.company.id)]).ids)

    def test_direction_reads_every_assignment(self):
        for user in (self.direction, self.analyst):
            found = self.env(user=user, su=False)["cmc.responsibility.assignment"].search([("company_id", "=", self.company.id)])
            self.assertEqual(set(found.center_id.ids), set(self.centers.ids), user.name)

    def test_center_manager_opens_the_measure_he_is_asked_for(self):
        driver = self.env["cmc.cost.driver"].create({"name": "F2DE m2", "code": "F2DE-M2", "company_id": self.company.id})
        missing = self.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "center_id": self.mag.id, "date": date(2026, 10, 1), "quantity": 10.0, "company_id": self.company.id,
        })
        asked = self.env["cmc.measure.quantity"]._cmc_responsibles(missing, date(2026, 11, 1))
        self.assertEqual(asked[driver.id, self.mag.id], self.neri)
        self.assertEqual(driver.with_user(self.neri).name, "F2DE m2")
