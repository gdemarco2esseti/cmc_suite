"""C2 - pre-course fixes of ``cmc_abb`` (ADR_fix F03, F12, F13, F14, M11, M12, M13, M14, M17, M18, M20).

CONTRACT (for the model-dev / view-dev of lane C2; names fixed here)
- F12 (variance, ``_cmc_actual_demand``): the actual facts of a driver shared by several activities of the ABB
  run are split among them in proportion to their BUDGET demand (``cmc.abb.activity.result.demand_qty``, i.e.
  after the driver overrides): Σ over the activities = the facts, never counted once per activity. Facts are
  read on the variance company ``child_of`` (a child company's facts count).
- F13 (engine, K6): before publishing, the run calls ``cmc.rate._cmc_publish_conflicts(target, rows)``, keeps
  the conflicts with ``not rate.abb_run_id`` (hand-typed) and lists them in the new run output
  ``cmc.abb.run.compute_warning`` (Text, readonly, copy False, declared in ``_cmc_output_fields``; the list
  names the holder, e.g. the resource name), then ``_cmc_publish(..., replace=True)``. Compute succeeds.
- F14: ``cmc.abb.variance.run`` refuses an ``abb_run_id`` that is a what-if (``baseline_run_id`` set):
  UserError/ValidationError at create or at Compute; the field domain filters ``baseline_run_id``.
  The what-if form ``cmc_abb.view_cmc_abb_whatif_form`` (orchestrator decision, overrides the ADR "no New"):
  "New" from the what-if menu must save, so ``source_version_id`` and ``output_measure_id`` are in the form
  and editable in draft; the form shows the result tabs ``activity_result_ids`` (Demand), ``object_result_ids``
  (Objects), ``capacity_state_ids`` (States), ``warning_ids`` (Warnings).
- F03 (ACL 1110): group_cmc_user cannot unlink ``cmc.abb.run`` nor ``cmc.abb.variance.run`` (AccessError);
  a manager cannot unlink a computed run (UserError from the mixin), can unlink a draft one.
- M11: a planned cost object without bill lines -> ``cmc.abb.warning`` row ``warning_type = "no_bill"``
  (new selection value) with ``cost_object_id``; NO prospective rate is published for that object.
- M12: ``_cmc_idle_trend(...)[i]["unused_cost"]`` = Σ ``budgeted_unused_cost`` of the month's lines;
  ``unused_percent`` = that / Σ ``budget_cost`` x 100.
- M13: actions ``cmc_abb.action_cmc_abb_bottleneck`` and ``cmc_abb.action_cmc_abb_capacity_state`` show only
  results of official runs (``run_id.baseline_run_id = False``) and group by ``run_id`` by default (context
  ``group_by`` or an active ``search_default_*`` filter whose context groups by ``run_id``); a search view
  exists for ``cmc.abb.activity.result``.
- M14: a flexible resource with non-productive time: ``unused_qty`` = the non-productive quantity and
  ``unused_cost`` = ``unused_qty`` x ``rate``.
- M17: help of ``cmc.abb.activity.result.capacity_qty`` = the MAXIMUM driver quantity the activity can supply
  given the use of the OTHER activities (not "still supply").
- M18: an activity with demand and no calibrated quantity is "new": Boolean ``is_new`` (stored) on
  ``cmc.abb.warning`` and on ``cmc.abb.activity.result``; the volume warning row carries ``is_new = True``.
- M20: Compute with a target version holding NON-ABB budget lines (``abb_run_id`` False) on the same center x
  budget element of a resource the run budgets -> UserError, nothing written. Other centre x element: allowed.
  Access cost: one grouped/bounded read, independent of the number of hand-typed lines of the version.
- M15 (needs C4 ``_cmc_budget_add(..., weights={month: w})``): the engine passes as weights the planned
  monthly demand of each resource driver (seasonal volumes); variable lines follow it, fixed lines stay 1/12.
"""

from datetime import date

from lxml import etree

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .common import Y27_FROM, Y27_TO, AbbCase

TOLERANCE = 5


@tagged("post_install", "-at_install")
class TestFixCourseC2(AbbCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        a = cls.company_a
        cls.user_a = new_test_user(
            cls.env, login="c2_user_a", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=a.id, company_ids=[(6, 0, a.ids)],
        )
        # F12: a second activity measured in machine hours (shared driver with MACH)
        cls.mach2 = cls._activity(cls.env_a, "Run machines line 2", "C2MACH2", cls.mhours)

    def _as(self, user):
        return self.env(user=user, context=dict(self.env.context, allowed_company_ids=self.company_a.ids))

    def _variance(self, abb, env=None, date_from=Y27_FROM, date_to=Y27_TO):
        run = (env or self.env_a)["cmc.abb.variance.run"].create({
            "name": "C2 variance", "company_id": self.company_a.id, "abb_run_id": abb.id,
            "date_from": date_from, "date_to": date_to,
        })
        run.action_compute()
        return run

    @staticmethod
    def _vline(run, resource):
        return run.line_ids.filtered(lambda ln: ln.resource_id == resource)

    # ---- F12: shared activity driver --------------------------------------------------

    def _shared_driver_abb(self, overrides=()):
        # MACH 1,400 h (P1 1,200 x 0.5 + P2 800 x 1.0) on the machines; MACH2 600 h (P2 800 x 0.75) on technicians
        bill = [
            {"cost_object_id": self.obj_p1.id, "activity_id": self.mach.id, "qty_per_unit": 0.5},
            {"cost_object_id": self.obj_p2.id, "activity_id": self.mach.id, "qty_per_unit": 1.0},
            {"cost_object_id": self.obj_p2.id, "activity_id": self.mach2.id, "qty_per_unit": 0.75},
        ]
        usage = [
            {"activity_id": self.mach.id, "resource_id": self.machr.id, "usage_per_unit": 1},
            {"activity_id": self.mach2.id, "resource_id": self.tech.id, "usage_per_unit": 1},
        ]
        return self._abb_run(bill=bill, usage=usage, overrides=overrides, target_version_id=False, calibration_run_id=False)

    def test_f12_shared_driver_facts_split_by_budget_demand(self):
        # F12: 1,000 actual machine hours are 1,000, not 1,000 per activity: MACH 1,400/2,000, MACH2 600/2,000
        abb = self._shared_driver_abb()
        self._fact(self.env_a, self.mhours, 1000, cost_object=self.obj_p1)
        run = self._variance(abb)
        self.assertAlmostEqual(self._vline(run, self.machr).actual_demand_qty, 700.0, places=4)
        self.assertAlmostEqual(self._vline(run, self.tech).actual_demand_qty, 300.0, places=4)
        self.assertAlmostEqual(sum(run.line_ids.mapped("actual_demand_qty")), 1000.0, places=4)

    def test_f12_shared_driver_split_uses_the_driver_override(self):
        # F12: a planned driver override is the budget demand of the activity, so it weighs the split (1,400 : 1,000)
        abb = self._shared_driver_abb(overrides=[{"activity_id": self.mach2.id, "quantity": 1000}])
        self._fact(self.env_a, self.mhours, 1200, cost_object=self.obj_p1)
        run = self._variance(abb)
        self.assertAlmostEqual(self._vline(run, self.machr).actual_demand_qty, 700.0, places=4)  # 1,200 x 1,400 / 2,400
        self.assertAlmostEqual(self._vline(run, self.tech).actual_demand_qty, 500.0, places=4)  # 1,200 x 1,000 / 2,400

    def test_f12_child_company_facts_count(self):
        # F12: the variance company is read child_of: a branch's machine hours are part of the actual activity
        child = self.env["res.company"].create({"name": "CMC C2 A branch", "parent_id": self.company_a.id})
        abb = self._shared_driver_abb()
        self._fact(self.env_a, self.mhours, 1000, cost_object=self.obj_p1)
        self.env["cmc.measure.quantity"].create({
            "driver_id": self.mhours.id, "date": date(2027, 6, 15), "company_id": child.id, "quantity": 1000.0,
        })
        run = self._variance(abb)
        self.assertAlmostEqual(sum(run.line_ids.mapped("actual_demand_qty")), 2000.0, places=4)
        self.assertAlmostEqual(self._vline(run, self.machr).actual_demand_qty, 1400.0, places=4)

    # ---- F13: hand-typed rate with the same key ------------------------------------------

    def test_f13_hand_typed_rate_replaced_and_listed(self):
        # F13 / K6: a planner's rate on the run key must not break Compute with a DB error: replaced and reported
        hand = self._as(self.manager_a)["cmc.rate"].create({
            "holder_model": "cmc.abc.resource", "holder_id": self.tech.id, "driver_id": self.lhours.id, "component": "total",
            "date": date(2027, 1, 1), "value": 99.0, "origin_model": "cmc.plan.version", "origin_id": self.bud27.id,
            "company_id": self.company_a.id,
        })
        run = self._abb_run(env=self._as(self.user_a))
        self.assertEqual(run.state, "done")
        self.assertFalse(hand.exists())
        new = self.env["cmc.rate"].search([
            ("origin_model", "=", "cmc.plan.version"), ("origin_id", "=", self.bud27.id), ("holder_model", "=", "cmc.abc.resource"),
            ("holder_id", "=", self.tech.id), ("component", "=", "total"), ("date", "=", date(2027, 1, 1)),
        ])
        self.assertEqual(len(new), 1)
        self.assertEqual(new.abb_run_id, run)
        self.assertAlmostEqual(new.value, 30.0, places=4)
        self.assertTrue(run.compute_warning)
        self.assertIn(self.tech.name, run.compute_warning)

    def test_f13_no_warning_without_hand_typed_conflict(self):
        # F13: the warning is about replaced manual rates only; a clean target says nothing
        run = self._abb_run()
        self.assertFalse(run.compute_warning)

    # ---- F14: variance never on a what-if; complete what-if form -------------------------

    def test_f14_variance_refuses_a_what_if(self):
        # F14: actuals are measured against the official budget, never against a scenario
        base = self._abb_run(env=self._as(self.user_a))
        whatif = base.action_what_if()
        whatif.action_compute()
        self.assertEqual(whatif.state, "done")
        with self.assertRaises(UserError):  # ValidationError is a UserError
            self._variance(whatif, env=self._as(self.user_a))
        self.assertIn("baseline_run_id", str(self.env["cmc.abb.variance.run"]._fields["abb_run_id"].domain))
        self.assertTrue(self._variance(base, env=self._as(self.user_a)).line_ids)  # control: the official one works

    def test_f14_what_if_form_new_saves(self):
        # F14: "New" in the what-if menu must let the user set the volume version and the output measure, and save
        base = self._abb_run()
        Run = self._as(self.user_a)["cmc.abb.run"].with_context(default_baseline_run_id=base.id)
        with Form(Run, view="cmc_abb.view_cmc_abb_whatif_form") as form:
            form.name = "C2 what-if from New"
            form.source_version_id = self.fc27
            form.output_measure_id = self.units
        whatif = form.record
        self.assertRecordValues(whatif, [{
            "state": "draft", "baseline_run_id": base.id, "source_version_id": self.fc27.id, "output_measure_id": self.units.id,
        }])

    def test_f14_what_if_form_shows_results(self):
        # F14: the scenario form shows demand, objects, capacity states and warnings like the budget form
        Run = self.env["cmc.abb.run"]
        arch = etree.fromstring(Run.get_view(self.env.ref("cmc_abb.view_cmc_abb_whatif_form").id, "form")["arch"])
        for fname in ("activity_result_ids", "object_result_ids", "capacity_state_ids", "warning_ids"):
            self.assertTrue(arch.xpath("//field[@name='%s']" % fname), fname)

    # ---- F03: ACL 1110 and no delete of a computed run ------------------------------------

    def test_f03_user_cannot_delete_runs(self):
        # F03: a CMC user creates and computes, but deleting a run is not part of the role (ACL 1110)
        draft = self._abb_run(compute=False, env=self._as(self.user_a))
        with self.assertRaises(AccessError):
            draft.unlink()
        base = self._abb_run(target_version_id=False)
        variance = self._as(self.user_a)["cmc.abb.variance.run"].create({
            "name": "C2 F03", "company_id": self.company_a.id, "abb_run_id": base.id, "date_from": Y27_FROM, "date_to": Y27_TO,
        })
        with self.assertRaises(AccessError):
            variance.unlink()

    def test_f03_manager_cannot_delete_a_computed_run(self):
        # F03: a computed run is reset before it is deleted, even by a manager
        run = self._abb_run(env=self._as(self.manager_a))
        with self.assertRaises(UserError):
            run.unlink()
        self.assertEqual(run.state, "done")
        draft = self._abb_run(compute=False, env=self._as(self.manager_a), target_version_id=False, name="C2 draft")
        draft.unlink()
        self.assertFalse(draft.exists())

    # ---- M11: planned object without bill ---------------------------------------------------

    def test_m11_object_without_bill_warns_and_publishes_no_zero_rate(self):
        # M11: P3 is planned but has no bill of activities: say it, do not publish a unit cost of 0
        version = self._version(self.env_a, "C2 FC27 P3", "forecast")
        for obj, qty in ((self.obj_p1, 1200), (self.obj_p2, 800), (self.obj_p3, 100)):
            self._fact(self.env_a, self.units, qty, cost_object=obj, day=date(2027, 2, 15), version=version)
        version.with_user(self.manager_a).action_approve()
        run = self._abb_run(source_version_id=version.id, calibration_run_id=False)
        self.assertRecordValues(run.warning_ids, [{"warning_type": "no_bill", "cost_object_id": self.obj_p3.id}])
        Rate = self.env["cmc.rate"]
        on_target = [("origin_model", "=", "cmc.plan.version"), ("origin_id", "=", self.bud27.id), ("holder_model", "=", "cmc.cost.object")]
        self.assertFalse(Rate.search(on_target + [("holder_id", "=", self.obj_p3.id)]))
        self.assertTrue(Rate.search(on_target + [("holder_id", "=", self.obj_p1.id)]))  # control

    # ---- M12: idle trend = budgeted unused ------------------------------------------------

    def test_m12_idle_trend_is_budgeted_unused(self):
        # M12: one definition of unused capacity over time, the one the graph shows (budgeted_unused_cost)
        abb = self._abb_run(target_version_id=False)
        self._fact(self.env_a, self.mhours, 100, cost_object=self.obj_p2, day=date(2027, 1, 15))
        jan = self._variance(abb, date_from=date(2027, 1, 1), date_to=date(2027, 1, 31))
        line = self._vline(jan, self.tech)
        self.assertAlmostEqual(line.budgeted_unused_cost, 3600.0, places=2)  # 8,000 - 1,760 / 12 x 30
        (row,) = self.env["cmc.abb.variance.run"]._cmc_idle_trend(self.tech, date(2027, 1, 1), date(2027, 12, 31))
        self.assertAlmostEqual(row["unused_cost"], line.budgeted_unused_cost, places=2)
        self.assertAlmostEqual(row["unused_percent"], 45.0, places=2)

    # ---- M13: default menus on official runs, grouped by run --------------------------------

    def _action(self, xmlid):
        action = self.env["ir.actions.actions"]._for_xml_id(xmlid)
        ev = {"uid": self.env.uid, "context": {}, "allowed_company_ids": self.company_a.ids}
        domain = action.get("domain") or []
        context = action.get("context") or {}
        return (
            action,
            safe_eval(domain, ev) if isinstance(domain, str) else domain,
            safe_eval(context, ev) if isinstance(context, str) else context,
        )

    def _groups_by_run(self, action, context):
        group_by = context.get("group_by")
        if group_by:
            return "run_id" in (group_by if isinstance(group_by, (list, tuple)) else [group_by])
        search_view = action.get("search_view_id")
        view_id = search_view[0] if isinstance(search_view, (list, tuple)) else search_view
        arch = etree.fromstring(self.env[action["res_model"]].get_view(view_id or None, "search")["arch"])
        for key, active in context.items():
            if not (key.startswith("search_default_") and active):
                continue
            for node in arch.xpath("//filter[@name='%s']" % key[len("search_default_"):]):
                if "run_id" in (node.get("context") or ""):
                    return True
        return False

    def test_m13_result_menus_show_official_runs_grouped_by_run(self):
        # M13: bottlenecks and capacity states of scenarios must not mix with the budget, nor runs with each other
        base = self._abb_run(target_version_id=False)
        whatif = base.action_what_if()
        whatif.action_compute()
        for xmlid in ("cmc_abb.action_cmc_abb_bottleneck", "cmc_abb.action_cmc_abb_capacity_state"):
            action, domain, context = self._action(xmlid)
            found = self.env[action["res_model"]].search(list(domain) + [("run_id", "in", (base | whatif).ids)])
            self.assertTrue(found, xmlid)
            self.assertEqual(found.run_id, base, xmlid)
            self.assertTrue(self._groups_by_run(action, context), xmlid)

    def test_m13_bottleneck_search_view(self):
        # M13: the Bottlenecks menu has its own search view (filters / group by run, activity, resource)
        self.assertTrue(self.env["ir.ui.view"].search_count([("model", "=", "cmc.abb.activity.result"), ("type", "=", "search")]))

    # ---- M14: flexible resource with non-productive time ----------------------------------

    def test_m14_flexible_nonproductive_time_is_unused_quantity(self):
        # M14: 1,000 kWh of standby are bought and not used: unused quantity and unused cost tell the same story
        run = self._abb_run(target_version_id=False, time_states=[{"resource_id": self.energy.id, "mode": "standby", "quantity": 1000}])
        energy = self._res(run, self.energy)
        self.assertRecordValues(energy, [{
            "spending_profile": "flexible", "demand_qty": 14000.0, "nonproductive_qty": 1000.0, "supply_qty": 15000.0,
            "unused_qty": 1000.0, "budgeted_cost": 3000.0, "assigned_cost": 2800.0, "unused_cost": 200.0,
        }])
        self.assertAlmostEqual(energy.unused_qty * energy.rate, energy.unused_cost, places=2)

    # ---- M17: help of the capacity quantity ------------------------------------------------

    def test_m17_capacity_help_is_maximum_given_other_activities(self):
        # M17: the value is the activity's total maximum capacity, not what is left of it
        help_text = (self.env["cmc.abb.activity.result"]._fields["capacity_qty"].help or "").lower()
        self.assertIn("maximum", help_text)
        self.assertIn("other activities", help_text)
        self.assertNotIn("still", help_text)

    # ---- M18: new activity ----------------------------------------------------------------

    def test_m18_new_activity_is_flagged_new_not_zero_percent(self):
        # M18: an activity the calibration never saw is "new", a 0 % deviation would read as "on plan"
        packs = self._driver(self.env_a, "C2PACKS", "transaction")
        pack = self._activity(self.env_a, "Pack orders", "C2PACK", packs)
        bill = self._bill() + [{"cost_object_id": self.obj_p1.id, "activity_id": pack.id, "qty_per_unit": 0.1}]
        usage = self._usage() + [{"activity_id": pack.id, "resource_id": self.tech.id, "usage_per_unit": 1}]
        run = self._abb_run(bill=bill, usage=usage, target_version_id=False)
        self.assertRecordValues(run.warning_ids, [{"warning_type": "volume", "activity_id": pack.id, "is_new": True}])
        self.assertRecordValues(self._act(run, pack), [{"is_new": True, "demand_qty": 120.0, "calibration_qty": 0.0}])
        self.assertRecordValues(self._act(run, self.mach), [{"is_new": False}])

    # ---- M20: manual and ABB budget on the same centre x element ----------------------------

    def _manual_line(self, element, center=None, version=None, day=date(2027, 1, 1)):
        return self.env_a["cmc.budget.line"].create({
            "version_id": (version or self.bud27).id, "kind": "cost", "center_id": (center or self.z).id,
            "element_id": element.id, "date": day, "figure": 100.0,
        })

    def test_m20_manual_budget_on_same_center_element_blocks_compute(self):
        # M20: technicians budgeted by hand on Z x salaries and again by the ABB would be counted twice
        self._manual_line(self.sal)
        run = self._abb_run(compute=False, env=self._as(self.user_a))
        with self.assertRaises(UserError):
            run.action_compute()
        self.assertEqual(run.state, "draft")
        self.assertFalse(self.env["cmc.budget.line"].search([("abb_run_id", "=", run.id)]))

    def test_m20_manual_budget_elsewhere_is_allowed(self):
        # M20: a hand-typed line on a centre x element the ABB does not budget is no double count
        manual = self._manual_line(self.trk)  # trucks are budgeted on L, not on Z
        run = self._abb_run(env=self._as(self.user_a))
        self.assertEqual(run.state, "done")
        self.assertTrue(manual.exists())

    def test_m20_check_cost_independent_of_manual_lines(self):
        # M20 / AD-114: the double-budget check reads the version grouped, whatever the number of hand-typed lines
        def prepared(n):
            target = self._version(self.env_a, "C2 BUD vol %s" % n, "budget")
            self.env_a["cmc.budget.line"].create([
                {"version_id": target.id, "kind": "cost", "center_id": self.z.id, "element_id": self.trk.id,
                 "date": date(2027, 1 + i % 12, 1), "figure": 10.0}
                for i in range(n)
            ])
            return self._abb_run(compute=False, target_version_id=target.id, name="C2 vol %s" % n)

        small, big = prepared(3), prepared(60)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.action_compute()
        self.env.flush_all()
        self.env.invalidate_all()
        budget = self.cr.sql_log_count - start + TOLERANCE
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        self.assertEqual(big.state, "done")

    # ---- M15: seasonal monthly split of the ABB budget (green after the C4 merge) -------------

    def test_m15_variable_budget_follows_seasonal_volumes(self):
        # M15: P1 600 Jan + 600 Jul, P2 800 Mar -> machine hours 300 / 800 / 300: energy 600 / 1,600 / 600, not 2,800 / 12
        run = self._abb_run()
        lines = self.env["cmc.budget.line"].search([("abb_run_id", "=", run.id)])
        energy = {}
        for line in lines.filtered(lambda ln: ln.element_id == self.ene):
            energy[line.date.month] = energy.get(line.date.month, 0.0) + line.figure
        self.assertTrue(all(ln.behavior == "variable" for ln in lines.filtered(lambda ln: ln.element_id == self.ene)))
        expected = {1: 600.0, 3: 1600.0, 7: 600.0}
        for month in range(1, 13):
            self.assertAlmostEqual(energy.get(month, 0.0), expected.get(month, 0.0), places=2, msg="energy month %s" % month)
        tech = {}
        for line in lines.filtered(lambda ln: ln.element_id == self.sal):
            tech[line.date.month] = tech.get(line.date.month, 0.0) + line.figure
        for month in range(1, 13):
            self.assertAlmostEqual(tech.get(month, 0.0), 8000.0, places=2, msg="technicians month %s" % month)  # fixed: 96,000 / 12
