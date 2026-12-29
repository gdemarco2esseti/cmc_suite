"""FS-0410 - activity-based management: reports by attribute, process view, what-if, ABM variance, action plan (US-05 / AC-10 is lot A5).

CONTRACT (names in ``CONTRACT`` and ``METHODS``; attributes and version names come from lot A1)
Reports, on a computed run. The judgements are frozen at compute next to VA_CLASS and COQ: a later change of the dictionary moves nothing.
- ``run._cmc_coq_split()``: + ``conformance_percent``, ``nonconformance_percent`` (on the cost of quality).
- ``cmc.abc.activity.cost``: + ``is_eliminable`` (VA3, VA4, NVA), ``importance_value_id``, ``performance_value_id``, ``improvement_value_id``,
  ``quadrant`` (resize: at least meets / not essential; leverage: at least meets / essential; outsource: below / not essential; improve: below /
  essential; critical + essential against necessary + deferrable; empty when a judgement is missing), ``potential_min``, ``potential_max``.
- ``run._cmc_value_added_split()`` -> {"VA1", "VA2", "VA3", "VA4", "unclassified", "eliminable", "total"}; the old classes have their own keys.
- ``cmc.attribute.value``: ``cmc_improvement_min`` / ``cmc_improvement_max`` (%), shipped on I1..I5: 0-5, 5-15, 15-25, 25-50, 50-100.
- ``run._cmc_inefficiency_case()`` -> [{"activity", "cost", "potential_min", "potential_max", "centers": {center id: amount}}], judged activities only.
- ``run.process_cost_ids`` -> ``cmc.abc.process.cost`` (result rows): ``process_id``, ``amount``; ``elapsed_median`` (working hours) and
  ``has_elapsed``, computed live from the hook ``run._cmc_process_elapsed()`` -> {process id: median}: {} here, ``cmc_tdabc`` extends it.
What-if, ``cmc.abm.simulation``: ``name``, ``company_id``, ``run_id`` (confirmed), ``line_ids``, ``state`` draft / done, ``result_ids``, ``warning``;
  ``action_compute()``. Changing a line or the run puts it back to draft. The run it starts from is never written, and cannot be reset under it.
- ``cmc.abm.simulation.line``: ``activity_id`` or ``cost_object_id``; ``intervention`` executions / time / capacity / eliminate; ``value`` = the new
  quantity, the new time per execution (``current_value`` = the present one, default 1), the new capacity; ``lost_revenue`` (eliminate);
  ``resource_action`` none (default) / reduce / redeploy / fill with ``resource_qty`` (reduce: capacity left; redeploy: capacity moved, to
  ``target_activity_id``; fill: extra volume).
- Rate = reference spending / practical capacity. Lines on one activity apply one after the other and make ONE result row.
- ``cmc.abm.simulation.result`` (per activity or cost object): ``capacity``, ``used_qty``, ``unused_qty``, ``rate``, ``used_cost``, ``unused_cost``,
  ``spending`` each with ``_before`` / ``_after``; ``redeployed_cost``; ``benefit``. The simulation has the totals of the amounts.
  spending = used + unused + redeployed, always; benefit = spending before - after.
- ``action_cmc_create_action()`` -> window action on a new ``cmc.abm.initiative`` with the defaults of the simulation.
ABM variance, ``cmc.abm.variance``: ``name``, ``company_id``, ``run_id``, ``reference_run_id``, ``threshold_pct`` (proposed from
  ``res.company.cmc_abm_variance_pct``, 15); ``action_compute()``. Actual = resources of the run; ABC cost = unit cost of the resource in the
  reference run x actual volume; without a reference: the part the run charges at its own rate (the variance is then the unused capacity).
- ``line_ids`` -> ``cmc.abm.variance.line`` (``center_id``, ``resource_id``) and ``center_line_ids`` -> ``cmc.abm.variance.center`` (``center_id``):
  ``actual_amount``, ``abc_amount``, ``variance_amount``, ``variance_percent`` (on the ABC cost), ``over_threshold`` (either sign), ``date`` (stored).
Action plan = ``cmc.abm.initiative`` + ``simulation_id``, ``state`` proposed / approved / in_progress / realized / abandoned, ``scope`` operational /
  strategic, ``strategic_lever`` prices / service_menu / substitution / redesign / process / policy / technology / elimination, ``cost_object_ids``,
  ``expected_benefit(_date)``, ``realized_benefit(_date)``, ``realized_evidence``, ``elimination_warning``, ``elimination_confirmed`` (DL-370).
  ``owner_id`` (existing) removes or redeploys the resources. The new rules hold when the baseline run has a model version (DL-366).
- ``action_cmc_approve()``: Controller; Direction too for the strategic ones; never the Analyst. ``action_cmc_start()``, ``action_cmc_abandon()``: also the
  owner, who as a Responsible reads his own actions only. The realized benefit is the Controller's; saved with its evidence it closes the action.
- ``cmc.abm.plan.summary`` (transient): ``company_id``, ``expected_benefit``, ``realized_benefit``, ``realization_percent``, ``action_count``, ``abandoned_count``.
"""

from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged
from odoo.tools import formatLang

from .a_abm_common import FEB, JAN, A8Case
from .abm_common import AbmCase

MSG_CONFIRMED = "Simulations start from a confirmed run."
MSG_LOST = "Lost revenue %(amount)s; spending unchanged until the resources are removed: the cost stays as unused capacity."
MSG_OWNER = "Indicate who removes or redeploys the resources."
MSG_EVIDENCE = "Attach the evidence of the benefit (spending or FTE)."
MSG_LAST_LEVER = "Elimination is the last lever: have you considered prices, substitution, redesign and processes?"
ITALIAN = {
    MSG_CONFIRMED: "Le simulazioni partono da un'elaborazione confermata.",
    MSG_LOST: "Ricavi persi %(amount)s; spesa invariata finché le risorse non si tolgono: il costo resta come capacità inutilizzata.",
    MSG_OWNER: "Indica chi toglie o rialloca le risorse.",
    MSG_EVIDENCE: "Allega l'evidenza del beneficio (spesa o FTE).",
    MSG_LAST_LEVER: "L'eliminazione è l'ultima leva: hai valutato prezzi, sostituzione, redesign e processi?",
}
BEFORE_AFTER = tuple("%s_%s" % (name, when) for name in ("used_cost", "unused_cost", "spending") for when in ("before", "after"))


@tagged("post_install", "-at_install")
class TestFs0410Reports(A8Case):
    CONTRACT = {
        "cmc.abc.activity.cost": (
            "is_eliminable", "importance_value_id", "performance_value_id", "improvement_value_id", "quadrant", "potential_min", "potential_max"),
        "cmc.attribute.value": ("cmc_improvement_min", "cmc_improvement_max"),
        "cmc.abc.run": ("process_cost_ids",),
        "cmc.abc.process.cost": ("run_id", "process_id", "amount", "elapsed_median", "has_elapsed"),
    }
    METHODS = {"cmc.abc.run": ("_cmc_value_added_split", "_cmc_inefficiency_case", "_cmc_process_elapsed")}

    def _quality_run(self):
        """Prevention 10,000 / appraisal 40,000 / internal failures 25,000 / external failures 15,000, value added 1, 2, 4, 3."""
        center = self._a_center("Quality")
        self.quality = [
            self._work(name, [(center, amount)], ("COQ", coq), ("VA_CLASS", va))
            for name, amount, coq, va in (
                ("Train the operators", 10000, "prevention", "VA1"), ("Inspect the pieces", 40000, "appraisal", "VA2"),
                ("Rework the pieces", 25000, "internal_failure", "VA4"), ("Handle the returns", 15000, "external_failure", "VA3"))
        ]
        return self._confirmed(self._run_vals(self.quality))

    def test_ac01_cost_of_quality(self):
        # FS-0410 AC-01: Direction reads 90,000 of quality cost: conformance 50,000 (55.6 %), non-conformance 40,000 (44.4 %)
        run = self._quality_run().with_user(self.direction)
        split = run._cmc_coq_split()
        self._money(split, {
            "prevention": 10000, "appraisal": 40000, "internal_failure": 25000, "external_failure": 15000,
            "conformance": 50000, "nonconformance": 40000, "coq_total": 90000,
        })
        self.assertAlmostEqual(split["conformance_percent"], 55.6, places=1)
        seen = self.env["cmc.abc.activity.cost"].with_user(self.direction)._read_group(
            [("run_id", "=", run.id), ("coq_side", "!=", False)], ["coq_side"], ["resource_cost:sum"])
        self.assertEqual({side: round(cost, 2) for side, cost in seen}, {"conformance": 50000.0, "nonconformance": 40000.0})
        self.assertRecordValues(run, [{"coq_total": 90000.0, "coq_conformance": 50000.0, "coq_nonconformance": 40000.0}])
        self.assertAlmostEqual(run.coq_conformance_percent, 55.6, places=1)
        self.assertAlmostEqual(split["nonconformance_percent"], 44.4, places=1)

    def test_ac01_no_quality_activity(self):
        # FS-0410 AC-01: a run without quality activities has no percentages, and no division by zero
        split = self._confirmed(self._run_vals([self._work("Assemble", [(self.press, 100)])]))._cmc_coq_split()
        self.assertEqual((split["conformance_percent"], split["nonconformance_percent"]), (0.0, 0.0))

    def test_ac02_value_added(self):
        # FS-0410 AC-02: 10,000 / 40,000 / 15,000 / 25,000; classes 3 and 4 add up to 40,000 and stand out
        run = self._quality_run().with_user(self.controller)
        self._money(run._cmc_value_added_split(), {
            "VA1": 10000, "VA2": 40000, "VA3": 15000, "VA4": 25000, "unclassified": 0, "eliminable": 40000, "total": 90000})
        marked = run.activity_cost_ids.filtered("is_eliminable").activity_id
        self.assertEqual(marked, self.quality[2][0] | self.quality[3][0])

    def test_unclassified_closes_every_split(self):
        # FS-0410 par. 7.3 and 8.6: an activity without attribute is "not classified" with its amount: the classes add up to the run
        works = [self._work("Pack", [(self.press, 700)], ("VA_CLASS", "VA1"), ("COQ", "appraisal")), self._work("Move", [(self.press, 300)])]
        run = self._confirmed(self._run_vals(works))
        value, quality = run._cmc_value_added_split(), run._cmc_coq_split()
        self._money(value, {"VA1": 700, "unclassified": 300, "eliminable": 0, "total": 1000})
        self._money(quality, {"appraisal": 700, "unclassified": 300, "total": 1000})
        self.assertAlmostEqual(run.total_activity_cost, 1000.0, places=2)
        self.assertFalse(self._e_row(run, works[1][0]).quadrant)

    def test_ac03_quadrants(self):
        # FS-0410 AC-03 and par. 6: chasing the suppliers, deferrable and below expectations, 8,666.67: to outsource
        cases = {
            "outsource": ("Chase the suppliers", 8666.67, "deferrable", "below"), "resize": ("Print the catalogue", 100, "necessary", "exceeds"),
            "leverage": ("Design the dies", 200, "critical", "meets"), "improve": ("Plan the orders", 300, "essential", "below"),
        }
        works = {
            key: self._work(name, [(self.press, amount)], ("IMPORTANCE", importance), ("PERFORMANCE", performance))
            for key, (name, amount, importance, performance) in cases.items()
        }
        run = self._confirmed(self._run_vals(list(works.values()))).with_user(self.controller)
        for quadrant, (activity, _resources) in works.items():
            with self.subTest(quadrant=quadrant):
                row = self._e_row(run, activity)
                self.assertEqual(row.quadrant, quadrant)
                self.assertAlmostEqual(row.resource_cost, cases[quadrant][1], places=2)

    def test_reports_are_frozen_at_compute(self):
        # plan invariant 4: a new judgement on the activity does not move a computed run
        activity, resources = self._work("Answer", [(self.press, 1000)], ("VA_CLASS", "VA4"), ("IMPORTANCE", "critical"),
                                         ("PERFORMANCE", "below"), ("IMPROVEMENT", "I3"))
        run = self._e_compute(self._run_vals([(activity, resources)]))
        activity.cmc_attribute_value_ids = [Command.set(self._values(
            ("VA_CLASS", "VA1"), ("IMPORTANCE", "deferrable"), ("PERFORMANCE", "exceeds"), ("IMPROVEMENT", "I1")).ids)]
        self.assertRecordValues(self._e_row(run, activity), [{"is_eliminable": True, "quadrant": "improve", "potential_min": 150.0, "potential_max": 250.0}])
        self._money(run._cmc_value_added_split(), {"VA1": 0, "VA4": 1000})

    def test_ac04_inefficiency_case(self):
        # FS-0410 AC-04: 117,000 in six months, class 3 (15-25 %): 17,550 to 29,250; 38,000 in customer service, 79,000 elsewhere
        service, sales, shipping = (self._a_center(name) for name in ("Customer service", "Sales office", "Shipping"))
        answer = self._work("Respond to customer requests", [(service, 38000), (sales, 50000), (shipping, 29000)], ("IMPROVEMENT", "I3"))
        other = self._work("Pack", [(shipping, 1000)])
        run = self._confirmed(self._run_vals([answer, other], span=(JAN[0], date(2028, 6, 30)))).with_user(self.controller)
        case = run._cmc_inefficiency_case()
        self.assertEqual([row["activity"] for row in case], [answer[0]])
        self._money(case[0], {"cost": 117000, "potential_min": 17550, "potential_max": 29250})
        self.assertEqual(case[0]["centers"], {service.id: 38000.0, sales.id: 50000.0, shipping.id: 29000.0})
        self.assertEqual(sum(amount for center, amount in case[0]["centers"].items() if center != service.id), 79000.0)
        row = self._e_row(run, answer[0])
        self.assertAlmostEqual(row.potential_max, 29250.0, places=2)
        # the split is on the screen of the business case, largest first
        names = row.center_split.split(" · ")
        self.assertEqual([name.split(":")[0] for name in names], ["Sales office", "Customer service", "Shipping"])
        self.assertIn("38", names[1])

    def test_ac04_bands_are_parameters(self):
        # FS-0410 par. 6: the limits of the classes are configuration
        bands = [self._values(("IMPROVEMENT", code)) for code in ("I1", "I2", "I3", "I4", "I5")]
        self.assertEqual([(v.cmc_improvement_min, v.cmc_improvement_max) for v in bands], [(0, 5), (5, 15), (15, 25), (25, 50), (50, 100)])
        bands[2].cmc_improvement_max = 30
        work = self._work("Answer", [(self.press, 1000)], ("IMPROVEMENT", "I3"))
        self.assertAlmostEqual(self._e_row(self._e_compute(self._run_vals([work])), work[0]).potential_max, 300.0, places=2)

    def _process_run(self):
        buy, sell = (self._a_process(self.model, name, code) for name, code in (("Procure-to-pay", "A8BUY"), ("Order-to-cash", "A8SELL")))
        works = [
            self._work(name, [(self.purchasing, amount)], process=process) for name, amount, process in (
                ("Issue the orders", 26000, buy), ("Chase the suppliers", 8666.67, buy), ("Qualify the suppliers", 4333.33, buy),
                ("Post the invoices", 4896, buy), ("Ship the orders", 1000, sell))
        ]
        return self._confirmed(self._run_vals(works)), buy, sell

    def test_ac05_cost_of_a_process(self):
        # FS-0410 AC-05: 26,000 + 8,666.67 + 4,333.33 + 4,896 = 43,896; no elapsed time without a measure
        run, buy, sell = self._process_run()
        rows = run.with_user(self.direction).process_cost_ids
        self.assertEqual(rows.process_id, buy | sell)
        row = rows.filtered(lambda r: r.process_id == buy)
        self.assertAlmostEqual(row.amount, 43896.0, places=2)
        self.assertFalse(row.has_elapsed)
        self.assertAlmostEqual(sum(rows.mapped("amount")), run.total_activity_cost, places=2)

    def test_ac05_elapsed_time_beside_the_cost(self):
        # FS-0410 AC-05: the median (18 h) of the measure on the process is shown next to the cost, never added to it
        run, buy, sell = self._process_run()
        # why a patch: the measures live in cmc_tdabc, which extends this hook; cmc_abc does not depend on it
        with patch.object(type(run), "_cmc_process_elapsed", lambda self: {buy.id: 18.0}):
            rows = run.with_user(self.direction).process_cost_ids
            row = rows.filtered(lambda r: r.process_id == buy)
            self.assertRecordValues(row, [{"amount": 43896.0, "elapsed_median": 18.0, "has_elapsed": True}])
            self.assertFalse((rows - row).has_elapsed)

    def test_reset_clears_the_process_rows(self):
        # the process rows are results of the run: a reset leaves none behind
        run = self._e_compute(self._run_vals([self._work("Pack", [(self.press, 10)])]))
        self.assertTrue(run.process_cost_ids)
        run.action_reset_to_draft()
        self.assertFalse(run.process_cost_ids)


class SimulationCase(A8Case):
    CONTRACT = {
        "cmc.abm.simulation": (
            "name", "company_id", "run_id", "line_ids", "state", "result_ids", "warning", "redeployed_cost", "benefit", *BEFORE_AFTER),
        "cmc.abm.simulation.line": (
            "simulation_id", "activity_id", "cost_object_id", "intervention", "value", "current_value", "lost_revenue", "resource_action",
            "resource_qty", "target_activity_id"),
        "cmc.abm.simulation.result": (
            "activity_id", "cost_object_id", "capacity_before", "capacity_after", "used_qty_before", "used_qty_after", "unused_qty_before",
            "unused_qty_after", "rate_before", "rate_after", "redeployed_cost", "benefit", *BEFORE_AFTER),
        "cmc.abm.initiative": (
            "simulation_id", "state", "scope", "strategic_lever", "cost_object_ids", "expected_benefit", "expected_benefit_date",
            "realized_benefit", "realized_benefit_date", "realized_evidence", "elimination_warning", "elimination_confirmed"),
        "cmc.abm.plan.summary": (
            "company_id", "expected_benefit", "realized_benefit", "realization_percent", "action_count", "abandoned_count"),
    }
    METHODS = {
        "cmc.abm.simulation": ("action_compute", "action_cmc_create_action"),
        "cmc.abm.initiative": ("action_cmc_approve", "action_cmc_start", "action_cmc_abandon"),
    }

    def _order_desk(self, confirm=True):
        """K1: 280,000 for a practical capacity of 5,000 orders, 4,000 handled."""
        self.desk = self._e_desk(cost=280000, model=self.model)
        vals = self._e_desk_run_vals(self.desk, (3000, 1000), 5000)
        return self._confirmed(vals) if confirm else self._e_compute(vals)

    def _simulation(self, run, *lines, user=None, compute=True):
        simulation = self.env(user=user or self.analyst)["cmc.abm.simulation"].create({
            "name": "Reengineering", "company_id": self.company_a.id, "run_id": run.id, "line_ids": [Command.create(line) for line in lines]})
        if compute:
            simulation.action_compute()
        return simulation

    def _more_capacity(self, **vals):
        return {"activity_id": self.desk.activity.id, "intervention": "capacity", "value": 7000, **vals}

    def _assert_closed(self, simulation):
        """spending = used + unused + redeployed, before and after; the totals are the sums of the rows."""
        for record in (simulation, *simulation.result_ids):
            self.assertAlmostEqual(record.spending_before, record.used_cost_before + record.unused_cost_before, places=2)
            self.assertAlmostEqual(record.spending_after, record.used_cost_after + record.unused_cost_after + record.redeployed_cost, places=2)
            self.assertAlmostEqual(record.benefit, record.spending_before - record.spending_after, places=2)
        for fname in (*BEFORE_AFTER, "benefit"):
            self.assertAlmostEqual(simulation[fname], sum(simulation.result_ids.mapped(fname)), places=2, msg=fname)


@tagged("post_install", "-at_install")
class TestFs0410Simulation(SimulationCase):
    def test_ac06_capacity_without_action_on_resources(self):
        # FS-0410 AC-06: 7,000 orders of capacity and nobody removed: rate 40, used 160,000, unused 120,000, spending 280,000, benefit 0
        simulation = self._simulation(self._order_desk(), self._more_capacity())
        self.assertEqual((simulation.state, simulation.line_ids.resource_action), ("done", "none"))
        self._money(simulation, {
            "used_cost_before": 224000, "unused_cost_before": 56000, "spending_before": 280000,
            "used_cost_after": 160000, "unused_cost_after": 120000, "spending_after": 280000, "benefit": 0})
        self._money(simulation.result_ids, {
            "capacity_before": 5000, "capacity_after": 7000, "used_qty_before": 4000, "used_qty_after": 4000, "rate_before": 56, "rate_after": 40})
        self._assert_closed(simulation)

    def test_ac07_reduction_of_the_supply(self):
        # FS-0410 AC-07: resources cut down to 5,000 orders at 40: spending 200,000, unused 40,000, benefit 80,000
        simulation = self._simulation(self._order_desk(), self._more_capacity(resource_action="reduce", resource_qty=5000))
        self._money(simulation, {"spending_after": 200000, "used_cost_after": 160000, "unused_cost_after": 40000, "benefit": 80000})
        self._money(simulation.result_ids, {"capacity_after": 5000, "rate_after": 40})
        self._assert_closed(simulation)

    def test_ac07_cannot_cut_below_the_work(self):
        # FS-0410 AC-07: 3,000 orders of capacity do not handle 4,000: such a saving does not exist
        simulation = self._simulation(self._order_desk(), self._more_capacity(resource_action="reduce", resource_qty=3000), compute=False)
        with self.assertRaises(UserError):
            simulation.action_compute()

    def test_ac06_redeploy_and_fill(self):
        # FS-0410 par. 5.1: moving 2,000 orders of capacity or handling 1,000 orders more uses the resources, it does not cut the spending
        target = self._work("Call the customers", [(self.press, 0)])[0]
        run = self._order_desk()
        moved = self._simulation(run, self._more_capacity(resource_action="redeploy", resource_qty=2000, target_activity_id=target.id))
        self._money(moved, {"spending_after": 280000, "used_cost_after": 160000, "unused_cost_after": 40000, "redeployed_cost": 80000, "benefit": 0})
        filled = self._simulation(run, self._more_capacity(resource_action="fill", resource_qty=1000))
        self._money(filled, {"spending_after": 280000, "used_cost_after": 200000, "unused_cost_after": 80000, "benefit": 0})
        for simulation in (moved, filled):
            self._assert_closed(simulation)

    def test_ac06_two_interventions_on_one_activity(self):
        # FS-0410 par. 5.1: capacity 7,000 and 3,000 orders: one result, 120,000 used and 160,000 unused; the 280,000 count once
        simulation = self._simulation(
            self._order_desk(), self._more_capacity(), {"activity_id": self.desk.activity.id, "intervention": "executions", "value": 3000})
        self.assertEqual(len(simulation.result_ids), 1)
        self._money(simulation, {"spending_before": 280000, "used_cost_after": 120000, "unused_cost_after": 160000, "benefit": 0})
        self._assert_closed(simulation)

    def test_ac06_elimination_of_an_activity(self):
        # FS-0410 par. 11: an activity nobody does any more still costs, until its resources go
        run = self._order_desk()
        line = {"activity_id": self.desk.activity.id, "intervention": "eliminate"}
        kept = self._simulation(run, line)
        self._money(kept, {"used_cost_after": 0, "unused_cost_after": 280000, "spending_after": 280000, "benefit": 0})
        removed = self._simulation(run, {**line, "resource_action": "reduce", "resource_qty": 0})
        self._money(removed, {"used_cost_after": 0, "unused_cost_after": 0, "spending_after": 0, "benefit": 280000})

    def test_linked_activities_are_simulated_apart(self):
        # the cost of a support activity is inside the activity it serves: cutting both would save more than is spent
        support = self._work("Support", [(self._e_center("IT"), 100000)])
        handle = self._work("Handle", [(self._e_center("Orders"), 50000)])
        support[0].write({"activity_type": "secondary", "reassign_driver_id": self.setups.id, "driver_id": False})
        vals = self._run_vals([support, handle], quantities={support[0]: [], handle[0]: [(self.obj_p1, 10)]})
        vals["line_ids"] = [self._e_edge(support[0], handle[0], 5), self._e_edge(handle[0], self.obj_p1, 10)]
        run = self._confirmed(vals)
        lines = [{"activity_id": work[0].id, "intervention": "eliminate", "resource_action": "reduce", "resource_qty": 0} for work in (support, handle)]
        with self.assertRaisesRegex(UserError, "Support serves another activity of the simulation"):
            self._simulation(run, *lines)
        with self.assertRaisesRegex(UserError, "the cost would count twice"):  # the product, through Handle
            self._simulation(run, lines[0], {"cost_object_id": self.obj_p1.id, "intervention": "eliminate"})
        self._money(self._simulation(run, lines[1]), {"spending_before": 150000, "benefit": 150000})

    def test_ac08_less_time_per_piece(self):
        # FS-0410 AC-08: 700 pieces from 1.00 to 0.45 h: used hours 700 -> 315, unused 300 -> 685, same spending
        desk = self._e_desk("Assemble the pieces", "EH", cost=30000, model=self.model, level="unit", mtype="duration")
        run = self._confirmed(self._e_desk_run_vals(desk, (400, 300), 1000))
        simulation = self._simulation(run, {"activity_id": desk.activity.id, "intervention": "time", "current_value": 1.0, "value": 0.45})
        self._money(simulation.result_ids, {
            "used_qty_before": 700, "used_qty_after": 315, "unused_qty_before": 300, "unused_qty_after": 685,
            "capacity_after": 1000, "spending_before": 30000, "spending_after": 30000, "benefit": 0})
        self._assert_closed(simulation)

    def _customer_line(self, **vals):
        """Customer C10: revenue 2,000,000, cost to serve 640,000 out of 800,000."""
        self.desk = self._e_desk("Serve the customers", cost=800000, model=self.model)
        return self._confirmed(self._e_desk_run_vals(self.desk, (3200, 800))), {
            "cost_object_id": self.desk.first.id, "intervention": "eliminate", "lost_revenue": 2000000, **vals}

    def test_ac09_elimination_of_a_customer(self):
        # FS-0410 AC-09: 2,000,000 of revenue lost, the 640,000 to serve him become unused capacity
        run, line = self._customer_line()
        simulation = self._simulation(run, line)
        self.assertIn(MSG_LOST % {"amount": formatLang(self.env, 2000000, currency_obj=self.company_a.currency_id)}, simulation.warning)
        self.assertAlmostEqual(simulation.unused_cost_after - simulation.unused_cost_before, 640000.0, places=2)
        self.assertAlmostEqual(simulation.spending_after, simulation.spending_before, places=2)
        self._assert_closed(simulation)

    def test_ac09_no_warning_when_the_resources_go(self):
        # FS-0410 par. 7.3: the warning is about an elimination without an action on the resources
        run, line = self._customer_line(resource_action="reduce", resource_qty=0)
        simulation = self._simulation(run, line)
        self.assertNotIn("Lost revenue", simulation.warning or "")
        self.assertAlmostEqual(simulation.benefit, 640000.0, places=2)

    def test_simulation_needs_a_confirmed_run(self):
        # FS-0410 par. 7.3: a run computed but not confirmed is refused when saving
        run = self._order_desk(confirm=False)
        with self._a_refused(MSG_CONFIRMED):
            self._simulation(run, self._more_capacity(), compute=False)

    def test_simulation_never_writes_the_run(self):
        # FS-0410 par. 8: the run, its rows and its activity are the same before and after
        run = self._order_desk()

        def picture():
            self.env.flush_all()
            self.env.invalidate_all()
            return [
                records.sudo().read([name for name, field in records._fields.items() if field.store and field.column_type])
                for records in (run, run.activity_cost_ids, run.result_ids, run.flow_ids, run.capacity_line_ids, run.line_ids, self.desk.activity)
            ]

        before = picture()
        self._simulation(run, self._more_capacity(resource_action="reduce", resource_qty=5000))
        self.assertEqual(picture(), before)

    def test_changed_simulation_goes_back_to_draft(self):
        # the figures on screen are always those of the lines on screen
        simulation = self._simulation(self._order_desk(), self._more_capacity())
        simulation.line_ids.write({"resource_action": "reduce", "resource_qty": 5000})
        self.assertEqual(simulation.state, "draft")
        simulation.action_compute()
        self.assertEqual(len(simulation.result_ids), 1)
        self.assertAlmostEqual(simulation.benefit, 80000.0, places=2)

    def test_run_of_a_simulation_is_not_reset(self):
        # AD-002: the run under a simulation is not emptied; the message names the simulation
        run = self._order_desk()
        self._simulation(run, self._more_capacity())
        run.with_user(self.controller).action_cmc_unconfirm()
        with self._a_refused("Reengineering"):
            run.with_user(self.controller).action_reset_to_draft()

    def test_simulation_creates_the_action(self):
        # FS-0410 par. 7.1 step 4: the action takes activity, run and benefit of 80,000 from the simulation, and starts as proposed
        run = self._order_desk()
        simulation = self._simulation(run, self._more_capacity(resource_action="reduce", resource_qty=5000))
        window = simulation.action_cmc_create_action()
        self.assertEqual((window["type"], window["res_model"], window.get("res_id") or False), ("ir.actions.act_window", "cmc.abm.initiative", False))
        action = self.env(user=self.analyst)["cmc.abm.initiative"].with_context(**window["context"]).create(
            {"name": "Reengineering of the orders", "owner_id": self.responsible.id})
        self.assertRecordValues(action, [{
            "state": "proposed", "simulation_id": simulation.id, "activity_id": self.desk.activity.id, "baseline_run_id": run.id,
            "expected_benefit": 80000.0, "scope": "operational"}])

    # ---- roles ------------------------------------------------------------

    def test_role_direction_reads_responsible_does_not(self):
        # FS-0410 par. 3: Direction sees everything and simulates nothing; a Responsible has the action plan only
        run = self._order_desk()
        simulation = self._simulation(run, self._more_capacity())
        self.assertAlmostEqual(simulation.with_user(self.direction).unused_cost_after, 120000.0, places=2)
        with self.assertRaises(AccessError):
            self._simulation(run, self._more_capacity(), user=self.direction)
        with self.assertRaises(AccessError):
            simulation.with_user(self.responsible).read(["name"])

    def test_role_analyst_cannot_write_the_results(self):
        # the results are written by the compute only
        simulation = self._simulation(self._order_desk(), self._more_capacity())
        with self.assertRaises(AccessError):
            simulation.result_ids.with_user(self.analyst).write({"benefit": 999999})

    def test_other_company_sees_no_simulation(self):
        simulation = self._simulation(self._order_desk(), self._more_capacity())
        company_b = self.env["res.company"].create({"name": "CMC F2-04 ABM B"})
        user_b = self._a_user("f204_abm_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=user_b, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        for records in (simulation, simulation.line_ids, simulation.result_ids):
            self.assertTrue(records)
            self.assertFalse(env_b[records._name].search([("id", "in", records.ids)]), records._name)

    def test_messages_have_the_italian_of_the_spec(self):
        self._assert_italian(ITALIAN)

    def test_screens_open(self):
        # FS-0410 par. 6: the entries of the ABM menu open for the Analyst and for Direction
        for user in (self.analyst, self.direction):
            self._assert_screens(user, "action_cmc_abm_simulation", "action_cmc_abm_variance", "action_cmc_abm_process_cost",
                                 "action_cmc_abm_plan_summary", "action_cmc_abm_initiative")


@tagged("post_install", "-at_install")
class TestFs0410Variance(A8Case):
    CONTRACT = {
        "res.company": ("cmc_abm_variance_pct",),
        "res.config.settings": ("cmc_abm_variance_pct",),
        "cmc.abm.variance": ("name", "company_id", "run_id", "reference_run_id", "threshold_pct", "line_ids", "center_line_ids"),
        "cmc.abm.variance.line": (
            "center_id", "resource_id", "date", "actual_amount", "abc_amount", "variance_amount", "variance_percent", "over_threshold"),
        "cmc.abm.variance.center": (
            "center_id", "date", "actual_amount", "abc_amount", "variance_amount", "variance_percent", "over_threshold"),
    }
    METHODS = {"cmc.abm.variance": ("action_compute",)}
    # resource of department B -> (ABC cost, actual spending, variance %, over the threshold): Frost, tab. 6.7
    FROST = {
        "Labour": (100000, 124800, 24.80, True), "Benefits": (33000, 41600, 26.06, True), "Repairs": (700, 650, -7.14, False),
        "Depreciation": (3700, 3800, 2.70, False), "Premises": (5550, 5800, 4.50, False), "Other expenses": (2825, 3500, 23.89, True),
    }

    def _department(self, name, amounts):
        """One activity of a new department; ``amounts`` = {resource: (January, February)}."""
        center = self._a_center(name)
        activity, resources = self._work("Run %s" % name, [(center, january) for january, _february in amounts.values()])
        for resource, label, (_january, february) in zip(resources, amounts, amounts.values()):
            resource.name = label
            self._e_cost(center, february, resource.cost_element_ids, FEB[0])
        return center, (activity, resources)

    def _variance(self, works, volume=1000, **vals):
        """January is the reference (1,000 units), February the actual month (``volume`` units)."""
        reference = self._e_compute(self._run_vals(works, JAN, {activity: [(self.obj_p1, 1000)] for activity, _resources in works}))
        run = self._e_compute(self._run_vals(works, FEB, {activity: [(self.obj_p1, volume)] for activity, _resources in works}))
        report = self.env(user=self.analyst)["cmc.abm.variance"].create({
            "name": "February", "company_id": self.company_a.id, "run_id": run.id, "reference_run_id": reference.id, **vals})
        report.action_compute()
        return report

    def _frost(self, **kwargs):
        center, work = self._department("Department B", {name: row[:2] for name, row in self.FROST.items()})
        return center, self._variance([work], **kwargs)

    def test_ac11_variance_by_resource(self):
        # FS-0410 AC-11 and par. 8.3: 180,150 spent against 145,775: 34,375 = 23.58 % of the ABC cost; three resources over 15 %
        center, report = self._frost()
        report = report.with_user(self.controller)
        self.assertEqual(report.threshold_pct, 15.0)
        for name, (abc, actual, percent, over) in self.FROST.items():
            with self.subTest(resource=name):
                line = report.line_ids.filtered(lambda row, name=name: row.resource_id.name == name)
                self._money(line, {"abc_amount": abc, "actual_amount": actual, "variance_amount": actual - abc, "variance_percent": percent})
                self.assertEqual(line.over_threshold, over)
        self.assertRecordValues(report.center_line_ids, [{"center_id": center.id, "over_threshold": True, "date": FEB[0]}])
        self._money(report.center_line_ids, {
            "actual_amount": 180150, "abc_amount": 145775, "variance_amount": 34375, "variance_percent": 23.58})

    def test_ac11_abc_cost_follows_the_volume(self):
        # FS-0410 US-06: with half the volume the ABC cost is half: 72,887.50; what is spent beyond it is not hidden
        report = self._frost(volume=500)[1]
        self._money(report.center_line_ids, {"actual_amount": 180150, "abc_amount": 72887.5, "variance_amount": 107262.5})

    def test_ac11_departments_add_up(self):
        # FS-0410 par. 8.6: the variances of the resources add up to the one of their department; 15 % exactly is not over, -20 % is
        amounts = {"B": {"People": (1000, 1150)}, "C": {"People": (1000, 800)}, "D": {"People": (600, 700), "Energy": (400, 410)}}
        departments = {name: self._department(name, rows) for name, rows in amounts.items()}
        report = self._variance([work for _center, work in departments.values()])
        got = {row.center_id: (round(row.variance_percent, 2), row.over_threshold) for row in report.center_line_ids}
        self.assertEqual(got, {departments["B"][0]: (15.0, False), departments["C"][0]: (-20.0, True), departments["D"][0]: (11.0, False)})
        for row in report.center_line_ids:
            lines = report.line_ids.filtered(lambda line, row=row: line.center_id == row.center_id)
            self.assertAlmostEqual(sum(lines.mapped("variance_amount")), row.variance_amount, places=2)

    def test_ac11_threshold_is_a_parameter(self):
        # FS-0410 par. 6: the threshold is proposed from the company, and stays on the report
        self.company_a.cmc_abm_variance_pct = 25
        report = self._frost()[1]
        self.assertEqual(report.threshold_pct, 25.0)
        self.assertEqual(report.line_ids.filtered("over_threshold").resource_id.mapped("name"), ["Benefits"])
        self.assertFalse(report.center_line_ids.over_threshold)

    def test_ac11_without_a_reference_shows_the_unused_capacity(self):
        # FS-0410 US-06: at its own rate (56 on 5,000 orders) the run charges 224,000 of 280,000: 56,000 of variance = unused capacity
        desk = self._e_desk(cost=280000, model=self.model)
        run = self._e_compute(self._e_desk_run_vals(desk, (3000, 1000), 5000))
        report = self.env(user=self.analyst)["cmc.abm.variance"].create({"name": "January", "company_id": self.company_a.id, "run_id": run.id})
        report.action_compute()
        self._money(report.center_line_ids, {
            "actual_amount": 280000, "abc_amount": 224000, "variance_amount": run.unused_capacity_cost, "variance_percent": 25.0})

    def test_ac11_reference_in_the_previous_version(self):
        # FS-0410 AC-11 with FS-0412: the reference may be a run of the version this one was copied from, found through the origin
        center, work = self._department("Department B", {"People": (1000, 1200)})
        reference = self._confirmed(self._run_vals([work], JAN))
        new = self._a_new_version(self.model)
        copy = new.activity_ids.filtered(lambda a: a.origin_id == work[0]), new.resource_ids.filtered(lambda r: r.code == work[1].code)
        run = self._e_compute(self._run_vals([copy], FEB, model_id=new.id))
        report = self.env(user=self.analyst)["cmc.abm.variance"].create({
            "name": "February", "company_id": self.company_a.id, "run_id": run.id, "reference_run_id": reference.id})
        report.action_compute()
        self.assertEqual(report.center_line_ids.center_id, center)
        self._money(report.center_line_ids, {"actual_amount": 1200, "abc_amount": 1000, "variance_percent": 20.0})

    def test_ac11_compute_twice_and_roles(self):
        # a second compute replaces the rows; Direction reads, does not write; a Responsible does not see the report
        report = self._frost()[1]
        report.action_compute()
        self.assertEqual((len(report.line_ids), len(report.center_line_ids)), (6, 1))
        self.assertEqual(len(report.with_user(self.direction).line_ids), 6)
        with self.assertRaises(AccessError):
            report.with_user(self.direction).write({"threshold_pct": 50})
        with self.assertRaises(AccessError):
            report.with_user(self.responsible).read(["name"])

    def test_variance_query_count(self):
        # access cost: 30 departments cost about as many queries as 2: rows read and written in groups
        def report(count, tag):
            works = [self._department("%s%s" % (tag, index), {"People": (100, 120)})[1] for index in range(count)]
            return self._variance(works)

        small = report(2, "S")
        # every resource of a version takes part in its runs (lot A4): the first set leaves before the second is computed
        self.model.resource_ids.active = False
        big = report(30, "V")
        few, many = self._count_queries(small.action_compute), self._count_queries(big.action_compute)
        self.assertEqual(len(big.center_line_ids), 30)
        self.assertLessEqual(many, few + 8)


@tagged("post_install", "-at_install")
class TestFs0410ActionPlan(SimulationCase):
    def setUp(self):
        super().setUp()
        self.run_done = self._order_desk()

    def _action(self, user=None, **vals):
        return self.env(user=user or self.analyst)["cmc.abm.initiative"].create({
            "name": "Reengineering of the orders", "company_id": self.company_a.id, "activity_id": self.desk.activity.id,
            "baseline_run_id": self.run_done.id, "owner_id": self.responsible.id, "scope": "operational", "expected_benefit": 80000,
            "expected_benefit_date": date(2028, 12, 31), **vals})

    def _in_progress(self, **vals):
        action = self._action(**vals)
        action.with_user(self.controller).action_cmc_approve()
        action.with_user(self.controller).action_cmc_start()
        self.assertEqual(action.state, "in_progress")
        return action

    REALIZED = {"realized_benefit": 80000, "realized_benefit_date": date(2028, 12, 31), "realized_evidence": "Payroll of the desk: 280,000 to 200,000"}

    def test_ac12_owner_is_mandatory(self):
        # FS-0410 AC-12: an action nobody answers for is refused, at creation and later
        with self._a_refused(MSG_OWNER):
            self._action(owner_id=False)
        action = self._action()
        with self._a_refused(MSG_OWNER):
            action.owner_id = False

    def test_ac13_realized_benefit_needs_evidence(self):
        # FS-0410 AC-13: 80,000 without evidence, or with blanks, is refused
        action = self._in_progress().with_user(self.controller)
        for evidence in (False, "   "):
            with self.subTest(evidence=evidence), self._a_refused(MSG_EVIDENCE):
                action.write({**self.REALIZED, "realized_evidence": evidence})
        self.assertEqual((action.state, action.realized_benefit), ("in_progress", 0.0))

    def test_ac13_evidence_closes_the_action(self):
        # FS-0410 par. 7.1 step 5: benefit and evidence saved by the Controller: the action is realized, and the evidence stays
        action = self._in_progress().with_user(self.controller)
        action.write(self.REALIZED)
        self.assertRecordValues(action, [{"state": "realized", "realized_benefit": 80000.0}])
        with self._a_refused(MSG_EVIDENCE):
            action.realized_evidence = False

    def test_ac13_only_the_controller_records_the_benefit(self):
        # FS-0410 par. 3: neither the Analyst nor the owner certifies his own saving
        action = self._in_progress()
        for user in (self.analyst, self.responsible, self.direction):
            with self.subTest(user=user.login), self.assertRaises(UserError):
                action.with_user(user).write(self.REALIZED)

    def test_ac14_summary_of_the_plan(self):
        # FS-0410 AC-14: 100,000 expected, 80,000 realized (80 %), one action abandoned
        self._in_progress().with_user(self.controller).write(self.REALIZED)
        self._action(expected_benefit=20000).with_user(self.controller).action_cmc_abandon()
        company_b = self.env["res.company"].create({"name": "CMC F2-04 plan B"})
        summary = self.env(user=self.direction)["cmc.abm.plan.summary"].create({"company_id": self.company_a.id})
        self._money(summary, {"expected_benefit": 100000, "realized_benefit": 80000, "realization_percent": 80})
        self.assertEqual((summary.action_count, summary.abandoned_count), (2, 1))
        empty = self.env["cmc.abm.plan.summary"].create({"company_id": company_b.id})
        self.assertEqual((empty.expected_benefit, empty.realization_percent, empty.action_count), (0.0, 0.0, 0))

    def test_ac14_summary_query_count(self):
        # access cost: the plan grows with the years: the summary is one grouped read
        def read():
            summary = self.env["cmc.abm.plan.summary"].create({"company_id": self.company_a.id})
            summary.read(["expected_benefit", "realized_benefit", "abandoned_count"])

        self._action()
        few = self._count_queries(read)
        for index in range(30):
            self._action(name="Action %s" % index)
        self.assertLessEqual(self._count_queries(read), few + 1)

    def test_ac15_elimination_asks_for_confirmation(self):
        # FS-0410 AC-15 / DL-370: eliminating P9 stops on the warning and is saved once confirmed
        p9 = self.env["cmc.cost.object"]._cmc_ensure_objects(self.env["product.product"].create({"name": "P9"}), company=self.company_a)
        vals = {"scope": "strategic", "strategic_lever": "elimination", "cost_object_ids": [Command.set(p9.ids)]}
        with self._a_refused(MSG_LAST_LEVER):
            self._action(**vals)
        action = self._action(**vals, elimination_confirmed=True)
        self.assertEqual(action.elimination_warning, MSG_LAST_LEVER)
        self.assertEqual(action.cost_object_ids, p9)
        # another lever asks nothing
        self.assertFalse(self._action(scope="strategic", strategic_lever="prices").elimination_warning)

    def test_ac15_turning_an_action_into_an_elimination(self):
        # DL-370: the warning also stops a change of lever on a saved action
        action = self._action(scope="strategic", strategic_lever="redesign")
        with self._a_refused(MSG_LAST_LEVER):
            action.strategic_lever = "elimination"

    # ---- life cycle and roles ---------------------------------------------

    def test_state_moves_through_the_buttons(self):
        # FS-0410 par. 5.2: proposed -> approved -> in progress; the state is never typed, nor skipped
        action = self._action()
        self.assertEqual(action.state, "proposed")
        with self.assertRaises(UserError):
            action.with_user(self.controller).write({"state": "realized"})
        with self.assertRaises(UserError):
            action.with_user(self.controller).action_cmc_start()
        with self.assertRaises(UserError):
            action.with_user(self.controller).write(self.REALIZED)

    def test_role_who_approves(self):
        # FS-0410 par. 3: the Controller approves the plan, Direction the strategic actions (prices, eliminations), the Analyst proposes
        operational, price = self._action(), self._action(scope="strategic", strategic_lever="prices")
        for action in (operational, price):
            with self.assertRaises(UserError):
                action.with_user(self.analyst).action_cmc_approve()
        with self.assertRaises(UserError):
            operational.with_user(self.direction).action_cmc_approve()
        price.with_user(self.direction).action_cmc_approve()
        operational.with_user(self.controller).action_cmc_approve()
        self.assertEqual((operational.state, price.state), ("approved", "approved"))

    def test_role_owner_moves_his_own_actions(self):
        # FS-0410 par. 3: Mario sees the actions he owns and starts them; the others are not his, and he does not rewrite the figures
        mine, other = self._action(), self._action(owner_id=self.direction.id)
        (mine | other).with_user(self.controller).action_cmc_approve()
        visible = self.env(user=self.responsible)["cmc.abm.initiative"].search([("id", "in", (mine | other).ids)])
        self.assertEqual(visible, mine)
        self.assertEqual(visible.name, "Reengineering of the orders")
        visible.action_cmc_start()
        self.assertEqual(mine.state, "in_progress")
        with self.assertRaises(UserError):
            visible.write({"expected_benefit": 1})
        with self.assertRaises(AccessError):
            other.with_user(self.responsible).action_cmc_start()


@tagged("post_install", "-at_install")
class TestFs0410NoVersion(AbmCase):
    """DL-366: a company without model versions keeps its improvement initiatives and its reports."""

    def test_initiative_without_an_owner(self):
        # DL-366: the owner is asked for in a model version only; the figures of the business case do not change
        run = self._main_run()
        if "state" not in self.env["cmc.abm.initiative"]._fields:
            self.fail("missing contract: cmc.abm.initiative.state")
        initiative = self.env_a["cmc.abm.initiative"].create({
            "name": "Automate inspection", "activity_id": self.qc.id, "baseline_run_id": run.id, "expected_driver_reduction": 40.0, "one_time_cost": 6000.0})
        self.assertRecordValues(initiative, [{"owner_id": False, "state": "proposed", "expected_annual_saving": 12000.0, "payback_months": 6.0}])

    def test_old_value_added_classes(self):
        # DL-371: VA 6,600 / BVA 4,000 / NVA 5,900 keep their names; what is eliminable is NVA
        run = self._main_run()
        self.assertTrue(hasattr(run, "_cmc_value_added_split"), "missing contract: _cmc_value_added_split")
        split = run._cmc_value_added_split()
        for key, amount in {"VA": 6600, "BVA": 4000, "NVA": 5900, "eliminable": 5900, "total": 16500}.items():
            self.assertAlmostEqual(split[key], amount, places=2, msg=key)
