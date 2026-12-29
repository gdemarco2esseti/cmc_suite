"""Lot F, piece F4 - FS-0102 §6: the starter nature plan brings the default cost behaviors of the natures it creates.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F4. ``cmc.cost.element.action_load_starter_plan()`` also creates, valid
from 1 January of the current year, for every center (``center_id`` empty) and without an end date:
N.MAT.01 variable on MRP_PRODUCED_QTY, N.GOD.01 fixed (no driver), N.SER.02 semi-variable on MRP_MACHINE_HOURS.
Only for the natures created by that very call, and only when the driver exists for the company.

The two drivers belong to cmc_mrp, which cmc_base does not depend on: each test states whether they exist.
"""

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from .f2_01_common import F201Mixin

PRODUCED, MACHINE = "MRP_PRODUCED_QTY", "MRP_MACHINE_HOURS"
DEFAULTS = ("N.MAT.01", "N.GOD.01", "N.SER.02")


@tagged("post_install", "-at_install")
class TestF4StarterBehaviors(F201Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("F4st")
        cls.year_start = fields.Date.context_today(cls.env.user).replace(month=1, day=1)

    # ---- helpers ---------------------------------------------------------------------------------------------------

    def _drivers(self, *codes):
        """Exactly `codes`, among the two production drivers, exist as shared drivers (whatever modules are installed)."""
        Driver = self.env["cmc.cost.driver"].with_context(active_test=False)
        shared = {driver.code: driver for driver in Driver.search([("code", "in", (PRODUCED, MACHINE)), ("company_id", "=", False)])}
        for code in (PRODUCED, MACHINE):
            if code in codes and code not in shared:
                shared[code] = Driver.create({"name": "F4 %s" % code, "code": code, "company_id": False})
            elif code not in codes and code in shared:
                shared.pop(code).code = "F4_GONE_%s" % code
        return shared

    def _load(self):
        self.env["cmc.cost.element"].with_user(self.manager).action_load_starter_plan()

    def _nature(self, code, **vals):
        return self.env["cmc.cost.element"].create({"name": "F4 %s" % code, "code": code, "company_id": self.company.id, **vals})

    def _behaviors(self, company=None):
        """{nature code: behavior} of the company."""
        found = self.env["cmc.cost.behavior"].search([("company_id", "=", (company or self.company).id)])
        by_code = {behavior.element_id.code: behavior for behavior in found}
        self.assertEqual(len(by_code), len(found), "one behavior per nature")
        return by_code

    # ---- tests -----------------------------------------------------------------------------------------------------

    def test_starter_plan_creates_the_three_default_behaviors(self):
        """FS-0102 §6: raw materials vary with the pieces, rents are fixed, energy is semi-variable on machine hours."""
        drivers = self._drivers(PRODUCED, MACHINE)
        self._load()
        behaviors = self._behaviors()
        self.assertEqual(set(behaviors), set(DEFAULTS))
        common = {"center_id": False, "date_from": self.year_start, "date_to": False, "company_id": self.company.id}
        for code, behavior, driver_id in (
            ("N.MAT.01", "variable", drivers[PRODUCED].id), ("N.GOD.01", "fixed", False), ("N.SER.02", "semi_variable", drivers[MACHINE].id),
        ):
            with self.subTest(nature=code):
                self.assertRecordValues(behaviors[code], [{"behavior": behavior, "driver_id": driver_id, **common}])

    def test_without_drivers_only_the_fixed_behavior(self):
        """Contract F4: a suite without the production bridge has no driver to vary with: the plan still loads, rents are fixed."""
        self._drivers()
        self._load()
        self.assertEqual(set(self._behaviors()), {"N.GOD.01"})
        self.assertTrue(self.env["cmc.cost.element"].search([("company_id", "=", self.company.id), ("code", "=", "N.MAT.01")]))

    def test_each_driver_is_checked_on_its_own(self):
        """Contract F4: machine hours missing, pieces there: the energy has no behavior, the raw materials do."""
        self._drivers(PRODUCED)
        self._load()
        self.assertEqual(set(self._behaviors()), {"N.MAT.01", "N.GOD.01"})

    def test_driver_of_another_company_is_not_used(self):
        """Company isolation: the driver of another company with the same code does not exist for this one."""
        self._drivers()
        other = self.env["res.company"].create({"name": "F4 other"})
        self.env["cmc.cost.driver"].create({"name": "F4 foreign", "code": PRODUCED, "company_id": other.id})
        self._load()
        self.assertEqual(set(self._behaviors()), {"N.GOD.01"})

    def test_nature_already_there_gets_no_behavior(self):
        """Contract F4: the energy typed by the company is left alone (it may have been decided so); the two new natures get theirs."""
        self._drivers(PRODUCED, MACHINE)
        self._nature("N.SER.02")
        self._load()
        self.assertEqual(set(self._behaviors()), {"N.MAT.01", "N.GOD.01"})

    def test_company_with_the_natures_gets_none(self):
        """Contract F4: the plan loaded before this version, one nature archived since: loading it again declares nothing."""
        self._drivers(PRODUCED, MACHINE)
        for code in DEFAULTS:
            self._nature(code, active=code != "N.GOD.01")
        self._load()
        self.assertFalse(self._behaviors())

    def test_second_load_does_not_bring_back_a_deleted_behavior(self):
        """The Controller removed a default he does not agree with: pressing the button again does not restore it."""
        self._drivers(PRODUCED, MACHINE)
        self._load()
        behaviors = self._behaviors()
        self.assertEqual(set(behaviors), set(DEFAULTS))
        behaviors["N.SER.02"].with_user(self.manager).unlink()
        self._load()
        self.assertEqual(set(self._behaviors()), {"N.MAT.01", "N.GOD.01"})

    def test_other_companies_are_not_touched(self):
        """Company isolation: the plan is loaded for the company of the Controller only."""
        self._drivers(PRODUCED, MACHINE)
        other = self.env["res.company"].create({"name": "F4 bystander"})
        self._load()
        self.assertEqual(len(self._behaviors()), 3)
        self.assertFalse(self._behaviors(company=other))
