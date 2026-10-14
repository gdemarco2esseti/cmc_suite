"""C1 fix delivery (pre-course anomalies) - cmc_tdabc.

Sources: video-guide/cmc/corso/ADR_fix.md (M131-M140, AD-127) and DISPATCH_fix.md §1 (K5, K13) / §3 C1.

CONTRACT (for the C1 model-dev)
- Warnings go to the existing ``cmc.tdabc.run.scenario_warning`` and name the activity concerned:
  - M131: an activity with volume in the run but no actual hours, while the timesheet scenario exists;
  - M136: tagged lines whose ``product_uom_id`` is not a time unit (not counted as time);
  - M138: a derived-volume line with no matching analytic line (the typed volume is kept);
  - M140: actual hours of the activity on cost objects (partner / product) that are not in the run ("unassigned").
- M136: actual time = lines in a time UoM converted to minutes (hour -> x 60); a line WITHOUT UoM keeps the
  timesheet convention (hours), so the existing tests stay valid.
- M140: a tagged line carrying a partner/product counts only when that object is a cost object of the run; a
  line without any object keeps counting for the activity (existing behaviour).
- M138: derived volume with no matching line -> the typed ``volume`` is used.
- M134 / K5: the resource ``cost`` and ``theoretical_time`` are MONTHLY: a run of N months (``month_range`` of
  its dates; undated = 1) absorbs at the same rate and has N x cost and N x practical capacity in the capacity rows.
- M135: ``util_factor`` <= 100. M139: ``cmc.tdabc.activity.code`` unique per company.
- M132: changing a characteristic type to ``bool`` re-checks its existing values (0/1 only).
- M133 / K13: ``cmc.tdabc.term`` and ``cmc.tdabc.char.value`` are read-only for ``group_cmc_user``.
"""

from datetime import date

import psycopg2

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

TOLERANCE = 5


@tagged("post_install", "-at_install")
class TestFixCourseC1Tdabc(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Char = cls.env["cmc.tdabc.characteristic"]
        cls.Res = cls.env["cmc.tdabc.resource"]
        cls.Act = cls.env["cmc.tdabc.activity"]
        cls.Run = cls.env["cmc.tdabc.run"]
        cls.AL = cls.env["account.analytic.line"]
        cls.p1 = cls.env["product.product"].create({"name": "C1 TD P1"})
        cls.cust = cls.env["res.partner"].create({"name": "C1 TD customer"})
        cls.other = cls.env["res.partner"].create({"name": "C1 TD other customer"})
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id")[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "C1 TD center", "plan_id": plan.id, "cmc_center_type": "final"})
        cls.res = cls.Res.create({"name": "C1 TD R", "cost": 1000.0, "theoretical_time": 2000.0, "util_factor": 100.0})
        cls.user = new_test_user(cls.env, login="c1_tdabc_user", groups="base.group_user,cmc_base.group_cmc_user")
        cls.manager = new_test_user(
            cls.env, login="c1_tdabc_manager", groups="base.group_user,cmc_base.group_cmc_user,cmc_base.group_cmc_manager")

    def _act(self, code, base_time=1.0, **vals):
        return self.Act.create({"name": "C1 %s" % code, "code": code, "resource_id": self.res.id, "base_time": base_time, **vals})

    def _hours(self, activity, hours, partner=None, uom=None, day=None):
        vals = {"name": "c1 act", "account_id": self.center.id, "unit_amount": hours, "cmc_tdabc_activity_id": activity.id}
        if partner:
            vals["partner_id"] = partner.id
        if uom:
            vals["product_uom_id"] = uom.id
        if day:
            vals["date"] = day
        return self.AL.create(vals)

    @staticmethod
    def _customer_line(activity, partner, volume, **vals):
        return (0, 0, {"activity_id": activity.id, "cost_object_type": "customer", "partner_id": partner.id, "volume": volume, **vals})

    def _assert_refused(self, create):
        """ValidationError (Python constraint) or IntegrityError (models.Constraint): either refuses the record.
        why not assertRaises((A, B)): Odoo's _assertRaises does issubclass(exception, AccessError) -> TypeError on a tuple."""
        try:
            with self.env.cr.savepoint():
                create()
                self.env.flush_all()
        except (ValidationError, psycopg2.IntegrityError):
            return
        self.fail("the record was accepted")

    @staticmethod
    def _scenario(run, scenario, activity=None):
        return run.result_ids.filtered(lambda r: r.scenario == scenario and (not activity or r.activity_id == activity))

    # ---- M131 ---------------------------------------------------------------

    def test_m131_activity_with_volume_but_no_hours_warns(self):
        # M131: B has volume but no actual hours: time 0 in the actual scenario must not pass in silence
        act_a, act_b = self._act("C1A"), self._act("C1B")
        self._hours(act_a, 10.0)
        run = self.Run.create({"name": "C1 M131", "line_ids": [
            self._customer_line(act_a, self.cust, 100), self._customer_line(act_b, self.cust, 50)]})
        run.action_compute()
        self.assertIn(act_b.name, run.scenario_warning or "")
        self.assertNotIn(act_a.name, run.scenario_warning or "")

    # ---- M132 ---------------------------------------------------------------

    def test_m132_type_change_to_flag_rechecks_values(self):
        # M132: a numeric 7.5 left on a characteristic turned into a flag would multiply the coefficient by 7.5
        char = self.Char.create({"code": "C1W", "name": "C1 weight", "ttype": "number"})
        self.cust.tdabc_char_value_ids = [(0, 0, {"characteristic_id": char.id, "value": 7.5})]
        with self.assertRaises(ValidationError):
            char.ttype = "bool"
            self.env.flush_all()

    def test_m132_type_change_to_flag_accepts_flag_values(self):
        # M132: values already 0/1 survive the type change
        char = self.Char.create({"code": "C1F", "name": "C1 flag", "ttype": "number"})
        self.cust.tdabc_char_value_ids = [(0, 0, {"characteristic_id": char.id, "value": 1.0})]
        char.ttype = "bool"
        self.assertEqual(char.ttype, "bool")

    # ---- M133 / K13 ---------------------------------------------------------

    def test_m133_user_cannot_write_terms(self):
        # M133 / K13: the CMC user reads the equations but cannot alter them via API/import
        char = self.Char.create({"code": "C1T", "name": "C1 term char", "ttype": "bool"})
        act = self._act("C1TERM", term_ids=[(0, 0, {"characteristic_id": char.id, "coefficient": 2.0})])
        term = act.term_ids
        self.assertEqual(term.with_user(self.user).coefficient, 2.0)
        with self.assertRaises(AccessError):
            term.with_user(self.user).write({"coefficient": 9.0})
        with self.assertRaises(AccessError):
            self.env["cmc.tdabc.term"].with_user(self.user).create({"activity_id": act.id, "characteristic_id": char.id})
        with self.assertRaises(AccessError):
            term.with_user(self.user).unlink()

    def test_m133_user_cannot_write_characteristic_values(self):
        # M133 / K13: the characteristic values feed the equations: read-only for the user too
        char = self.Char.create({"code": "C1V", "name": "C1 value char", "ttype": "bool"})
        value = self.env["cmc.tdabc.char.value"].create({"characteristic_id": char.id, "partner_id": self.cust.id, "value": 1.0})
        with self.assertRaises(AccessError):
            value.with_user(self.user).write({"value": 0.0})
        with self.assertRaises(AccessError):
            self.env["cmc.tdabc.char.value"].with_user(self.user).create(
                {"characteristic_id": char.id, "partner_id": self.other.id, "value": 1.0})

    def test_m133_manager_still_maintains_terms(self):
        # M133: the restriction is for the user only; the manager keeps full access
        char = self.Char.create({"code": "C1M", "name": "C1 manager char", "ttype": "bool"})
        act = self._act("C1MGR", term_ids=[(0, 0, {"characteristic_id": char.id, "coefficient": 2.0})])
        act.term_ids.with_user(self.manager).write({"coefficient": 3.0})
        self.assertEqual(act.term_ids.coefficient, 3.0)

    # ---- M134 / K5 ----------------------------------------------------------

    def test_m134_monthly_cost_times_run_months(self):
        # M134 / AD-127: cost 1000 and 2000 min are MONTHLY; a quarter absorbs at 0.5/min against 3000 and 6000 min
        act = self._act("C1Q")
        run = self.Run.create({
            "name": "C1 quarter", "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31),
            "line_ids": [self._customer_line(act, self.cust, 100)],
        })
        run.action_compute()
        absorbed = self._scenario(run, "manual")
        cap = run.capacity_result_ids.filtered(lambda c: c.scenario == "manual")
        self.assertAlmostEqual(absorbed.cost_absorbed, 50.0, places=2)
        self.assertAlmostEqual(cap.unused_cost, 2950.0, places=2)
        self.assertAlmostEqual(cap.unused_time, 5900.0, places=2)
        self.assertAlmostEqual(sum(run.result_ids.filtered(lambda r: r.scenario == "manual").mapped("cost_absorbed")) + cap.unused_cost,
                               3000.0, places=2)

    def test_m134_one_month_run_unchanged(self):
        # M134: a single month keeps the figures of the monthly resource
        act = self._act("C1MO")
        run = self.Run.create({
            "name": "C1 month", "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31),
            "line_ids": [self._customer_line(act, self.cust, 100)],
        })
        run.action_compute()
        cap = run.capacity_result_ids.filtered(lambda c: c.scenario == "manual")
        self.assertAlmostEqual(cap.unused_cost, 950.0, places=2)

    # ---- M135 ---------------------------------------------------------------

    @mute_logger("odoo.sql_db")
    def test_m135_util_factor_above_100_refused(self):
        # M135: practical capacity cannot exceed the theoretical one
        self._assert_refused(
            lambda: self.Res.create({"name": "C1 over", "cost": 1.0, "theoretical_time": 100.0, "util_factor": 101.0}))

    def test_m135_util_factor_100_accepted(self):
        # M135: 100 % is the upper bound, included
        res = self.Res.create({"name": "C1 full", "cost": 1.0, "theoretical_time": 100.0, "util_factor": 100.0})
        self.assertEqual(res.practical_capacity, 100.0)

    # ---- M136 ---------------------------------------------------------------

    def test_m136_only_time_lines_count_as_time(self):
        # M136: 2 h (hour UoM) count as 120 min; 5 pieces (unit UoM) are not time and are reported
        act = self._act("C1UOM")
        self._hours(act, 2.0, uom=self.env.ref("uom.product_uom_hour"))
        self._hours(act, 5.0, uom=self.env.ref("uom.product_uom_unit"))
        run = self.Run.create({"name": "C1 M136", "line_ids": [self._customer_line(act, self.cust, 120)]})
        run.action_compute()
        self.assertAlmostEqual(self._scenario(run, "timesheet").time_absorbed, 120.0, places=2)
        self.assertIn(act.name, run.scenario_warning or "")

    def test_m136_line_without_uom_stays_hours(self):
        # M136: timesheet convention kept for lines without a UoM (no warning)
        act = self._act("C1NOUOM")
        self._hours(act, 2.0)
        run = self.Run.create({"name": "C1 M136 no uom", "line_ids": [self._customer_line(act, self.cust, 120)]})
        run.action_compute()
        self.assertAlmostEqual(self._scenario(run, "timesheet").time_absorbed, 120.0, places=2)
        self.assertFalse(run.scenario_warning)

    # ---- M138 ---------------------------------------------------------------

    def test_m138_derived_volume_without_lines_keeps_typed_volume(self):
        # M138: no matching analytic line -> the typed volume 7 stays (2 min x 7 = 14) and a warning tells why
        act = self._act("C1DER", base_time=2.0)
        run = self.Run.create({"name": "C1 M138", "line_ids": [self._customer_line(act, self.cust, 7, volume_derived=True)]})
        run.action_compute()
        self.assertAlmostEqual(self._scenario(run, "manual").time_absorbed, 14.0, places=2)
        self.assertIn(act.name, run.scenario_warning or "")

    # ---- M139 ---------------------------------------------------------------

    @mute_logger("odoo.sql_db")
    def test_m139_activity_code_unique_per_company(self):
        # M139: two activities with the same code in one company make the equations ambiguous
        self._act("C1DUP")
        self._assert_refused(lambda: self._act("C1DUP"))

    def test_m139_same_code_in_another_company(self):
        # M139: uniqueness is per company
        company_b = self.env["res.company"].create({"name": "C1 TD company B"})
        res_b = self.Res.create({"name": "C1 R B", "cost": 1.0, "theoretical_time": 10.0, "util_factor": 100.0, "company_id": company_b.id})
        self._act("C1SAME")
        other = self.Act.create({"name": "C1 same B", "code": "C1SAME", "resource_id": res_b.id, "company_id": company_b.id})
        self.assertEqual(other.code, "C1SAME")

    # ---- M140 ---------------------------------------------------------------

    def test_m140_hours_limited_to_run_objects(self):
        # M140: 10 h on the run customer count; 30 h on a customer outside the run are unassigned, not spread
        act = self._act("C1OBJ")
        self._hours(act, 10.0, partner=self.cust)
        self._hours(act, 30.0, partner=self.other)
        run = self.Run.create({"name": "C1 M140", "line_ids": [self._customer_line(act, self.cust, 10)]})
        run.action_compute()
        self.assertAlmostEqual(self._scenario(run, "timesheet").time_absorbed, 600.0, places=2)
        self.assertIn(act.name, run.scenario_warning or "")

    # ---- access cost: actual hours stay grouped ------------------------------

    def _volume_run(self, n):
        company = self.env["res.company"].create({"name": "C1 TD volume %s" % n})
        res = self.Res.create({"name": "C1 vol R", "cost": 1000.0, "theoretical_time": 1e6, "util_factor": 100.0, "company_id": company.id})
        act = self.Act.create({"name": "C1 vol A", "code": "C1VOL", "resource_id": res.id, "base_time": 1.0, "company_id": company.id})
        partners = self.env["res.partner"].create([{"name": "C1 vol %s-%s" % (n, i)} for i in range(n)])
        hour = self.env.ref("uom.product_uom_hour")
        center = self.env["account.analytic.account"].create(
            {"name": "C1 vol center", "plan_id": self.center.plan_id.id, "cmc_center_type": "final", "company_id": company.id})
        self.AL.create([
            {"name": "c1 vol", "account_id": center.id, "unit_amount": 1.0, "cmc_tdabc_activity_id": act.id,
             "partner_id": p.id, "product_uom_id": hour.id, "company_id": company.id}
            for p in partners for _i in range(2)
        ])
        return self.Run.create({
            "name": "C1 TD volume %s" % n, "company_id": company.id,
            "line_ids": [self._customer_line(act, p, 5) for p in partners],
        })

    def test_m136_m140_query_count_independent_of_objects(self):
        # M136 / M140 / AD-114: the UoM and object filters stay in grouped reads: 30 customers cost as 3
        small = self._volume_run(3)
        big = self._volume_run(30)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.action_compute()
        self.env.flush_all()
        budget = self.cr.sql_log_count - start + TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        self.assertEqual(len(self._scenario(big, "timesheet")), 30)
