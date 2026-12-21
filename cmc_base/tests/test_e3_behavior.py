"""Lot E3 - FS-0102 US-01 / US-05: the cost behaviour, a dated configuration of the Controller (AD-208).

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §1.
"""

import re
from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e3_common import M_DRIVER, M_STEP, E3Mixin

D2025 = date(2025, 1, 1)


@tagged("post_install", "-at_install")
class TestE3Behavior(E3Mixin, TransactionCase):
    """FS-0102 §5.1: per nature (and, by exception, per nature x centre) the behaviour and its volume driver."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e3_setup("Beh")

    def _behavior(self, user=None, **vals):
        values = {"company_id": self.company.id, "element_id": self.energy.id, "behavior": "semi_variable",
                  "driver_id": self.mh.id, "date_from": D2025, **vals}
        return self.env["cmc.cost.behavior"].with_user(user or self.manager).create(values)

    # ---- AC-01 -----------------------------------------------------------------------------------------------------

    def test_ac01_fixed_without_driver_saved(self):
        """FS-0102 AC-01: «Affitto capannone» Fixed, saved by the Controller without a driver."""
        behavior = self._behavior(element_id=self.rent.id, behavior="fixed", driver_id=False)
        self.assertRecordValues(behavior, [{"behavior": "fixed", "driver_id": False, "element_id": self.rent.id}])

    def test_ac01_variable_semi_variable_step_need_a_driver(self):
        """FS-0102 AC-01 / §11: Variable, Semi-variable and Step without driver are refused with the spec message."""
        for kind in ("variable", "semi_variable", "step"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValidationError, re.escape(M_DRIVER)), self.env.cr.savepoint():
                self._behavior(behavior=kind, driver_id=False, step_width=20.0, step_cost=3000.0)

    def test_ac01_driver_removed_on_write_refused(self):
        """FS-0102 §11: the rule holds on a change too, not only at creation."""
        behavior = self._behavior(behavior="variable")
        with self.assertRaisesRegex(ValidationError, re.escape(M_DRIVER)), self.env.cr.savepoint():
            behavior.with_user(self.manager).write({"driver_id": False})

    # ---- AC-10 / US-05 ---------------------------------------------------------------------------------------------

    def test_ac10_step_without_width_refused(self):
        """FS-0102 §7.2 / §11: a step cost without step width (or cost per step) is refused."""
        with self.assertRaisesRegex(ValidationError, re.escape(M_STEP)), self.env.cr.savepoint():
            self._behavior(behavior="step", step_width=0.0, step_cost=3000.0)
        with self.assertRaisesRegex(ValidationError, re.escape(M_STEP)), self.env.cr.savepoint():
            self._behavior(behavior="step", step_width=20.0, step_cost=-1.0)

    def test_ac10_step_cost_by_steps(self):
        """FS-0102 AC-10: width 20 heads, 3,000.00 per step: 40 -> 6,000.00, 41 -> 9,000.00, 45 -> 9,000.00."""
        behavior = self._behavior(behavior="step", step_width=20.0, step_cost=3000.0)
        self.assertEqual(
            [behavior._cmc_step_cost(qty) for qty in (40.0, 41.0, 45.0)], [6000.0, 9000.0, 9000.0],
        )

    def test_ac10_step_becomes_fixed_on_the_line(self):
        """AD-208: the analytic line has no step value; a step cost is fixed inside its step."""
        behavior = self._behavior(behavior="step", step_width=20.0, step_cost=3000.0)
        self.assertEqual(behavior._cmc_line_behavior(), "fixed")
        self.assertEqual(self._behavior(element_id=self.rent.id, behavior="variable")._cmc_line_behavior(), "variable")

    # ---- validity, exceptions per centre (US-06, AD-208) -----------------------------------------------------------

    def test_dates_ordered(self):
        """FS-0102 §5.1: valid from / to."""
        with self.assertRaisesRegex(ValidationError, re.escape("The end date of the cost behavior cannot be before its start date.")), self.env.cr.savepoint():
            self._behavior(date_from=date(2026, 5, 1), date_to=date(2026, 4, 30))

    def test_overlap_on_same_nature_and_centre_refused(self):
        """AD-208: one behaviour per nature (x centre) at a date, else the engine could not choose."""
        self._behavior(date_to=date(2026, 10, 31))
        with self.assertRaisesRegex(
            ValidationError, re.escape("Energia elettrica already has a cost behavior for all centers in this period."),
        ), self.env.cr.savepoint():
            self._behavior(behavior="fixed", driver_id=False, date_from=date(2026, 10, 1))
        self._behavior(behavior="fixed", driver_id=False, date_from=date(2026, 11, 1))
        self._behavior(behavior="fixed", driver_id=False, center_id=self.sg.id)
        with self.assertRaisesRegex(ValidationError, re.escape("Energia elettrica already has a cost behavior for SG in this period.")), self.env.cr.savepoint():
            self._behavior(behavior="variable", center_id=self.sg.id, date_from=date(2026, 3, 1))

    def test_lookup_centre_specific_first_then_generic_at_date(self):
        """AD-208: SG has its own exception; MON reads the generic behaviour; the date picks the valid one."""
        generic_old = self._behavior(behavior="variable", date_to=date(2026, 10, 31))
        generic_new = self._behavior(behavior="fixed", driver_id=False, date_from=date(2026, 11, 1))
        sg_only = self._behavior(behavior="fixed", driver_id=False, center_id=self.sg.id)
        oct_day, nov_day = date(2026, 10, 15), date(2026, 11, 15)
        keys = [(self.energy.id, self.sg.id, oct_day), (self.energy.id, self.mon_e3.id, oct_day),
                (self.energy.id, self.mon_e3.id, nov_day), (self.rent.id, self.mon_e3.id, oct_day)]
        found = self.env["cmc.cost.behavior"]._cmc_behaviors_for(self.company, keys)
        self.assertEqual(found[keys[0]], sg_only)
        self.assertEqual(found[keys[1]], generic_old)
        self.assertEqual(found[keys[2]], generic_new)
        self.assertFalse(found[keys[3]], "a nature without behaviour finds nothing")

    def test_lookup_query_count_independent_of_keys(self):
        """AD-208 NFR: the engine asks the behaviour of every line of a batch; 60 keys cost what 2 cost."""
        self._behavior()
        Behavior = self.env["cmc.cost.behavior"]
        centers = self.env["account.analytic.account"].create([
            {"name": "E3 vol %s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(30)
        ])
        small = [(self.energy.id, self.sg.id, date(2026, 10, 15)), (self.rent.id, self.sg.id, date(2026, 10, 15))]
        big = [(element.id, center.id, date(2026, 10, 15)) for center in centers for element in (self.energy, self.rent)]
        budget = self._count_queries(lambda: Behavior._cmc_behaviors_for(self.company, small))
        with self.assertQueryCount(budget):
            Behavior._cmc_behaviors_for(self.company, big)

    def test_function_of_semi_variable_behaviour(self):
        """FS-0102 §5.1: «Funzione di costo approvata» is the approved function of the nature x centre valid today."""
        behavior = self._behavior(center_id=self.sg.id)
        self.assertFalse(behavior.function_id)
        function = self._manual_function(4000.0, 10.0, 600.0, 1000.0, D2025)
        function.with_user(self.manager).action_approve()
        behavior.invalidate_recordset()
        self.assertEqual(behavior.function_id, function)

    # ---- rights (spec §3) ------------------------------------------------------------------------------------------

    def test_rights_controller_declares_analyst_reads_outsider_nothing(self):
        """FS-0102 §3: the Controller declares behaviours, the Analyst reads them, a user outside CdG has no access."""
        behavior = self._behavior()
        self.assertEqual(behavior.with_user(self.analyst).behavior, "semi_variable")
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self._behavior(user=self.analyst, element_id=self.rent.id, behavior="fixed", driver_id=False)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            behavior.with_user(self.analyst).write({"note": "Fisso entro l'anno"})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            behavior.with_user(self.outsider).read(["behavior"])

    def test_company_isolation(self):
        """AD-208 NFR / DL-003: a behaviour of another company is not visible to this company's Controller."""
        other = self.env["res.company"].create({"name": "E3 Beh other"})
        nature = self.env["cmc.cost.element"].create({"name": "E3 other energy", "code": "E3BEHOTH", "company_id": other.id})
        foreign = self.env["cmc.cost.behavior"].create({
            "company_id": other.id, "element_id": nature.id, "behavior": "fixed", "date_from": D2025,
        })
        self.assertFalse(self.env["cmc.cost.behavior"].with_user(self.manager).search([("id", "=", foreign.id)]))
