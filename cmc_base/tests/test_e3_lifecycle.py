"""Lot E3 - FS-0102 US-04 / US-06: approval, validity, superseding, and what the runs read (AD-208).

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §3 (approve, lock, selection, split, cost at Q).
Numbers: FS-0102 §7.1 / §8. FC-2025-003 = manual K 4,000.00 v 10.0000 range 600-1,000 from 01/01/2025;
FC-2026-007 = OLS estimate K 4,111.21 v 9.643308 range 560-1,100 from 01/11/2026.
At 900 h: 4,111.21 + 9.643308 x 900 = 12,790.19; at 1,300 h: 16,647.51; with FC-2025-003 at 900 h: 13,000.00.
"""

import re
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import format_date

from .e3_common import NOV26, NOV26_DAY, OCT26_DAY, E3Mixin

D2025 = date(2025, 1, 1)
NEG_MONTHS = [date(2025, m, 1) for m in range(1, 7)]
NEG_HOURS = [100, 200, 300, 400, 500, 600]
NEG_COSTS = [5000 - 2.1 * q for q in NEG_HOURS]  # v = -2.10 exactly


@tagged("post_install", "-at_install")
class TestE3Lifecycle(E3Mixin, TransactionCase):
    """FS-0102 §7.1 steps 3-5: Proposed -> Approved (Controller) -> the previous one Superseded; runs read by date."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e3_setup("Life")
        cls.Function = cls.env["cmc.cost.function"]

    def _old(self):
        """FC-2025-003, approved by the Controller."""
        fn = self._manual_function(4000.0, 10.0, 600.0, 1000.0, D2025, name="FC-2025-003")
        fn.with_user(self.manager).action_approve()
        return fn

    def _new(self, approve=True):
        """FC-2026-007: estimated by the Analyst from Nov-25..Oct-26, valid from 01/11/2026."""
        fn = self._function(name="FC-2026-007", valid_from=NOV26)
        fn.with_user(self.analyst).action_estimate()
        if approve:
            fn.with_user(self.manager).action_approve()
        return fn

    def _cost_at(self, quantity, day):
        return self.Function._cmc_cost_at(self.company, self.energy, self.sg, quantity, day)

    def _out_of_range(self, fn, quantity, low="560", high="1,100"):
        return (
            "Energia elettrica — SG: %s machine hours are outside the relevant range %s-%s of the cost function %s: "
            "the result is not reliable." % (quantity, low, high, fn.number)
        )

    # ---- approval (spec §3, §7.1 step 4) ---------------------------------------------------------------------------

    def test_controller_approves(self):
        """FS-0102 §3 / §5.2: the Controller approves; who and when are recorded."""
        fn = self._new()
        self.assertRecordValues(fn, [{"state": "approved", "approved_by_id": self.manager.id, "valid_from": NOV26}])
        self.assertTrue(fn.approved_on)

    def test_analyst_cannot_approve(self):
        """FS-0102 §3: the Analyst proposes, never approves her own proposal."""
        fn = self._new(approve=False)
        with self.assertRaisesRegex(AccessError, re.escape("Only the Controller can approve a cost function.")), self.env.cr.savepoint():
            fn.with_user(self.analyst).action_approve()
        self.assertEqual(fn.state, "draft")

    def test_only_proposed_can_be_approved(self):
        """FS-0102 §5.2: an approved function is not approved twice."""
        fn = self._new()
        with self.assertRaisesRegex(UserError, re.escape("Only a proposed cost function can be approved.")), self.env.cr.savepoint():
            fn.with_user(self.manager).action_approve()

    def test_ac12_negative_rate_not_approvable(self):
        """FS-0102 AC-12: an estimate with v = -2.10 cannot be approved; the proposal stays."""
        nature = self.env["cmc.cost.element"].create({"name": "Manutenzioni", "code": "E3LIFNEG", "company_id": self.company.id})
        driver = self.env["cmc.cost.driver"].create({"name": "pieces", "code": "E3LIFPCS", "company_id": self.company.id})
        self._e3_history(self.sg, nature, driver, zip(NEG_MONTHS, NEG_HOURS, NEG_COSTS, strict=True))
        fn = self._function(element_id=nature.id, driver_id=driver.id, date_from=NEG_MONTHS[0], date_to=date(2025, 6, 30))
        fn.with_user(self.analyst).action_estimate()
        self.assertAlmostEqual(fn.variable_rate, -2.10, places=4)
        msg = "The estimate gives a negative variable cost (-2.10 per unit): the driver is not plausible for this cost."
        with self.assertRaisesRegex(UserError, re.escape(msg)), self.env.cr.savepoint():
            fn.with_user(self.manager).action_approve()
        self.assertEqual(fn.state, "draft")

    # ---- AC-11 / US-06 ---------------------------------------------------------------------------------------------

    def test_ac11_previous_superseded_day_before(self):
        """FS-0102 AC-11: approving FC-2026-007 from 01/11/2026 supersedes FC-2025-003, valid until 31/10/2026."""
        old = self._old()
        new = self._new()
        self.assertRecordValues(old | new, [
            {"state": "superseded", "valid_from": D2025, "valid_to": date(2026, 10, 31)},
            {"state": "approved", "valid_from": NOV26, "valid_to": False},
        ])

    def test_ac11_runs_read_the_function_of_their_date(self):
        """FS-0102 AC-11 / §8.3: October 2026 still uses K 4,000 v 10, November uses K 4,111.21 v 9.6433."""
        old = self._old()
        new = self._new()
        october, november = self._cost_at(900.0, OCT26_DAY), self._cost_at(900.0, NOV26_DAY)
        self.assertEqual(october["function"], old)
        self.assertAlmostEqual(october["amount"], 13000.0, places=2)
        self.assertEqual(november["function"], new)
        self.assertAlmostEqual(november["amount"], 12790.19, delta=0.006)

    def test_ac11_one_approved_per_nature_and_centre(self):
        """FS-0102 §11: a new function must start after the approved one it replaces."""
        old = self._old()
        rival = self._manual_function(4100.0, 9.0, 600.0, 1000.0, date(2024, 6, 1), name="rival")
        msg = "%s must start after %s, valid from %s." % (rival.number, old.number, format_date(self.env, D2025))
        with self.assertRaisesRegex(UserError, re.escape(msg)), self.env.cr.savepoint():
            rival.with_user(self.manager).action_approve()
        self.assertEqual(old.state, "approved")

    def test_approved_function_is_locked(self):
        """FS-0102 US-06: a new function is valid from a date without changing the previous one."""
        fn = self._old()
        msg = "%s is approved: propose a new cost function instead of changing it." % fn.number
        for vals in ({"fixed_amount": 4500.0}, {"variable_rate": 11.0}, {"range_max": 900.0}, {"valid_from": date(2025, 6, 1)}):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, re.escape(msg)), self.env.cr.savepoint():
                fn.with_user(self.manager).write(vals)

    # ---- AC-08 / AC-09 / US-04 -------------------------------------------------------------------------------------

    def test_ac08_inside_range_no_warning(self):
        """FS-0102 AC-08: FC-2026-007 at 900 h -> 12,790.19, no warning."""
        self._new()
        result = self._cost_at(900.0, NOV26_DAY)
        self.assertAlmostEqual(result["amount"], 12790.19, delta=0.006)
        self.assertFalse(result["warning"])

    def test_ac09_outside_range_warns(self):
        """FS-0102 AC-09: at 1,300 h the cost is computed (16,647.51) and the warning names nature, centre, range, number."""
        fn = self._new()
        result = self._cost_at(1300.0, NOV26_DAY)
        self.assertAlmostEqual(result["amount"], 16647.51, delta=0.006)
        self.assertEqual(result["warning"], self._out_of_range(fn, "1,300"))

    def test_no_approved_function(self):
        """AD-208: a Proposed function feeds nothing; asking a cost says so."""
        self._new(approve=False)
        msg = "No approved cost function of Energia elettrica for SG on %s." % format_date(self.env, NOV26_DAY)
        with self.assertRaisesRegex(UserError, re.escape(msg)), self.env.cr.savepoint():
            self._cost_at(900.0, NOV26_DAY)

    # ---- split and declared assumptions (FS-0105, §8.3) ------------------------------------------------------------

    def test_split_only_approved_and_valid(self):
        """AD-208: only approved and valid functions split; a Proposed one leaves the cost fixed with the warning."""
        self._new(approve=False)
        self._engine_measure(NOV26, 900.0)
        split = self.Function._cmc_split_semi_variable([(self.sg, self.energy, NOV26, 12000.0)], self.company)
        part = split["split"][(self.sg.id, self.energy.id, NOV26)]
        self.assertEqual((part["fixed"], part["variable"]), (12000.0, 0.0))
        self.assertIn("Servizi generali", split["warning"])
        self.assertFalse(split["functions"])

    def test_split_by_month_and_assumptions(self):
        """FS-0102 §8.3 / AC-09: each run records number and range of the functions used, and the out-of-range months."""
        old = self._old()
        new = self._new()
        # October 2026 keeps its history measure (1,020 h, above the 1,000 of FC-2025-003); November gets 1,300 h
        self._engine_measure(NOV26, 1300.0)
        split = self.Function._cmc_split_semi_variable(
            [(self.sg, self.energy, date(2026, 10, 1), 14000.0), (self.sg, self.energy, NOV26, 16000.0)], self.company,
        )
        self.assertAlmostEqual(split["split"][(self.sg.id, self.energy.id, date(2026, 10, 1))]["variable"], 10200.0, places=2)
        self.assertAlmostEqual(split["split"][(self.sg.id, self.energy.id, NOV26)]["variable"], 12536.30, delta=0.01)
        self.assertEqual(split["functions"], old | new)
        self.assertIn(
            "Cost function %s (Energia elettrica — SG): K 4,111.21, v 9.6433, range 560-1,100" % new.number, split["assumptions"],
        )
        self.assertIn(
            "Cost function %s (Energia elettrica — SG): K 4,000.00, v 10.0000, range 600-1,000" % old.number, split["assumptions"],
        )
        self.assertIn(self._out_of_range(new, "1,300"), split["assumptions"])
        self.assertIn(self._out_of_range(old, "1,020", "600", "1,000"), split["assumptions"])
        self.assertEqual(len(split["assumptions"]), 4)

    def test_split_query_count_independent_of_rows(self):
        """AD-208 NFR: picking the function by month stays one function search and one measure read."""
        self._old()
        self._new()
        months = [date(2027, m, 1) for m in range(1, 13)]  # after the history: no measure yet
        for month in months:
            self._engine_measure(month, 900.0)
        small = [(self.sg, self.energy, months[0], 13000.0)]
        big = [(self.sg, self.energy, month, 13000.0) for month in months]
        budget = self._count_queries(lambda: self.Function._cmc_split_semi_variable(small, self.company))
        with self.assertQueryCount(budget + 1):
            self.Function._cmc_split_semi_variable(big, self.company)

    def _engine_measure(self, month, quantity):
        return self.env["cmc.measure.quantity"].create({
            "driver_id": self.mh.id, "center_id": self.sg.id, "company_id": self.company.id, "date": month, "quantity": quantity,
        })

    # ---- DL-210 RN-104 / RN-106 ------------------------------------------------------------------------------------

    def test_rn104_analyst_cannot_cut_the_feeding(self):
        """RN-104: the end date of an approved function is written by the approval only."""
        fn = self._old()
        with self.assertRaisesRegex(AccessError, "set by the system only"), self.env.cr.savepoint():
            fn.with_user(self.analyst).write({"valid_to": date(2025, 2, 1)})
        self.assertFalse(fn.valid_to)

    def test_rn104_only_a_proposal_is_deleted(self):
        """RN-104: an approved or superseded function is history, a proposal can go."""
        old = self._old()
        new = self._new()
        for fn in (old, new):
            with self.assertRaisesRegex(UserError, "propose a new cost function"), self.env.cr.savepoint():
                fn.with_user(self.manager).unlink()
        draft = self._function(name="draft")
        draft.with_user(self.manager).unlink()
        self.assertFalse(draft.exists())

    def test_rn106_approval_starts_in_an_open_month(self):
        """RN-106: a validity inside a closed month would change what the live readers show of it."""
        self._f201_close(date(2026, 10, 1))
        fn = self._manual_function(1.0, 1.0, 1.0, 2.0, OCT26_DAY)
        with self.assertRaisesRegex(UserError, "closed"), self.env.cr.savepoint():
            fn.with_user(self.manager).action_approve()
        self.assertEqual(fn.state, "draft")
