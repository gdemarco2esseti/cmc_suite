"""FS-0402 - resources from the analytic ledger, resource drivers (time survey, timesheet, measure, allocation), bill of costs.

CONTRACT (names beyond docs/plans/2026-12-29-fase2-04-abc.md and a_common; every rule holds with ``model_id`` set only, DL-366)
``cmc.abc.resource`` (extended)
- ``cost_type`` effort / non_effort / superfringe (default effort); ``headcount`` Float; ``driver_basis`` gains ``timesheet`` and ``allocation``
  next to ``percent`` (time survey) and ``quantity`` (direct measure); ``driver_id`` is mandatory with quantity and allocation.
- ``origin_ids`` -> ``cmc.abc.resource.origin`` (``resource_id``, ``center_id``, ``cost_element_ids``): further center x nature pairs next to the
  main one (``center_id`` + ``cost_element_ids``), which stays the group's own center. The overlap rule covers both.
- ``paid_hours_driver_id`` -> ``cmc.cost.driver``: its actual facts on the resource center are the paid hours of the period.
- ``period_cost`` Monetary, computed over the validity of the version; ``_cmc_period_cost(date_from, date_to)`` -> {resource id: cost}.
- ``resource_warning`` Text, computed: the two advices that never stop the save.
``cmc.abc.model``: ``survey_step_pct`` 5, ``survey_max_pct`` 80, ``coverage_min_pct`` 90;
  ``action_cmc_open_surveys(date_from=False, date_to=False)`` (Controller; default period = validity of the version).
``cmc.abc.survey``: ``name``, ``model_id``, ``company_id``, ``resource_id``, ``center_id`` (stored, the resource's), ``group_name`` (readable by who
  cannot read resources), ``headcount``, ``user_id``, ``date_from``, ``date_to``, ``state`` to_fill / filled / approved, ``line_ids``, ``total_percent``;
  ``action_cmc_fill()``, ``action_cmc_reopen()``, ``action_cmc_approve()`` (Controller). ``mail.activity.mixin``: the compiler gets a to-do.
  Created without lines it lists the active activities of the center, with the shares of the previous survey as proposal.
``cmc.abc.survey.line``: ``survey_id``, ``activity_id``, ``percent``, ``previous_percent`` (read-only), ``ideal_driver``, ``ideal_object_code``.
``cmc.abc.activity.analytic_account_id``: optional account of a plan "Activities". An analytic line that carries it gets ``cmc_activity_id``: that
  field stays the only one the engine reads.
``cmc.abc.resource.line.assignment_mode`` and ``cmc.abc.flow.assignment_mode``: traced / allocated (percent, timesheet, quantity, tag: traced;
  allocation, superfringe: allocated). ``cmc.abc.flow.source_note`` Char; ``cmc.abc.flow.group_resource_id``: the group a superfringe went through.
Engine (a run with ``model_id``)
- Every active resource of the version with cost takes part. Hand lines of the run win; else percent reads the filled or approved survey covering
  the run, timesheet reads the hours; nothing found = the resource is not assigned: error.
- Hours = analytic lines in a time unit (converted to hours) on the center of the group, or of the center of the employee when the line is a
  project timesheet. Whatever amount they carry is never a cost: neither pool, nor tag, nor in-scope cost.
- Base of the split = recorded hours; below ``coverage_min_pct`` of the paid hours it is the paid hours. What is left goes to two new flow stages with
  ``source_resource_id`` and no target: ``unassigned`` (hours not recorded) and ``unclassified`` (hours without an activity of the version);
  both add to ``run.unassigned_cost`` and stay out of ``total_resource_cost``: in_scope_cost = total_resource_cost + unassigned_cost.
- ``run.action_cmc_unclassified_hours()`` -> window action on the lines to classify; ``flow.action_cmc_open_lines()`` -> ledger lines of a pool row.
- ``run._cmc_checks()`` has the row ``code`` "resources"; ``run._cmc_bill_of_costs(activity)`` rows gain ``share`` (%, two decimals);
  ``cmc.abc.activity.cost.action_cmc_bill_of_costs()`` -> window action on the flows of the activity.
"""

from datetime import date
from pathlib import Path

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tools import formatLang

from .a_common import JAN_DAY, JAN_FROM, JAN_TO, AbcModelCase
from .abc2_common import D_MID, Abc2Case

MAR_TO = date(2027, 3, 31)
QUARTER = (date(2027, 1, 15), date(2027, 2, 15), date(2027, 3, 15))

MSG_TWICE = "The cost element/the center is already in another resource: the cost would be counted twice."
MSG_SPACE = "Space does not follow people's time: use a measure (m², machine hours)."
MSG_MEASURE = "A direct measure exists for this resource: prefer it to the allocation."

# source text (with its placeholders) -> exact text of the spec for the Italian user
ITALIAN = {
    MSG_TWICE: "La natura/il centro è già in un'altra risorsa: il costo verrebbe contato due volte.",
    MSG_SPACE: "Lo spazio non segue il tempo delle persone: usa una misura (m², ore macchina).",
    MSG_MEASURE: "Esiste una misura diretta per questa risorsa: preferiscila all'allocazione.",
    "The shares add up to %(total)s%%: they must be 100%%.": "La somma delle quote è %(total)s%%: deve essere 100%%.",
    "Use shares in steps of %(step)s%%.": "Usa quote a passi del %(step)s%%.",
    "An activity at %(maximum)s%% or more must be split into two activities.": "Un'attività all'%(maximum)s%% o più va divisa in due attività.",
    "The recorded hours cover %(coverage)s%% of the paid hours: the part not recorded stays to be assigned.":
        "Le ore registrate coprono il %(coverage)s%% delle ore pagate: la parte non registrata resta da assegnare.",
    "The resource %(name)s (%(amount)s) is not assigned to any activity.": "La risorsa %(name)s (%(amount)s) non è assegnata a nessuna attività.",
}


class AbcResourceCase(AbcModelCase):
    """Draft version "Model 0" with the Inspection group (manager Quinn, 10 people, 100,000 in January) and its three activities."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.quality = cls._a_user("f204_quality", "cmc_base.group_cmc_responsible", name="Quinn")
        cls.inspection = cls._a_center("Inspection", manager=cls.quality)
        cls.consumables = cls._element("Consumables", "F204CNS")
        cls.direct_charge = cls._a_driver("Direct charge", "F204DC", "intensity")
        cls.square_metres = cls._a_driver("Square metres", "F204M2", "intensity")
        cls._a_cost(cls.inspection, 100000)
        if not cls._contract_ready():
            return  # setUp() names the missing piece, one red per test
        cls.model = cls.draft_model
        cls.inspect = cls._a_process(cls.model, "Inspect", "P-INSP")
        cls.complaints = cls._work("Inspect customer complaints", "A-QUA-01")
        cls.first_lot = cls._work("Inspect the first lot", "A-QUA-02")
        cls.sampling = cls._work("Inspect sample pieces", "A-QUA-03")
        cls.people = cls._resource("Inspection people", "F204QP", cls.inspection, cls.salaries, headcount=10)

    @classmethod
    def _contract_ready(cls):
        return (
            "cmc.abc.model" in cls.env and "cmc.abc.survey" in cls.env and "cmc.abc.survey.line" in cls.env
            and "cost_type" in cls.env["cmc.abc.resource"]._fields
        )

    def setUp(self):
        super().setUp()
        self.assertTrue(self._contract_ready(), "missing contract: cmc.abc.survey, cmc.abc.survey.line, cmc.abc.resource.cost_type")

    # ---- builders ---------------------------------------------------------

    @classmethod
    def _element(cls, name, code):
        return cls.env["cmc.cost.element"].create({"name": name, "code": code, "company_id": cls.company_a.id})

    @classmethod
    def _work(cls, name, code, center=None, model=None, process=None, **vals):
        return cls._a_activity(model or cls.model, process or cls.inspect, name, code, center=center or cls.inspection, **vals)

    @classmethod
    def _resource_vals(cls, name, code, center, elements, **vals):
        return {
            "name": name, "code": code, "company_id": cls.company_a.id, "model_id": cls.model.id, "center_id": center.id,
            "cost_element_ids": [Command.set(elements.ids)], "cost_type": "effort", "driver_basis": "percent", **vals,
        }

    @classmethod
    def _resource(cls, *args, **vals):
        return cls.env["cmc.abc.resource"].create(cls._resource_vals(*args, **vals))

    @classmethod
    def _ledger(cls, center, element, amount, day=JAN_DAY, **vals):
        line = cls._a_cost(center, amount, day)
        line.write({"cmc_cost_element_id": element.id, **vals})
        return line

    @classmethod
    def _supplies(cls):
        """Inspection supplies: 20,000 charged directly to the activities."""
        cls._ledger(cls.inspection, cls.consumables, 20000)
        return cls._resource("Inspection supplies", "F204QS", cls.inspection, cls.consumables, cost_type="non_effort", driver_basis="quantity",
                             driver_id=cls.direct_charge.id)

    @staticmethod
    def _lines(resource, field, shares):
        return [{"resource_id": resource.id, "activity_id": activity.id, field: value} for activity, value in shares.items()]

    def _supplies_lines(self, supplies):
        return self._lines(supplies, "quantity", {self.first_lot: 15000, self.complaints: 5000})

    def _compute(self, lines=(), date_from=JAN_FROM, date_to=JAN_TO, compute=True, **vals):
        """A run of the version, created and computed by the Analyst."""
        run = self.env(user=self.analyst)["cmc.abc.run"].create({
            "name": "FS-0402 run", "company_id": self.company_a.id, "model_id": self.model.id, "date_from": date_from, "date_to": date_to,
            "resource_line_ids": [Command.create(line) for line in lines], **vals,
        })
        if compute:
            run.action_compute()
        return run

    # ---- survey -----------------------------------------------------------

    def _open_surveys(self, model=None, **period):
        """The surveys that the Controller's campaign creates, whatever the button returns."""
        model = model or self.model
        before = self.env["cmc.abc.survey"].search([("model_id", "=", model.id)])
        model.with_user(self.controller).action_cmc_open_surveys(**period)
        return self.env["cmc.abc.survey"].search([("model_id", "=", model.id)]) - before

    def _survey(self, *shares, fill=False):
        """The survey of the Inspection group, written by its Responsible; shares of complaints, first lot, sampling."""
        survey = self._open_surveys().filtered(lambda s: s.resource_id == self.people).with_user(self.quality)
        for activity, share in zip((self.complaints, self.first_lot, self.sampling), shares):
            self._answer(survey, activity).percent = share
        if fill:
            survey.action_cmc_fill()
        return survey

    @staticmethod
    def _answer(survey, activity):
        return survey.line_ids.filtered(lambda line: line.activity_id == activity)

    # ---- readings ---------------------------------------------------------

    @staticmethod
    def _flows(run, resource, activity=None, stage="resource"):
        return run.flow_ids.filtered(
            lambda f: f.stage == stage and f.source_resource_id == resource and (activity is None or f.target_activity_id == activity))

    def _got(self, run, resource, activity=None, stage="resource"):
        return sum(self._flows(run, resource, activity, stage).mapped("amount"))

    def _pool(self, run, activity):
        return run.activity_cost_ids.filtered(lambda row: row.activity_id == activity).resource_cost

    def _assert_pools(self, run, resource, expected):
        for activity, amount in expected.items():
            self.assertAlmostEqual(self._got(run, resource, activity), amount, places=2, msg=activity.name)

    def _assert_reconciled(self, run, in_scope):
        """The cost read from the ledger = activity pools + not assigned, to the cent."""
        self.assertAlmostEqual(run.in_scope_cost, in_scope, places=2)
        self.assertAlmostEqual(run.total_resource_cost + run.unassigned_cost, in_scope, places=2)
        self.assertAlmostEqual(sum(run.activity_cost_ids.mapped("resource_cost")), run.total_resource_cost, places=2)

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - start


@tagged("post_install", "-at_install")
class TestFs0402Resource(AbcResourceCase):
    # ---- US-01: origin in the ledger --------------------------------------

    def test_ac01_cost_of_the_period_from_the_ledger(self):
        # FS-0402 AC-01: the Controller saves nature x center and reads 100,000; other natures, centers and years stay out
        self._ledger(self.inspection, self.consumables, 700)
        self._ledger(self.inspection, self.salaries, 900, date(2028, 1, 15))
        self.people.unlink()
        people = self.env(user=self.controller)["cmc.abc.resource"].create(
            self._resource_vals("Inspection people", "F204QP", self.inspection, self.salaries))
        self.assertAlmostEqual(people.period_cost, 100000.0, places=2)
        self.assertIn(people, self.model.resource_ids)

    def test_ac01_cost_of_another_period(self):
        # FS-0402 AC-01: the period can be the month of a run, not only the validity of the version
        self._ledger(self.inspection, self.salaries, 8000, date(2027, 2, 15))
        self.assertAlmostEqual(self.people._cmc_period_cost(JAN_FROM, JAN_TO)[self.people.id], 100000.0, places=2)
        self.assertAlmostEqual(self.people.period_cost, 108000.0, places=2)

    def test_ac01_more_than_one_origin(self):
        # FS-0402 par. 5.1: the origin is a list of nature x center pairs; each pool row keeps the center it came from
        store, freight = self._a_center("Finished goods store"), self._element("Freight", "F204FRT")
        self._ledger(store, freight, 500)
        self._ledger(store, self.salaries, 9999)
        self.people.origin_ids = [Command.create({"center_id": store.id, "cost_element_ids": [Command.set(freight.ids)]})]
        self.assertAlmostEqual(self.people.period_cost, 100500.0, places=2)
        run = self._compute(self._lines(self.people, "percent", {self.complaints: 100}))
        by_center = {flow.center_id: flow.amount for flow in self._flows(run, self.people)}
        self.assertEqual(by_center, {self.inspection: 100000.0, store: 500.0})

    def test_ac02_same_origin_in_two_resources(self):
        # FS-0402 AC-02: the pair Personnel x Inspection belongs to one resource of the version
        env = self.env(user=self.controller)
        with self._a_refused(MSG_TWICE):
            env["cmc.abc.resource"].create(self._resource_vals("Again", "F204Q2", self.inspection, self.salaries))

    def test_ac02_overlap_through_a_further_origin(self):
        # FS-0402 AC-02: "adds it to another resource": the second pair of a resource is checked as the first
        supplies = self._supplies()
        with self._a_refused(MSG_TWICE):
            supplies.with_user(self.controller).origin_ids = [
                Command.create({"center_id": self.inspection.id, "cost_element_ids": [Command.set(self.salaries.ids)]})]

    def test_ac02_same_origin_in_another_version(self):
        # FS-0402 AC-02: the rule is per version: the next model reads the same ledger
        other = self._a_model("Model 0 bis")
        twin = self._resource("Inspection people", "F204QP", self.inspection, self.salaries, model_id=other.id)
        self.assertEqual(twin.model_id, other)

    def test_measure_is_mandatory_for_measure_and_allocation(self):
        # FS-0402 par. 5.1: a direct measure or an allocation says in which unit it is counted
        for index, basis in enumerate(("quantity", "allocation")):
            with self.subTest(basis=basis), self.assertRaises(ValidationError):
                self._resource("Rent", "F204RX%s" % index, self.inspection, self.consumables, driver_basis=basis)

    def test_advice_space_does_not_follow_people(self):
        # FS-0402 par. 11: an advice on a non-effort resource by % of time; the save goes through
        rent = self._resource("Rent", "F204RNT", self.inspection, self.consumables, cost_type="non_effort")
        self.assertIn(MSG_SPACE, rent.resource_warning or "")
        self.assertFalse(self.people.resource_warning)
        rent.write({"driver_basis": "quantity", "driver_id": self.square_metres.id})
        self.assertFalse(rent.resource_warning)

    def test_advice_trace_before_allocating(self):
        # FS-0402 par. 11: a traced resource driver measured on the center in the validity of the version is preferred to an allocation
        power = self._resource("Power", "F204PWR", self.inspection, self.consumables, cost_type="non_effort", driver_basis="allocation",
                               driver_id=self.square_metres.id)
        self.assertFalse(power.resource_warning)
        meter = self._a_driver("Kilowatt hours", "F204KWH", "intensity")
        meter.write({"assignment": "traced", "use_resource_driver": True})
        self._facts(meter, self.inspection, {JAN_FROM: 1200})
        power.invalidate_recordset(["resource_warning"])
        self.assertIn(MSG_MEASURE, power.resource_warning or "")

    def _facts(self, driver, center, quantities):
        return self.env["cmc.measure.quantity"].create([
            {"driver_id": driver.id, "center_id": center.id, "company_id": self.company_a.id, "date": day, "quantity": qty, "note": "Meter"}
            for day, qty in quantities.items()
        ])

    # ---- US-04: measure, allocation, superfringe --------------------------

    def test_ac10_declared_allocation(self):
        # FS-0402 AC-10: rent 24,000 by 300 and 100 m²: 18,000 and 6,000, a conventional share
        warehouse = self._a_center("Warehouse")
        rental = self._element("Rent", "F204RENT")
        self._ledger(warehouse, rental, 24000)
        store, receive = self._work("Store the products", "A-MAG-01", warehouse), self._work("Receive the goods", "A-MAG-02", warehouse)
        rent = self._resource("Rent", "F204RNT", warehouse, rental, cost_type="non_effort", driver_basis="allocation", driver_id=self.square_metres.id)
        run = self._compute([*self._lines(rent, "quantity", {store: 300, receive: 100}), *self._lines(self.people, "percent", {self.sampling: 100})])
        self._assert_pools(run, rent, {store: 18000.0, receive: 6000.0})
        self.assertEqual(set(self._flows(run, rent).mapped("assignment_mode")), {"allocated"})
        self.assertEqual(set(run.resource_line_ids.filtered(lambda ln: ln.resource_id == rent).mapped("assignment_mode")), {"allocated"})

    def test_ac11_direct_charge_is_traced(self):
        # FS-0402 AC-11: supplies 15,000 / 5,000 measured: traced; with the 10 % of the people the pool of the complaints is 15,000
        supplies = self._supplies()
        self._survey(10, 60, 30, fill=True)
        run = self._compute(self._supplies_lines(supplies))
        self.assertEqual(set(self._flows(run, supplies).mapped("assignment_mode")), {"traced"})
        self.assertAlmostEqual(self._pool(run, self.complaints), 15000.0, places=2)

    def test_ac11_cost_marked_with_the_activity(self):
        # FS-0402 par. 7.1 step 2: the charge can come from the documents: a cost line with its activity is traced, once
        self._ledger(self.inspection, self.salaries, 5000, cmc_activity_id=self.complaints.id)
        self._survey(10, 60, 30, fill=True)
        run = self._compute()
        tag = run.flow_ids.filtered(lambda f: f.stage == "tag")
        self.assertRecordValues(tag, [{"amount": 5000.0, "assignment_mode": "traced", "target_activity_id": self.complaints.id}])
        self.assertAlmostEqual(self._pool(run, self.complaints), 15000.0, places=2)
        self._assert_reconciled(run, 105000.0)

    def test_ac12_resource_without_assignment_stops_the_run(self):
        # FS-0402 AC-12: Telefonia 3,000 has no driver line: the run says which cost would vanish
        phone = self._element("Phone", "F204PHN")
        self._ledger(self.inspection, phone, 3000)
        self._resource("Telefonia", "F204TEL", self.inspection, phone, cost_type="non_effort", driver_basis="quantity", driver_id=self.direct_charge.id)
        run = self._compute(self._lines(self.people, "percent", {self.sampling: 100}), compute=False)
        amount = formatLang(run.env, 3000.0, currency_obj=self.company_a.currency_id)
        with self._a_refused("The resource Telefonia (%s) is not assigned to any activity." % amount):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_ac12_resource_without_cost_does_not_stop(self):
        # FS-0402 AC-12: a resource with nothing in the month of the run has nothing to assign
        self._resource("Telefonia", "F204TEL", self.inspection, self._element("Phone", "F204PHN"), cost_type="non_effort")
        run = self._compute(self._lines(self.people, "percent", {self.sampling: 100}))
        self.assertAlmostEqual(run.total_resource_cost, 100000.0, places=2)

    def _superfringe(self):
        """PC, phones and travel 6,000; Buying (5 people, 39,000) next to Inspection (10 people)."""
        general, buying, kit = self._a_center("General services"), self._a_center("Buying"), self._element("PC, phones, travel", "F204PCT")
        self._ledger(general, kit, 6000)
        self._ledger(buying, self.salaries, 39000)
        orders, chase = self._work("Issue the orders", "A-BUY-01", buying), self._work("Chase the suppliers", "A-BUY-02", buying)
        buyers = self._resource("Buying people", "F204BP", buying, self.salaries, headcount=5)
        fringe = self._resource("PC, phones and travel", "F204SF", general, kit, cost_type="superfringe")
        lines = [*self._lines(self.people, "percent", {self.complaints: 10, self.first_lot: 60, self.sampling: 30}),
                 *self._lines(buyers, "percent", {orders: 75, chase: 25})]
        return fringe, buyers, orders, chase, lines

    def test_ac13_superfringe_follows_the_headcount(self):
        # FS-0402 AC-13: 6,000 on 10 and 5 people: 4,000 to Inspection and 2,000 to Buying, then along their time shares
        fringe, buyers, orders, chase, lines = self._superfringe()
        run = self._compute(lines)
        flows = self._flows(run, fringe)
        for group, amount in ((self.people, 4000.0), (buyers, 2000.0)):
            self.assertAlmostEqual(sum(flows.filtered(lambda f, group=group: f.group_resource_id == group).mapped("amount")), amount, places=2)
        self._assert_pools(run, fringe, {self.complaints: 400.0, self.first_lot: 2400.0, self.sampling: 1200.0, orders: 1500.0, chase: 500.0})
        self.assertAlmostEqual(self._pool(run, self.complaints), 10400.0, places=2)
        self.assertEqual(set(flows.mapped("assignment_mode")), {"allocated"})
        self._assert_reconciled(run, 145000.0)

    def test_ac13_superfringe_without_headcount_is_not_assigned(self):
        # FS-0402 AC-13 / AC-12: no people counted, no group to charge: the cost is not dropped in silence
        fringe, buyers, _orders, _chase, lines = self._superfringe()
        (self.people | buyers).headcount = 0
        run = self._compute(lines, compute=False)
        with self._a_refused("The resource %s (" % fringe.name):
            run.action_compute()

    # ---- US-05: bill of costs ---------------------------------------------

    def test_ac14_bill_of_costs(self):
        # FS-0402 AC-14 (Turney): salaries, charges, postage, phone and sundries of one activity: 9,075 and their shares
        buying = self._a_center("Buying")
        activity = self._work("Issue non-production orders", "A-BUY-03", buying)
        expected = {}
        for index, (name, amount, share) in enumerate((
            ("Wages", 4000, 44.08), ("Social charges", 1200, 13.22), ("Postage", 775, 8.54), ("Phone", 1600, 17.63), ("Sundries", 1500, 16.53),
        )):
            element = self._element(name, "F204B%s" % index)
            self._ledger(buying, element, amount)
            expected[element] = (amount, share)
        bill = self._resource("Buying costs", "F204BC", buying, self.env["cmc.cost.element"].union(*expected))
        run = self._compute([*self._lines(bill, "percent", {activity: 100}), *self._lines(self.people, "percent", {self.sampling: 100})])
        run = run.with_user(self.controller)
        rows = run._cmc_bill_of_costs(activity)
        self.assertAlmostEqual(sum(row["amount"] for row in rows), 9075.0, places=2)
        self.assertEqual({row["cost_element"]: (row["amount"], row["share"]) for row in rows}, expected)
        action = run.activity_cost_ids.filtered(lambda row: row.activity_id == activity).action_cmc_bill_of_costs()
        self.assertEqual(action["res_model"], "cmc.abc.flow")
        flows = run.env["cmc.abc.flow"].search(action["domain"])
        self.assertAlmostEqual(sum(flows.mapped("amount")), 9075.0, places=2)
        self.assertEqual(flows.cost_element_id, self.env["cmc.cost.element"].union(*expected))

    def test_pool_row_opens_its_ledger_lines(self):
        # FS-0402 par. 8.6: every row of a pool opens down to the analytic lines it came from
        self._ledger(self.inspection, self.salaries, 8000, date(2027, 2, 15))
        source = self.env["account.analytic.line"].search([
            ("account_id", "=", self.inspection.id), ("date", ">=", JAN_FROM), ("date", "<=", JAN_TO), ("company_id", "=", self.company_a.id)])
        run = self._compute(self._lines(self.people, "percent", {self.complaints: 40, self.sampling: 60}))
        flow = self._flows(run, self.people, self.complaints)
        action = flow.action_cmc_open_lines()
        self.assertEqual(action["res_model"], "account.analytic.line")
        self.assertEqual(self.env(user=self.analyst)["account.analytic.line"].search(action["domain"]).ids, source.ids)

    # ---- access cost, translations ----------------------------------------

    def test_resource_list_query_count(self):
        # access cost: the cost of the period is one grouped read of the ledger, not one per resource of the list
        def resources(count, tag):
            center = self._a_center("Volume %s" % count)
            elements = self.env["cmc.cost.element"].create([
                {"name": "Nature %s" % i, "code": "F2%s%03d" % (tag, i), "company_id": self.company_a.id} for i in range(count)])
            for element in elements:
                self._ledger(center, element, 10)
            return self.env["cmc.abc.resource"].create([
                self._resource_vals("Resource %s" % i, "V%s%03d" % (tag, i), center, element) for i, element in enumerate(elements)])

        small, big = resources(3, "A"), resources(40, "B")
        few = self._count_queries(lambda: small.read(["name", "period_cost", "resource_warning"]))
        many = self._count_queries(lambda: big.read(["name", "period_cost", "resource_warning"]))
        self.assertAlmostEqual(sum(big.mapped("period_cost")), 400.0, places=2)
        self.assertLessEqual(many, few + 5)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0402 par. 11: the Italian user reads the text of the spec (read from the catalogue, no language needed)
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0402Survey(AbcResourceCase):
    # ---- opening ----------------------------------------------------------

    def test_ac03_campaign_reaches_the_responsible(self):
        # FS-0402 par. 7.1 step 3: one survey per group of people by % of time, addressed to the manager of its center
        self._supplies()
        survey = self._open_surveys()
        self.assertRecordValues(survey, [{
            "resource_id": self.people.id, "center_id": self.inspection.id, "user_id": self.quality.id, "state": "to_fill", "headcount": 10.0,
            "group_name": "Inspection people", "date_from": self.model.date_from, "date_to": self.model.date_to, "company_id": self.company_a.id,
        }])
        self.assertEqual(survey.line_ids.activity_id, self.complaints | self.first_lot | self.sampling)
        self.assertEqual(survey.activity_ids.user_id, self.quality)

    def test_ac03_campaign_opened_twice(self):
        # FS-0402 par. 7.1 step 3: pressing again adds the groups created since, never a second survey of the same period
        self._open_surveys()
        buying = self._a_center("Buying", manager=self.responsible)
        buyers = self._resource("Buying people", "F204BP", buying, self.salaries)
        self.assertEqual(self._open_surveys().resource_id, buyers)

    def test_ac03_center_without_a_manager(self):
        # FS-0402 par. 5.2: the compiler is mandatory: without a manager it is the Controller who opens the campaign
        self._resource("Store people", "F204ST", self._a_center("Store"), self.salaries)
        survey = self._open_surveys().filtered(lambda s: s.resource_id.code == "F204ST")
        self.assertEqual(survey.user_id, self.controller)

    # ---- filling in -------------------------------------------------------

    def test_ac03_survey_drives_the_pools(self):
        # FS-0402 AC-03: 10 / 60 / 30 % filled in by the Responsible: 10,000, 60,000 and 30,000
        survey = self._survey(10, 60, 30, fill=True)
        self.assertEqual(survey.state, "filled")
        self.assertAlmostEqual(survey.total_percent, 100.0, places=2)
        run = self._compute()
        self._assert_pools(run, self.people, {self.complaints: 10000.0, self.first_lot: 60000.0, self.sampling: 30000.0})
        self.assertEqual(set(self._flows(run, self.people).mapped("assignment_mode")), {"traced"})
        self.assertTrue(all(self._flows(run, self.people).mapped("source_note")))

    def test_ac03_unfilled_survey_assigns_nothing(self):
        # FS-0402 AC-03 / AC-12: a draft of the survey is not an answer yet
        self._survey(10, 60, 30)
        run = self._compute(compute=False)
        with self._a_refused("The resource Inspection people ("):
            run.action_compute()

    def test_ac03_survey_of_another_period(self):
        # FS-0402 par. 5.2: a survey speaks for its own period: February's does not assign January
        survey = self._open_surveys(date_from=date(2027, 2, 1), date_to=date(2027, 2, 28))
        for activity, share in ((self.complaints, 50), (self.sampling, 50)):
            self._answer(survey, activity).percent = share
        survey.with_user(self.quality).action_cmc_fill()
        run = self._compute(compute=False)
        with self._a_refused("The resource Inspection people ("):
            run.action_compute()

    def test_ac04_sum_must_be_100(self):
        # FS-0402 AC-04: 10 / 60 / 25 is saved as a draft, not as filled in
        survey = self._survey(10, 60, 25)
        with self._a_refused("The shares add up to 95%: they must be 100%."):
            survey.action_cmc_fill()
        self.assertEqual(survey.state, "to_fill")

    def test_ac05_steps_of_five(self):
        # FS-0402 AC-05: approximately right: 12 % is refused, and the step is a parameter of the version
        line = self._answer(self._survey(), self.complaints)
        with self._a_refused("Use shares in steps of 5%."):
            line.percent = 12
        with self.assertRaises(UserError):
            line.percent = -5
        self.model.survey_step_pct = 1
        line.percent = 12
        self.assertEqual(line.percent, 12)

    def test_ac06_activity_at_80_or_more(self):
        # FS-0402 AC-06: 85 % on one activity hides two; 80 % too ("80 or more"), 75 % is accepted; the threshold is a parameter
        line = self._answer(self._survey(), self.first_lot)
        for share in (85, 80):
            with self.subTest(share=share), self._a_refused("An activity at 80% or more must be split into two activities."):
                line.percent = share
        line.percent = 75
        self.model.survey_max_pct = 90
        line.percent = 85
        self.assertEqual(line.percent, 85)

    def test_filled_survey_is_reopened_to_change(self):
        # FS-0402 AC-04: the 100 % of a filled survey cannot be undone line by line: it is reopened first
        survey = self._survey(10, 60, 30, fill=True)
        with self.assertRaises(UserError):
            self._answer(survey, self.complaints).percent = 20
        survey.action_cmc_reopen()
        self._answer(survey, self.complaints).percent = 20
        self.assertEqual(survey.state, "to_fill")

    def test_survey_read_by_a_run_is_locked(self):
        # plan invariant 4: the shares a computed run has read do not move under it; the reset of the run frees them
        survey = self._survey(10, 60, 30, fill=True)
        run = self._compute()
        with self.assertRaises(UserError):
            survey.action_cmc_reopen()
        run.action_reset_to_draft()
        survey.action_cmc_reopen()
        self.assertEqual(survey.state, "to_fill")

    def test_hand_lines_win_over_the_survey(self):
        # FS-0402 par. 5.3: a line typed by the Analyst on the run replaces the survey of that resource, it does not add to it
        self._survey(10, 60, 30, fill=True)
        run = self._compute(self._lines(self.people, "percent", {self.complaints: 100}))
        self._assert_pools(run, self.people, {self.complaints: 100000.0, self.first_lot: 0.0})

    def test_previous_shares_are_proposed(self):
        # FS-0402 par. 5.2: the next survey shows and proposes the shares of the one before
        self._survey(10, 60, 30, fill=True).with_user(self.controller).action_cmc_approve()
        survey = self._open_surveys(date_from=date(2028, 1, 1), date_to=date(2028, 12, 31))
        self.assertEqual({line.activity_id: (line.previous_percent, line.percent) for line in survey.line_ids},
                         {self.complaints: (10, 10), self.first_lot: (60, 60), self.sampling: (30, 30)})

    def test_previous_shares_across_versions(self):
        # FS-0402 par. 5.2 / FS-0412: in a new version of the model the shares are found through the origin of the activity
        self._survey(10, 60, 30, fill=True)
        new = self._a_new_version(self.model)
        survey = self._open_surveys(model=new)
        self.assertEqual({line.activity_id.origin_id: line.previous_percent for line in survey.line_ids},
                         {self.complaints: 10, self.first_lot: 60, self.sampling: 30})

    # ---- roles ------------------------------------------------------------

    def test_role_responsible_fills_only_his_center(self):
        # FS-0402 par. 3: Quinn sees and writes the survey of Inspection; the one of Buying is Mario's
        buying = self._a_center("Buying", manager=self.responsible)
        self._work("Issue the orders", "A-BUY-01", buying)
        self._resource("Buying people", "F204BP", buying, self.salaries)
        surveys = self._open_surveys()
        mine = surveys.filtered(lambda s: s.center_id == self.inspection)
        other = surveys - mine
        env = self.env(user=self.quality)
        self.assertEqual(env["cmc.abc.survey"].search([]), mine)
        self.assertEqual(env["cmc.abc.survey.line"].search([]), mine.line_ids)
        self.assertEqual(mine.with_user(self.quality).line_ids.mapped("activity_id.name"), mine.line_ids.mapped("activity_id.name"))
        with self.assertRaises(AccessError):
            other.line_ids.with_user(self.quality).percent = 50
        with self.assertRaises(AccessError):
            other.with_user(self.quality).action_cmc_fill()

    def test_role_responsible_writes_the_answers_only(self):
        # FS-0402 par. 5.2: share, ideal driver and object code are his; group, compiler, lines and approval are not
        survey = self._survey(10, 60, 30)
        line = self._answer(survey, self.complaints)
        line.write({"ideal_driver": "Complaints received", "ideal_object_code": "C"})
        self.assertEqual(line.ideal_object_code, "C")
        for label, edit in (
            ("compiler", lambda: survey.write({"user_id": self.responsible.id})),
            ("previous", lambda: line.write({"previous_percent": 99})),
            ("activity", lambda: line.write({"activity_id": self.sampling.id})),
            ("delete", lambda: survey.unlink()),
            ("state", lambda: survey.write({"state": "filled"})),
            ("approve", lambda: survey.action_cmc_approve()),
            ("campaign", lambda: self.model.with_user(self.quality).action_cmc_open_surveys()),
        ):
            with self.subTest(edit=label), self.assertRaises(UserError):
                edit()

    def test_role_responsible_sees_no_amount(self):
        # FS-0402 par. 3 and 15: the survey asks for shares: no money field on it, no way to the cost of the groups or of the activities
        survey = self._survey(10, 60, 30, fill=True)
        run = self._compute()
        for name in ("cmc.abc.survey", "cmc.abc.survey.line"):
            self.assertFalse([field.name for field in self.env[name]._fields.values() if field.type == "monetary"], name)
        self.assertEqual(survey.group_name, "Inspection people")
        # the pools of his own centre are open to him by FS-0404 par. 3 (DL-441, DL-459); the groups and their shares are not
        for records, field in ((self.people, "period_cost"), (run.resource_line_ids, "percent"), (run.result_ids, "amount")):
            with self.subTest(model=records._name), self.assertRaises(AccessError):
                records.with_user(self.quality).check_access("read")
                records.with_user(self.quality).read([field])

    def test_role_direction_consults(self):
        # FS-0402 par. 3: Direction reads surveys and bill of costs; it inherits the Responsible profile, not his answers
        survey = self._survey(10, 60, 30)
        run = self._compute(self._lines(self.people, "percent", {self.first_lot: 60, self.sampling: 40})).with_user(self.direction)
        self.assertEqual(survey.with_user(self.direction).total_percent, 100.0)
        self.assertAlmostEqual(sum(row["amount"] for row in run._cmc_bill_of_costs(self.first_lot)), 60000.0, places=2)
        with self.assertRaises(AccessError):
            survey.line_ids[:1].with_user(self.direction).percent = 20
        with self.assertRaises(AccessError):
            survey.with_user(self.direction).action_cmc_approve()

    def test_role_analyst_prepares_controller_opens_and_approves(self):
        # FS-0402 par. 3: the Analyst prepares a survey and enters the drivers; campaign and approval are the Controller's
        survey = self.env(user=self.analyst)["cmc.abc.survey"].create({
            "name": "Times 2027", "resource_id": self.people.id, "model_id": self.model.id, "user_id": self.quality.id,
            "date_from": self.model.date_from, "date_to": self.model.date_to,
        })
        self.assertEqual(survey.line_ids.activity_id, self.complaints | self.first_lot | self.sampling)
        for activity, share in ((self.complaints, 10), (self.first_lot, 60), (self.sampling, 30)):
            self._answer(survey, activity).percent = share
        survey.action_cmc_fill()
        with self.assertRaises(AccessError):
            survey.action_cmc_approve()
        with self.assertRaises(AccessError):
            self.model.with_user(self.analyst).action_cmc_open_surveys()
        survey.with_user(self.controller).action_cmc_approve()
        self.assertEqual(survey.state, "approved")
        with self.assertRaises(UserError):
            survey.with_user(self.quality).action_cmc_reopen()

    def test_other_company_sees_no_survey(self):
        # plan: company rule on every new model
        survey = self._open_surveys()
        company_b = self.env["res.company"].create({"name": "CMC F2-04 surveys B"})
        user_b = self._a_user("f204_survey_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=user_b, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        self.assertTrue(survey.line_ids)
        self.assertFalse(env_b["cmc.abc.survey"].search([("id", "in", survey.ids)]))
        self.assertFalse(env_b["cmc.abc.survey.line"].search([("id", "in", survey.line_ids.ids)]))

    # ---- access cost ------------------------------------------------------

    def test_survey_create_query_count(self):
        # access cost: the surveys of all the groups are prepared together (22 groups about as 2); the to-do of each compiler is core's own cost
        def survey_vals(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            process = self._a_process(model)
            vals = []
            for index in range(count):
                center = self._a_center("Group %s of %s" % (index, count), manager=self.quality)
                self._work("Do work %s" % index, "W%03d" % index, center, model, process)
                group = self._resource("Group %s" % index, "G%03d" % index, center, self.salaries, model_id=model.id)
                vals.append({"name": "Times", "resource_id": group.id, "model_id": model.id, "user_id": self.quality.id,
                             "date_from": model.date_from, "date_to": model.date_to})
            return vals

        Survey = self.env(user=self.analyst)["cmc.abc.survey"]
        small, big = survey_vals(2, 2032), survey_vals(22, 2033)
        few = self._count_queries(lambda: Survey.create(small))
        many = self._count_queries(lambda: Survey.create(big))
        self.assertEqual(len(Survey.search([("model_id", "=", big[0]["model_id"])]).line_ids), 22)
        self.assertLess(many - few, 60)


@tagged("post_install", "-at_install")
class TestFs0402Timesheet(AbcResourceCase):
    """Par. 8.4: Buying, 39,000 in the quarter (13,000 a month), 936 paid hours (312 a month)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls._contract_ready():
            return
        cls.people.active = False  # the quarter is about Buying only
        cls.hour = cls.env.ref("uom.product_uom_hour")
        cls.buying = cls._a_center("Buying")
        for day in QUARTER:
            cls._ledger(cls.buying, cls.salaries, 13000, day)
        cls.orders = cls._work("Issue the purchase orders", "A-BUY-01", cls.buying)
        cls.chase = cls._work("Chase the suppliers", "A-BUY-02", cls.buying)
        cls.qualify = cls._work("Qualify the suppliers", "A-BUY-03", cls.buying)
        cls.paid_hours = cls._a_driver("Paid hours", "F204PH", "duration")
        cls._paid(cls.buying, 312)
        cls.buyers = cls._resource("Buying people", "F204BP", cls.buying, cls.salaries, headcount=3, driver_basis="timesheet",
                                   paid_hours_driver_id=cls.paid_hours.id)

    @classmethod
    def _paid(cls, center, hours):
        return cls.env["cmc.measure.quantity"].create([
            {"driver_id": cls.paid_hours.id, "center_id": center.id, "company_id": cls.company_a.id, "date": day.replace(day=1), "quantity": hours,
             "note": "Payroll"}
            for day in QUARTER
        ])

    @classmethod
    def _hours(cls, activity, hours, center=None, amount=0.0, uom=None, day=QUARTER[1], **vals):
        """Hours of the group as an analytic line in a time unit."""
        return cls.env["account.analytic.line"].create({
            "name": "F2-04 hours", "account_id": (center or cls.buying).id, "company_id": cls.company_a.id, "date": day, "unit_amount": hours,
            "product_uom_id": (uom or cls.hour).id, "amount": -amount, "cmc_activity_id": activity.id if activity else False, **vals,
        })

    def _quarter(self, *lines, **vals):
        return self._compute(lines, date_from=JAN_FROM, date_to=MAR_TO, **vals)

    def _split(self, orders, chase, qualify):
        return {self.orders: orders, self.chase: chase, self.qualify: qualify}

    def _record(self, *hours):
        for activity, qty in zip((self.orders, self.chase, self.qualify), hours):
            self._hours(activity, qty)

    def test_ac07_hours_drive_the_pools(self):
        # FS-0402 AC-07: 600 / 200 / 100 h on 936 paid (96.2 %): the whole 39,000 on the three activities, no warning
        self._record(600, 200, 100)
        run = self._quarter()
        self._assert_pools(run, self.buyers, self._split(26000.0, 8666.67, 4333.33))
        self.assertNotIn("paid hours", run.compute_warning or "")
        self.assertEqual(set(self._flows(run, self.buyers).mapped("assignment_mode")), {"traced"})
        self.assertAlmostEqual(sum(self._flows(run, self.buyers, self.orders).mapped("driver_qty")), 600.0, places=2)
        self.assertAlmostEqual(run.unassigned_cost, 0.0, places=2)
        self._assert_reconciled(run, 39000.0)

    def test_ac07_amount_of_the_hours_is_not_a_cost(self):
        # FS-0402 AC-07 / plan invariant 1: payroll is already on the center: hours valued at 30 / h must not enter a second time
        for activity, qty in self._split(600, 200, 100).items():
            self._hours(activity, qty, amount=qty * 30)
        run = self._quarter()
        self._assert_pools(run, self.buyers, self._split(26000.0, 8666.67, 4333.33))
        self.assertFalse(run.flow_ids.filtered(lambda f: f.stage == "tag"))
        self._assert_reconciled(run, 39000.0)

    def test_ac07_units_and_perimeter_of_the_hours(self):
        # FS-0402 AC-07: days are converted; other months, other centers and quantities that are not time are not hours of the group
        self._hours(self.orders, 75, uom=self.env.ref("uom.product_uom_day"))
        self._record(0, 200, 100)
        self._hours(self.chase, 500, day=date(2027, 4, 15))
        self._hours(self.chase, 500, center=self.inspection)
        self._hours(self.chase, 500, uom=self.env.ref("uom.product_uom_unit"))
        self._assert_pools(self._quarter(), self.buyers, self._split(26000.0, 8666.67, 4333.33))

    def test_ac07_project_timesheets_of_the_group(self):
        # FS-0402 US-03: the hours really logged sit on a project: the group is the center of the employee, their value is not a cost
        if "hr.employee" not in self.env or "cmc_center_id" not in self.env["hr.employee"]._fields:
            self.skipTest("the timesheet bridge is not installed")
        project = self.env["project.project"].create({"name": "Internal work", "company_id": self.company_a.id, "allow_timesheets": True})
        employee = self.env["hr.employee"].create({"name": "F2-04 buyer", "company_id": self.company_a.id, "hourly_cost": 30.0})
        employee.cmc_center_id = self.buying
        self.env["account.analytic.line"].create([
            {"name": "Work", "project_id": project.id, "employee_id": employee.id, "unit_amount": qty, "date": QUARTER[1], "cmc_activity_id": activity.id}
            for activity, qty in self._split(600, 200, 100).items()
        ])
        run = self._quarter()
        self._assert_pools(run, self.buyers, self._split(26000.0, 8666.67, 4333.33))
        self._assert_reconciled(run, 39000.0)
        self.assertNotIn("F2-04 buyer", " ".join(note or "" for note in run.flow_ids.mapped("source_note")))

    def test_ac08_low_coverage_leaves_a_part_unassigned(self):
        # FS-0402 AC-08: 800 h on 936 (85.5 %): 41.67 a paid hour; the 136 h nobody recorded stay in sight, not spread
        self._record(500, 200, 100)
        run = self._quarter()
        self.assertIn("The recorded hours cover 85.5% of the paid hours: the part not recorded stays to be assigned.", run.compute_warning or "")
        self._assert_pools(run, self.buyers, self._split(20833.33, 8333.33, 4166.67))
        self.assertAlmostEqual(self._got(run, self.buyers, stage="unassigned"), 5666.67, places=2)
        self.assertAlmostEqual(sum(self._flows(run, self.buyers, stage="unassigned").mapped("driver_qty")), 136.0, places=2)
        self.assertAlmostEqual(run.unassigned_cost, 5666.67, places=2)
        self._assert_reconciled(run, 39000.0)

    def test_ac08_threshold_is_a_parameter(self):
        # FS-0402 par. 6: with a minimum of 85 % the same hours are enough: everything is spread
        self.model.coverage_min_pct = 85
        self._record(500, 200, 100)
        run = self._quarter()
        self.assertNotIn("paid hours", run.compute_warning or "")
        self._assert_pools(run, self.buyers, self._split(24375.0, 9750.0, 4875.0))

    def test_ac08_no_paid_hours_no_judgement(self):
        # FS-0402 AC-08: without the measure of the paid hours the coverage is unknown: the recorded hours take the whole cost
        self.buyers.paid_hours_driver_id = False
        self._record(500, 200, 100)
        run = self._quarter()
        self._assert_pools(run, self.buyers, self._split(24375.0, 9750.0, 4875.0))

    def test_ac09_hours_without_activity(self):
        # FS-0402 AC-09: 20 h of 920 have no activity: 847.83 to be classified, listed, not on the activities
        self._record(600, 200, 100)
        lines = self._hours(False, 15) | self._hours(False, 5)
        run = self._quarter()
        self._assert_pools(run, self.buyers, self._split(25434.78, 8478.26, 4239.13))
        self.assertAlmostEqual(self._got(run, self.buyers, stage="unclassified"), 847.83, places=2)
        self.assertAlmostEqual(sum(self._flows(run, self.buyers, stage="unclassified").mapped("driver_qty")), 20.0, places=2)
        self.assertAlmostEqual(run.unassigned_cost, 847.83, places=2)
        self._assert_reconciled(run, 39000.0)
        action = run.action_cmc_unclassified_hours()
        self.assertEqual(action["res_model"], "account.analytic.line")
        self.assertEqual(self.env(user=self.analyst)["account.analytic.line"].search(action["domain"]), lines)

    def test_ac09_hours_of_a_foreign_activity(self):
        # FS-0402 AC-09 / DL-376: an activity that is not in the version, nor the origin of one, cannot receive cost here
        foreign = self.env["cmc.abc.activity"].create({"name": "Free work", "code": "F204FREE", "company_id": self.company_a.id})
        self._record(600, 200, 100)
        lines = self._hours(foreign, 20)
        run = self._quarter()
        self.assertAlmostEqual(self._got(run, self.buyers, stage="unclassified"), 847.83, places=2)
        self.assertEqual(self.env(user=self.analyst)["account.analytic.line"].search(run.action_cmc_unclassified_hours()["domain"]), lines)

    def test_ac09_superfringe_follows_the_group_to_the_end(self):
        # FS-0402 AC-13 with AC-08: the part of the group nobody recorded takes its superfringe with it: nothing is lost
        general, kit = self._a_center("General services"), self._element("PC, phones, travel", "F204PCT")
        self._ledger(general, kit, 936)
        fringe = self._resource("PC, phones and travel", "F204SF", general, kit, cost_type="superfringe")
        self._record(500, 200, 100)
        run = self._quarter()
        self._assert_pools(run, fringe, self._split(500.0, 200.0, 100.0))
        self.assertAlmostEqual(self._got(run, fringe, stage="unassigned"), 136.0, places=2)
        self._assert_reconciled(run, 39936.0)

    def test_hours_follow_the_new_version(self):
        # DL-376: hours marked with the activity of Model 0 enter the run of its copy through the origin
        self._record(600, 200, 100)
        self.model = self._a_new_version(self.model)
        copies = {activity.origin_id: activity for activity in self.model.activity_ids}
        run = self._quarter()
        buyers = self.model.resource_ids.filtered(lambda r: r.code == "F204BP")
        self.assertAlmostEqual(self._got(run, buyers, copies[self.orders]), 26000.0, places=2)
        self.assertFalse(run.flow_ids.filtered(lambda f: f.stage == "unclassified"))

    def test_compute_query_count(self):
        # access cost: hours, paid hours and costs are grouped reads over all the groups, not one round per group (20 more groups)
        def groups(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            process = self._a_process(model)
            for index in range(count):
                center = self._a_center("Group %s of %s" % (index, count))
                self._ledger(center, self.salaries, 1000)
                self._paid(center, 10)
                activity = self._work("Do work %s" % index, "W%03d" % index, center, model, process)
                self._resource("Group %s" % index, "G%03d" % index, center, self.salaries, model_id=model.id, driver_basis="timesheet",
                               paid_hours_driver_id=self.paid_hours.id)
                self._hours(activity, 10, center=center)
            return self._quarter(compute=False, model_id=model.id)

        small, big = groups(2, 2032), groups(22, 2033)
        few, many = self._count_queries(small.action_compute), self._count_queries(big.action_compute)
        self.assertAlmostEqual(big.in_scope_cost, 22000.0, places=2)
        self.assertLess(many - few, 20)


@tagged("post_install", "-at_install")
class TestFs0402ActivityPlan(AbcResourceCase):
    """Par. 5.4: an analytic plan "Activities" is one more way to fill ``cmc_activity_id``, never a second place the engine reads."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls._contract_ready():
            return
        plan = cls.env["account.analytic.plan"].create({"name": "F2-04 Activities"})
        cls.column = plan._column_name()
        cls.acc_complaints, cls.acc_sampling = cls.env["account.analytic.account"].create([
            {"name": name, "plan_id": plan.id, "company_id": cls.company_a.id} for name in ("Complaints", "Sampling")])
        cls.complaints.analytic_account_id = cls.acc_complaints
        cls.sampling.analytic_account_id = cls.acc_sampling

    def test_account_of_the_plan_marks_the_activity(self):
        # FS-0402 par. 5.4: the entry of the plan chosen on the line is the ABC activity, and follows a correction
        line = self._ledger(self.inspection, self.salaries, 5000, **{self.column: self.acc_complaints.id})
        self.assertEqual(line.cmc_activity_id, self.complaints)
        line[self.column] = self.acc_sampling
        self.assertEqual(line.cmc_activity_id, self.sampling)

    def test_activity_given_by_hand_wins(self):
        # FS-0402 par. 5.4: one source of truth: an activity written together with the account is kept
        line = self._ledger(self.inspection, self.salaries, 5000, cmc_activity_id=self.first_lot.id, **{self.column: self.acc_complaints.id})
        self.assertEqual(line.cmc_activity_id, self.first_lot)

    def test_line_with_center_and_activity_counts_once(self):
        # plan invariant 1: center on one plan, activity on the other: one line, one cost
        self._ledger(self.inspection, self.salaries, 5000, **{self.column: self.acc_complaints.id})
        run = self._compute(self._lines(self.people, "percent", {self.sampling: 100}))
        self.assertAlmostEqual(self._pool(run, self.complaints), 5000.0, places=2)
        self.assertAlmostEqual(self._pool(run, self.sampling), 100000.0, places=2)
        self._assert_reconciled(run, 105000.0)

    def test_account_shared_by_the_versions(self):
        # DL-376: the plan has one entry per activity, not one per version: the copy keeps it and receives the cost
        new = self._a_new_version(self.model)
        copy = new.activity_ids.filtered(lambda a: a.origin_id == self.complaints)
        self.assertEqual(copy.analytic_account_id, self.acc_complaints)
        self._ledger(self.inspection, self.salaries, 5000, **{self.column: self.acc_complaints.id})
        people = new.resource_ids.filtered(lambda r: r.code == "F204QP")
        self.model = new
        run = self._compute(self._lines(people, "percent", {new.activity_ids.filtered(lambda a: a.origin_id == self.sampling): 100}))
        self.assertAlmostEqual(self._pool(run, copy), 5000.0, places=2)

    def test_one_account_one_activity_in_a_version(self):
        # FS-0402 par. 5.4: two activities of a version on one entry would leave the choice to chance
        with self.assertRaises(ValidationError):
            self.first_lot.analytic_account_id = self.acc_complaints


@tagged("post_install", "-at_install")
class TestFs0402Conservation(AbcResourceCase):
    def _example(self):
        """Par. 8.1 with the network behind it: 120,000 in, products P1 and P2 out."""
        supplies = self._supplies()
        self._survey(10, 60, 30, fill=True)
        edges = [
            Command.create({"activity_id": activity.id, "cost_object_id": obj.id, "driver_qty": qty})
            for activity in (self.complaints, self.first_lot) for obj, qty in ((self.obj_p1, 1), (self.obj_p2, 2))
        ]
        return self._compute(self._supplies_lines(supplies), line_ids=edges)

    def _check(self, run):
        return next((row for row in run._cmc_checks() if row["code"] == "resources"), None)

    def test_ac15_resources_equal_pools(self):
        # FS-0402 AC-15 and par. 8.2: 15,000 + 75,000 + 30,000 = 120,000; the check is green with difference 0.00
        run = self._example()
        for activity, amount in ((self.complaints, 15000.0), (self.first_lot, 75000.0), (self.sampling, 30000.0)):
            self.assertAlmostEqual(self._pool(run, activity), amount, places=2)
        self._assert_reconciled(run, 120000.0)
        check = self._check(run)
        self.assertEqual(check and check["status"], "ok")
        for key, amount in (("expected", 120000.0), ("actual", 120000.0), ("difference", 0.0)):
            self.assertAlmostEqual(check[key], amount, places=2)

    def test_ac15_check_counts_what_is_not_assigned(self):
        # FS-0402 AC-15: a nature no resource holds is part of "not assigned": the check still closes, the amount is in sight
        self._ledger(self.inspection, self._element("Phone", "F204PHN"), 700)
        run = self._example()
        self.assertAlmostEqual(run.unassigned_cost, 700.0, places=2)
        check = self._check(run)
        self.assertAlmostEqual(check["expected"], 120700.0, places=2)
        self.assertAlmostEqual(check["difference"], 0.0, places=2)

    def test_ac15_conserved_down_to_the_objects(self):
        # plan invariant 1: resources = objects + sustaining + unused capacity + unallocated activities, to the cent
        run = self._example()
        self.assertAlmostEqual(run.total_object_cost, 90000.0, places=2)
        self.assertAlmostEqual(run.unallocated_amount, 30000.0, places=2)
        self.assertAlmostEqual(
            run.total_object_cost + run.sustaining_cost + run.unused_capacity_cost + run.unallocated_amount, run.total_resource_cost, places=2)

    def test_ac15_cents_are_not_lost(self):
        # plan invariant 1: 100.01 in thirds: the cent goes to somebody, the total does not move
        kit = self._element("Kit", "F204KIT")
        self._ledger(self.inspection, kit, 100.01)
        tools = self._resource("Tools", "F204TLS", self.inspection, kit, cost_type="non_effort", driver_basis="allocation", driver_id=self.square_metres.id)
        run = self._compute([
            *self._lines(tools, "quantity", {self.complaints: 1, self.first_lot: 1, self.sampling: 1}),
            *self._lines(self.people, "percent", {self.sampling: 100}),
        ])
        self.assertAlmostEqual(self._got(run, tools), 100.01, places=2)
        self._assert_reconciled(run, 100100.01)


@tagged("post_install", "-at_install")
class TestFs0402NoVersion(Abc2Case):
    """Plan invariant 3: a company without a model version keeps its figures, its messages and its freedom."""

    def test_figures_do_not_change(self):
        # DL-366: the WP-07 network to the cent; the hours on the center carry no cost and move nothing
        self.env_a["account.analytic.line"].create({
            "name": "Hours", "account_id": self.z.id, "company_id": self.company_a.id, "date": D_MID, "unit_amount": 50, "amount": 0.0,
            "product_uom_id": self.env.ref("uom.product_uom_hour").id, "cmc_activity_id": self.setup.id,
        })
        run = self._main_run()
        for obj, amount in ((self.obj_p1, 7758.0), (self.obj_p2, 5172.0), (self.obj_c1, 700.0), (self.obj_c2, 300.0)):
            self.assertAlmostEqual(self._res(run, obj).amount, amount, places=2)
        self.assertRecordValues(run, [{
            "in_scope_cost": 17000.0, "total_resource_cost": 16500.0, "unassigned_cost": 0.0, "unused_capacity_cost": 1070.0, "sustaining_cost": 2000.0,
        }])

    def test_valued_hours_keep_their_direct_charge(self):
        # DL-366: outside a version a valued line marked with an activity is still a direct charge, whatever its unit
        self.env_a["account.analytic.line"].create({
            "name": "Valued hours", "account_id": self.z.id, "company_id": self.company_a.id, "date": D_MID, "unit_amount": 10, "amount": -300.0,
            "product_uom_id": self.env.ref("uom.product_uom_hour").id, "cmc_activity_id": self.setup.id, "cmc_cost_element_id": self.sal.id,
        })
        self.assertAlmostEqual(self._act(self._main_run(), self.setup).resource_cost, 3700.0, places=2)

    def test_resource_left_out_does_not_stop_the_run(self):
        # DL-366: "every resource must be assigned" is a rule of the versions
        run = self._main_run(resource_lines=[line for line in self._resource_lines() if line["resource_id"] != self.r3.id])
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(run.total_resource_cost, 12500.0, places=2)

    def test_resource_without_the_new_data_is_saved(self):
        # DL-366: no unit asked, and the overlap keeps its message of today
        self.assertFalse(self.r1.driver_id)
        Resource = self.env_a["cmc.abc.resource"]
        with self.assertRaises(ValidationError) as caught:
            Resource.create({"name": "Z again", "code": "WP07RX", "center_id": self.z.id, "cost_element_ids": [Command.set(self.sal.ids)]})
        self.assertIn("both cover cost of", str(caught.exception))
        other = self._center(self.env_a, "WP07 T", self.company_a)
        self.assertTrue(Resource.create({"name": "T", "code": "WP07RT", "center_id": other.id, "driver_basis": "quantity"}))
