"""FS-0405 - practical capacity, the three rates and the cost of the unused capacity, inside a model version.

CONTRACT (names in ``AbcRunCase.CONTRACT``)
- ``cmc.abc.capacity.sheet``: the capacity of one activity OR one resource of a model version (one sheet each). Quantities and spending cover
  ``period_months`` months (default 1); a run scales them to its own months. ``practical_method`` percent (default; ``practical_percent`` from the
  company) / peak (highest month of the activity driver over ``res.company.cmc_peak_months`` before the start of the version) / manual
  (``manual_reason`` mandatory). ``capacity_budget``: proposed from the planned quantities of ``budget_version_id``, editable. ``budget_cost`` empty:
  the reference spending is the actual one. ``rate_historical`` / ``rate_budget`` / ``rate_practical`` = cost / quantity (practical: budget cost, or the
  historical one, on the practical capacity). ``responsibility_id`` -> ``cmc.responsibility.center`` (owner of the unused capacity).
  ``unused_assignment`` owner (default) / driver (refused). ``extra_reason`` none / indivisible / growth / quality / seasonality / peak, with ``peak_qty``
  and ``peak_object_ids`` (customers or segments, equal parts).
- ``run.rate_type`` practical (default) / budget / historical. An activity without a sheet and without a capacity line is charged on the actual
  quantity, as today; a sheet whose practical capacity is zero blocks the compute.
- ``cmc.abc.activity.cost``: ``total_cost`` = actual cost; ``supplied_cost`` = reference spending; ``charged_cost`` + ``unused_cost`` = ``supplied_cost``
  (+ ``volume_variance`` when the rate is not the practical one); ``unused_cost`` = ``unused_planned_cost`` (practical - peak - budget volume)
  + ``unused_unplanned_cost``, neither ever negative; no budget volume: all planned. ``utilization_rate`` in percent of the practical capacity.
  Variances are signed, positive = favourable: ``spending_variance`` = supplied - actual; ``volume_variance`` = charged - supplied.
  Same totals on the run. Flow stages ``spending_variance`` / ``volume_variance`` carry minus the variance, ``peak`` the cost held for a segment.
- Above the practical capacity (version only, typed capacity line included): a warning in ``compute_warning``, no unused capacity, the whole
  supplied cost to the objects.
- ``result.capacity_cost``: peak capacity held for that customer or segment and not used, included in ``amount``; ``run.segment_capacity_cost`` = its total.
- ``rate_note`` ("rate not at practical capacity") on run, results and activity costs, and in the title or subtitle of the reclassified report.
- ``cmc.abc.cam.report`` / ``cmc.abc.cam.line``: hours of a resource by CAM-I state on the theoretical capacity. ``total_cost`` is read from the ledger.
  States productive / non_productive / idle; reasons waiting, setup, maintenance, scrap, testing, training / policy, not_marketable, marketable;
  ``assignment`` products / customer / research / management (default: products, and management for idle).
- Actions ``cmc_abc.action_cmc_abc_unused_capacity`` (on ``cmc.abc.activity.cost``), ``action_cmc_abc_capacity_sheet``, ``action_cmc_abc_cam_report``.
"""

from datetime import date
from pathlib import Path

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tools import formatLang
from odoo.tools.safe_eval import safe_eval

from .a_common import AbcModelCase
from .a_engine_common import AbcRunCase

SHEET = "cmc.abc.capacity.sheet"
RATE_NOTE = "rate not at practical capacity"
MSG_USED = "Model used by confirmed runs: create a new version."
MSG_REASON = "Indicate why the practical capacity is entered by hand."
MSG_OWNER = "The unused capacity goes to the owner of the capacity, not to the products."
MSG_PEAK = "Indicate the customers or the segments that make the peak capacity necessary."
MSG_MISSING = "The practical capacity of %s is missing."
MSG_OVER = "The usage of %(name)s is %(percent)s%% (over 100%%): review the estimate of the practical capacity or of the times."
MSG_MONTHLY = "An actual monthly rate mixes spending, volume and productivity: use it for comparison only."
ITALIAN = {
    MSG_REASON: "Indica perché la capacità pratica è inserita a mano.",
    MSG_OWNER: "La capacità inutilizzata va al titolare della capacità, non ai prodotti.",
    MSG_PEAK: "Indica i clienti o i segmenti che rendono necessaria la capacità di picco.",
    MSG_MISSING: "Manca la capacità pratica di %s.",
    MSG_OVER: "L'utilizzo di %(name)s è %(percent)s%% (oltre il 100%%): rivedi la stima della capacità pratica o dei tempi.",
    MSG_MONTHLY: "Una tariffa effettiva mensile mescola spesa, volume e produttività: usala solo per confronto.",
    RATE_NOTE: "tariffa non a capacità pratica",
}


class CapacityCase(AbcRunCase):
    @classmethod
    def _e_build(cls):
        cls.model = cls._a_model("Order desk", year=2028)
        cls.sales_direction, cls.division_a = cls.env["cmc.responsibility.center"].create([
            {"name": name, "owner_id": cls.direction.id, "company_id": cls.company_a.id} for name in ("Sales direction", "Division A")
        ])

    @classmethod
    def _sheet(cls, target, user=None, **vals):
        """The capacity sheet of an activity or a resource, by the Controller."""
        field = "activity_id" if target._name == "cmc.abc.activity" else "resource_id"
        return cls.env(user=user or cls.controller)[SHEET].create({"model_id": target.model_id.id, field: target.id, **vals})

    def _k1(self, cost=273600, **vals):
        """Kaplan & Cooper K1: budget 280,000 for 4,000 orders, practical capacity 5,000, last year 250,000 for 3,500."""
        desk = self._e_desk(cost=cost, model=self.model)
        desk.sheet = self._sheet(desk.activity, **{
            "practical_method": "manual", "manual_reason": "Ten people, 500 orders each", "capacity_practical": 5000, "capacity_budget": 4000,
            "budget_cost": 280000, "historical_qty": 3500, "historical_cost": 250000, "responsibility_id": self.sales_direction.id, **vals,
        })
        return desk

    def _k1_run(self, desk, quantities=(2850, 950), **vals):
        return self._e_compute(self._e_desk_run_vals(desk, quantities, **vals))

    def _objects_charged(self, run, desk):
        flows = self._e_flows(run, "object").filtered(lambda f: f.source_activity_id == desk.activity)
        return sum(flows.mapped("amount"))


@tagged("post_install", "-at_install")
class TestFs0405Sheet(CapacityCase):
    # ---- practical capacity -----------------------------------------------

    def test_ac01_percent_of_theoretical(self):
        # FS-0405 AC-01: 20 people x 10,560 minutes = 211,200; 75 % of it is 158,400
        desk = self._e_desk("Handle the goods", "EW", model=self.model)
        sheet = self._sheet(desk.resource, capacity_theoretical=211200, practical_percent=75)
        self.assertEqual(sheet.practical_method, "percent")
        self.assertAlmostEqual(sheet.capacity_practical, 158400.0, places=2)
        self.assertEqual(sheet.company_id, self.company_a)

    def test_ac01_default_percent_is_the_one_of_the_company(self):
        # FS-0405 par. 6: 80 % unless the company says otherwise (Turney uses 75)
        desk = self._e_desk("Handle the goods", "EW", model=self.model)
        self.assertAlmostEqual(self._sheet(desk.activity, capacity_theoretical=1000).capacity_practical, 800.0, places=2)
        self.company_a.cmc_practical_capacity_percent = 75
        self.assertAlmostEqual(self._sheet(desk.resource, capacity_theoretical=1000).capacity_practical, 750.0, places=2)

    def test_ac02_peak_month(self):
        # FS-0405 AC-02: the highest month of the twelve before the version is 5,000 orders; plans and older months do not count
        desk = self._e_desk(model=self.model)
        for month, first, second in ((3, 2500, 1500), (9, 3000, 2000), (12, 3500, 700)):
            self._e_fact(desk.driver, first, date(2027, month, 1), desk.first)
            self._e_fact(desk.driver, second, date(2027, month, 1), desk.second)
        self._e_fact(desk.driver, 9000, date(2026, 11, 1), desk.first)
        budget = self.env["cmc.plan.version"].create({
            "name": "Budget 2027", "company_id": self.company_a.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31)})
        self._e_fact(desk.driver, 8000, date(2027, 6, 1), desk.first, budget)
        sheet = self._sheet(desk.activity, practical_method="peak")
        self.assertAlmostEqual(sheet.capacity_practical, 5000.0, places=2)
        self.assertEqual(sheet.practical_peak_month, date(2027, 9, 1))
        # overtime is not flagged anywhere: the month is shown and the Controller is asked, as for the capacity of the centres
        self.assertIn("September 2027", sheet.practical_peak_warning)

    def test_ac03_manual_value_needs_a_reason(self):
        # FS-0405 AC-03: 800,000 pieces typed without a reason are refused, at creation and later
        desk = self._e_desk(model=self.model)
        for reason in (False, "   "):
            with self.subTest(reason=reason), self._a_refused(MSG_REASON):
                self._sheet(desk.activity, practical_method="manual", capacity_practical=800000, manual_reason=reason)
        sheet = self._sheet(desk.activity, practical_method="manual", capacity_practical=800000, manual_reason="Test of the supplier")
        with self._a_refused(MSG_REASON):
            sheet.manual_reason = False
        self.assertAlmostEqual(sheet.capacity_practical, 800000.0, places=2)

    def test_ac07_unused_capacity_never_to_the_products(self):
        # FS-0405 AC-07: the rule "to the products in proportion to the driver" is refused
        sheet = self._k1().sheet
        self.assertEqual(sheet.unused_assignment, "owner")
        with self._a_refused(MSG_OWNER):
            sheet.unused_assignment = "driver"

    def test_ac08_three_rates_side_by_side(self):
        # FS-0405 AC-08: 71.43 historical, 70.00 budget, 56.00 at practical capacity
        sheet = self._k1().sheet
        self.assertAlmostEqual(sheet.rate_historical, 71.43, places=2)
        self.assertAlmostEqual(sheet.rate_budget, 70.0, places=2)
        self.assertAlmostEqual(sheet.rate_practical, 56.0, places=2)

    def test_ac08_rates_without_their_base(self):
        # FS-0405 US-04: a figure nobody gave is an empty rate, not an error
        desk = self._e_desk(model=self.model)
        self.assertRecordValues(self._sheet(desk.activity, capacity_theoretical=1000), [{"rate_historical": 0.0, "rate_budget": 0.0, "rate_practical": 0.0}])

    def test_budget_volume_from_the_plan_version(self):
        # FS-0405 par. 5.1: the planned volume comes from the Budget version, month by month
        desk = self._e_desk(model=self.model)
        budget = self.env["cmc.plan.version"].create({
            "name": "Budget 2028", "company_id": self.company_a.id, "date_from": date(2028, 1, 1), "date_to": date(2028, 12, 31)})
        for month in range(1, 13):
            self._e_fact(desk.driver, 3000, date(2028, month, 1), desk.first, budget)
            self._e_fact(desk.driver, 1000, date(2028, month, 1), desk.second, budget)
        sheet = self._sheet(desk.activity, capacity_theoretical=75000, period_months=12, budget_version_id=budget.id)
        self.assertAlmostEqual(sheet.capacity_budget, 48000.0, places=2)
        sheet.capacity_budget = 50000
        self.assertAlmostEqual(sheet.capacity_budget, 50000.0, places=2)

    def test_peak_needs_its_beneficiaries(self):
        # FS-0405 par. 7.2: peak capacity without the customers that want it is refused
        desk = self._e_desk(model=self.model)
        for vals in ({"extra_reason": "peak"}, {"extra_reason": "peak", "peak_qty": 1000}):
            with self.subTest(vals=vals), self._a_refused(MSG_PEAK):
                self._sheet(desk.activity, capacity_theoretical=6250, **vals)

    def test_one_sheet_for_each_activity_or_resource(self):
        # FS-0405 par. 5.1: "for a resource or an activity": exactly one, once in the version
        desk = self._k1()
        self._a_unique_refused(
            "An activity or a resource has one capacity sheet per model version.", SHEET,
            {"model_id": self.model.id, "activity_id": desk.activity.id, "capacity_theoretical": 1})
        for target in ({}, {"activity_id": desk.activity.id, "resource_id": desk.resource.id}):
            with self.subTest(target=target), self.assertRaises(ValidationError):
                self.env[SHEET].create({"model_id": self.model.id, "capacity_theoretical": 1, **target})

    def test_sheet_of_another_version_refused(self):
        # plan contract: the content of a version points inside the version
        with self.assertRaises(UserError):
            self.env[SHEET].create({"model_id": self.model.id, "activity_id": self.content.setup.id, "capacity_theoretical": 1})

    # ---- version ----------------------------------------------------------

    def test_new_version_copies_the_sheets(self):
        # FS-0412 AC-05: the copy of the model has its own sheets, on its own activities
        segment = self._e_channels("Seasonal customers")
        desk = self._k1(extra_reason="peak", peak_qty=100, peak_object_ids=[Command.set(segment.ids)])
        self._e_approve(self.model)
        new = self._a_new_version(self.model)
        copy = self.env[SHEET].search([("model_id", "=", new.id)])
        self.assertEqual(copy.activity_id.origin_id, desk.activity)
        self.assertRecordValues(copy, [{
            "capacity_practical": 5000.0, "capacity_budget": 4000.0, "budget_cost": 280000.0, "practical_method": "manual",
            "manual_reason": "Ten people, 500 orders each", "responsibility_id": self.sales_direction.id, "peak_object_ids": segment.ids,
        }])

    def test_sheet_behind_a_confirmed_run_is_locked(self):
        # plan invariant 4: the capacity a confirmed run read does not move under it
        desk = self._k1()
        self._e_approve(self.model)
        run = self._k1_run(desk)
        desk.sheet.with_user(self.controller).capacity_normal = 4500
        run.with_user(self.controller).action_cmc_confirm()
        with self._a_refused(MSG_USED):
            desk.sheet.with_user(self.controller).capacity_practical = 6000
        with self._a_refused(MSG_USED):
            desk.sheet.with_user(self.controller).unlink()
        self.assertAlmostEqual(self._e_row(run, desk.activity).practical_capacity, 5000.0, places=2)

    # ---- roles ------------------------------------------------------------

    def test_role_analyst_estimates_in_a_draft_version(self):
        # FS-0405 par. 3 / DL-377: the Analyst proposes the estimate in a draft; the peak capacity is approved by the Controller
        desk = self._e_desk(model=self.model)
        sheet = self._sheet(desk.activity, user=self.analyst, capacity_theoretical=6250)
        self.assertAlmostEqual(sheet.capacity_practical, 5000.0, places=2)
        with self.assertRaises(UserError):
            sheet.write({"extra_reason": "peak", "peak_qty": 10, "peak_object_ids": [Command.set(desk.first.ids)]})
        self._e_approve(self.model)
        with self.assertRaises(UserError):
            sheet.with_user(self.analyst).capacity_theoretical = 7000
        sheet.with_user(self.controller).capacity_theoretical = 7000
        self.assertAlmostEqual(sheet.capacity_practical, 5600.0, places=2)

    def test_role_responsible_and_direction_read(self):
        # FS-0405 par. 3: Mario sees the capacity of Purchasing only, the Direction sees all; neither writes
        mine, other = (self._sheet(activity, capacity_theoretical=100) for activity in (self.content.chase, self.content.setup))
        sheets = {user: self.env(user=user)[SHEET].search([("model_id", "=", self.approved_model.id)]) for user in (self.responsible, self.direction)}
        self.assertEqual(sheets[self.responsible], mine)
        self.assertEqual(sheets[self.direction], mine | other)
        for user in sheets:
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                mine.with_user(user).capacity_theoretical = 200

    def test_other_company_sees_no_sheet(self):
        # multi-company: the capacity of a company is its own
        self._k1()
        company_b = self.env["res.company"].create({"name": "CMC F2-04 capacity B"})
        stranger = self._a_user("f204_capacity_b", "cmc_base.group_cmc_manager", company=company_b)
        self.assertFalse(self.env(user=stranger, context=dict(self.env.context, allowed_company_ids=company_b.ids))[SHEET].search([]))

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0405 par. 11, read from the catalogue
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)

    def test_sheet_list_query_count(self):
        # access cost: the comparison of the rates is a list: 40 sheets cost the queries of 4
        def opened(count):
            process = self._e_process("Q%s" % count, self.model)
            activities = self.env["cmc.abc.activity"].create([
                self._a_activity_vals(self.model, process, "Do work %s" % index, "Q%s-%02d" % (count, index), driver=self.setup_hours) for index in range(count)
            ])
            sheets = self.env[SHEET].create([
                {"model_id": self.model.id, "activity_id": activity.id, "practical_method": "peak", "budget_cost": 1000, "historical_qty": 1, "historical_cost": 5}
                for activity in activities
            ])
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            sheets.with_user(self.controller).read([
                "display_name", "capacity_practical", "practical_peak_warning", "rate_historical", "rate_budget", "rate_practical", "responsibility_id"])
            return self.cr.sql_log_count - start

        small = opened(4)
        self.assertLess(opened(40) - small, 5)


@tagged("post_install", "-at_install")
class TestFs0405Run(CapacityCase):
    # ---- the rate at practical capacity -----------------------------------

    def test_ac04_rate_at_practical_capacity(self):
        # FS-0405 AC-04: 280,000 of budget on 5,000 orders: 56.00, the type every run starts from
        desk = self._k1()
        run = self._k1_run(desk)
        self.assertEqual(run.rate_type, "practical")
        self.assertAlmostEqual(self._e_row(run, desk.activity).rate, 56.0, places=6)
        self.assertFalse(run.rate_note)

    def test_ac04_rate_does_not_follow_the_volume(self):
        # FS-0405 par. 2: no death spiral: with half the orders the rate is the same
        desk = self._k1()
        self.assertAlmostEqual(self._e_row(self._k1_run(desk, (1500, 400)), desk.activity).rate, 56.0, places=6)

    def test_ac05_used_and_unused(self):
        # FS-0405 AC-05: 212,800 used + 56,000 planned + 11,200 unplanned = 280,000 supplied; 6,400 spent less than the budget
        desk = self._k1()
        run = self._k1_run(desk)
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "total_cost": 273600.0, "supplied_cost": 280000.0, "charged_cost": 212800.0, "unused_cost": 67200.0, "unused_planned_cost": 56000.0,
            "unused_unplanned_cost": 11200.0, "spending_variance": 6400.0, "volume_variance": 0.0, "used_qty": 3800.0, "practical_capacity": 5000.0,
            "utilization_rate": 76.0,
        }])
        self.assertRecordValues(run, [{
            "unused_capacity_cost": 67200.0, "spending_variance": 6400.0, "volume_variance": 0.0, "total_object_cost": 212800.0, "compute_warning": False,
        }])
        self._e_assert_conserved(run)

    def test_ac05_overspending(self):
        # FS-0405 par. 8.6: the objects do not pay what was spent above the budget: the variance is unfavourable
        desk = self._k1(cost=290000)
        run = self._k1_run(desk)
        self.assertRecordValues(self._e_row(run, desk.activity), [{"charged_cost": 212800.0, "unused_cost": 67200.0, "spending_variance": -10000.0}])
        self._e_assert_conserved(run)

    def test_ac05_volume_between_budget_and_capacity(self):
        # FS-0405 par. 7.2 ("no negative value"): 4,500 orders, above the budget and under the capacity: 500 unused, all planned
        desk = self._k1()
        run = self._k1_run(desk, (4000, 500))
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "charged_cost": 252000.0, "unused_cost": 28000.0, "unused_planned_cost": 28000.0, "unused_unplanned_cost": 0.0}])
        self._e_assert_conserved(run)

    def test_ac05_awkward_cents(self):
        # plan invariant 1: a rate that does not divide leaves no cent behind
        desk = self._k1(cost=1000.01, budget_cost=1000, capacity_practical=7, capacity_budget=5)
        run = self._k1_run(desk, (2, 1))
        row = self._e_row(run, desk.activity)
        self.assertAlmostEqual(row.charged_cost + row.unused_planned_cost + row.unused_unplanned_cost, 1000.0, places=2)
        self._e_assert_conserved(run)

    def test_sheet_is_scaled_to_the_months_of_the_run(self):
        # FS-0405 par. 5.1: a yearly sheet (60,000 orders) read by a January run is 5,000 orders
        desk = self._k1(period_months=12, capacity_practical=60000, capacity_budget=48000, budget_cost=3360000)
        run = self._k1_run(desk)
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "practical_capacity": 5000.0, "supplied_cost": 280000.0, "charged_cost": 212800.0, "unused_planned_cost": 56000.0, "unused_unplanned_cost": 11200.0}])

    def test_ac06_unused_capacity_by_owner(self):
        # FS-0405 AC-06: the Direction opens "Unused Capacity": Sales direction 67,200; the orders received 212,800 and nothing else
        desk = self._k1()
        run = self._k1_run(desk)
        action = self.env["ir.actions.act_window"].with_user(self.direction)._for_xml_id("cmc_abc.action_cmc_abc_unused_capacity")
        self.assertEqual(action["res_model"], "cmc.abc.activity.cost")
        domain = safe_eval(action["domain"] or "[]") + [("run_id", "=", run.id)]
        groups = self.env(user=self.direction)["cmc.abc.activity.cost"]._read_group(
            domain, ["responsibility_id"], ["unused_cost:sum", "unused_planned_cost:sum", "unused_unplanned_cost:sum"])
        self.assertEqual(groups, [(self.sales_direction, 67200.0, 56000.0, 11200.0)])
        self.assertAlmostEqual(self._objects_charged(run, desk), 212800.0, places=2)
        self.assertFalse(self._e_flows(run, "unused").target_object_id)

    def test_ac06_owner_is_a_snapshot(self):
        # plan invariant 4: a new owner answers for the next runs, not for the computed ones
        desk = self._k1()
        run = self._k1_run(desk)
        desk.sheet.responsibility_id = self.division_a
        self.assertEqual(self._e_row(run, desk.activity).responsibility_id, self.sales_direction)

    # ---- other rates ------------------------------------------------------

    def test_ac09_budget_rate(self):
        # FS-0405 AC-09: 3,800 x 70 = 266,000 to the orders, 14,000 of volume variance, unfavourable
        desk = self._k1()
        run = self._k1_run(desk, rate_type="budget")
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "rate": 70.0, "charged_cost": 266000.0, "volume_variance": -14000.0, "spending_variance": 6400.0, "unused_cost": 0.0}])
        self.assertAlmostEqual(self._objects_charged(run, desk), 266000.0, places=2)
        self.assertAlmostEqual(run.volume_variance, -14000.0, places=2)
        self._e_assert_conserved(run)

    def test_ac09_budget_rate_with_more_volume(self):
        # FS-0405 par. 8.1: 4,200 orders at 70 absorb 14,000 more than the budget: favourable
        desk = self._k1()
        run = self._k1_run(desk, (4000, 200), rate_type="budget")
        self.assertRecordValues(self._e_row(run, desk.activity), [{"charged_cost": 294000.0, "volume_variance": 14000.0}])
        self._e_assert_conserved(run)

    def test_ac09_every_report_says_the_rate_is_another(self):
        # FS-0405 AC-09: run, results, activity costs and the printed report carry the note
        desk = self._k1()
        for rate_type in ("budget", "historical"):
            with self.subTest(rate_type=rate_type):
                run = self._k1_run(desk, rate_type=rate_type)
                self.assertEqual(run.rate_note, RATE_NOTE)
                self.assertEqual(set(run.result_ids.mapped("rate_note")), {RATE_NOTE})
                self.assertEqual(set(run.activity_cost_ids.mapped("rate_note")), {RATE_NOTE})
                report = run._cmc_reclass()
                self.assertIn(RATE_NOTE, "%s %s" % (report["title"], report["subtitle"]))
        for model in ("cmc.abc.result", "cmc.abc.activity.cost"):
            self.assertIn("rate_note", self.env[model].get_view(view_type="list")["arch"], model)

    def test_historical_rate(self):
        # FS-0405 par. 7.1 step 5: 250,000 / 3,500 = 71.43 on 3,800 orders; par. 11: on one month it is for comparison only
        desk = self._k1()
        run = self._k1_run(desk, rate_type="historical")
        self.assertRecordValues(self._e_row(run, desk.activity), [{"rate": 71.428571, "charged_cost": 271428.57, "volume_variance": -8571.43}])
        self.assertIn(MSG_MONTHLY, run.compute_warning)
        self._e_assert_conserved(run)

    # ---- textbook cases ---------------------------------------------------

    def test_ac10_growing_demand(self):
        # FS-0405 AC-10: 120,000 a year on 400,000 units: 0.30; 100,000 used: 90,000 to the division that decided the investment
        desk = self._e_desk("Run the machine", "EK2", day=date(2028, 6, 15), cost=120000, level="unit", model=self.model)
        self._sheet(
            desk.activity, period_months=12, practical_method="manual", manual_reason="Capacity in full operation", capacity_practical=400000,
            extra_reason="growth", responsibility_id=self.division_a.id)
        run = self._k1_run(desk, (100000, 0), date_to=date(2028, 12, 31))
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "rate": 0.3, "charged_cost": 30000.0, "unused_cost": 90000.0, "unused_planned_cost": 90000.0, "unused_unplanned_cost": 0.0,
            "responsibility_id": self.division_a.id, "spending_variance": 0.0,
        }])
        self._e_assert_conserved(run)

    def test_ac11_fixed_and_variable(self):
        # FS-0405 AC-11: 20 fixed at practical capacity + 10 variable: Z 1,800, Y 600, 800 unused, 3,200 in all
        desk = self._e_desk("Maintain the machines", "EMN", cost=2400, variable=800, level="unit", model=self.model, mtype="duration")
        self._sheet(desk.activity, practical_method="manual", manual_reason="Three technicians", capacity_practical=120)
        run = self._k1_run(desk, (60, 20))
        self.assertAlmostEqual(self._e_result(run, desk.first).amount, 1800.0, places=2)
        self.assertAlmostEqual(self._e_result(run, desk.second).amount, 600.0, places=2)
        self.assertAlmostEqual(run.unused_capacity_cost, 800.0, places=2)
        self._e_assert_conserved(run)

    # ---- over capacity ----------------------------------------------------

    def test_ac12_over_capacity_is_a_warning(self):
        # FS-0405 AC-12: 5,300 orders on 5,000: the run goes through, says 106 %, and shows no unused capacity
        desk = self._k1(cost=280000)
        run = self._k1_run(desk, (5000, 300))
        self.assertEqual(run.state, "done")
        self.assertIn(MSG_OVER % {"name": "Handle the customer order", "percent": 106}, run.compute_warning)
        self.assertRecordValues(self._e_row(run, desk.activity), [{
            "unused_cost": 0.0, "unused_planned_cost": 0.0, "unused_unplanned_cost": 0.0, "utilization_rate": 106.0, "charged_cost": 280000.0}])
        self._e_assert_conserved(run)

    def test_ac12_typed_capacity_line(self):
        # FS-0405 AC-12: the same for a capacity typed on the run of a version (without a version it is an error, see test_a_oracles)
        desk = self._e_desk(cost=280000, model=self.model)
        run = self._k1_run(desk, (5000, 300), capacity=5000)
        self.assertEqual(run.state, "done")
        self.assertIn(MSG_OVER % {"name": "Handle the customer order", "percent": 106}, run.compute_warning)
        self._e_assert_conserved(run)

    def test_missing_practical_capacity_blocks(self):
        # FS-0405 par. 7.2: a sheet without a practical capacity cannot give the default rate; the budget one can
        desk = self._e_desk(model=self.model)
        self._sheet(desk.activity, capacity_theoretical=0, budget_cost=280000, capacity_budget=4000)
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_desk_run_vals(desk, (2850, 950)))
        with self._a_refused(MSG_MISSING % "Handle the customer order"):
            run.action_compute()
        run.rate_type = "budget"
        run.action_compute()
        self.assertAlmostEqual(self._e_row(run, desk.activity).rate, 70.0, places=6)

    # ---- peak capacity ----------------------------------------------------

    def _segments(self):
        return self._e_channels("Seasonal customers", "Export customers", "Regular customers")

    def test_ac15_peak_capacity_to_its_segment(self):
        # FS-0405 AC-15: 1,000 orders held for the seasonal customers and not used: 56,000 to the segment, nothing on the orders or on the others
        seasonal, _export, regular = self._segments()
        for reason in ("peak", "seasonality"):
            with self.subTest(reason=reason):
                self.model.resource_ids.active = False  # each case has its own people
                desk = self._e_desk(code="E%s" % reason[:2].upper(), cost=280000, model=self.model)
                self._sheet(
                    desk.activity, practical_method="manual", manual_reason="Ten people", capacity_practical=5000, capacity_budget=4000, budget_cost=280000,
                    responsibility_id=self.sales_direction.id, extra_reason=reason, peak_qty=1000, peak_object_ids=[Command.set(seasonal.ids)])
                run = self._k1_run(desk, (3000, 1000))
                self.assertRecordValues(self._e_result(run, seasonal), [{"capacity_cost": 56000.0, "amount": 56000.0, "activity_cost": 0.0}])
                self.assertFalse(self._e_result(run, regular))
                self.assertAlmostEqual(self._objects_charged(run, desk), 224000.0, places=2)
                self.assertAlmostEqual(self._e_result(run, desk.first).amount, 168000.0, places=2)
                self.assertRecordValues(run, [{"segment_capacity_cost": 56000.0, "unused_capacity_cost": 0.0, "total_object_cost": 280000.0}])
                self._e_assert_conserved(run)

    def test_ac15_the_rest_stays_with_the_owner(self):
        # FS-0405 AC-15: 1,200 unused, 1,000 of them are the peak: 200 orders stay with the Sales direction, as unplanned
        seasonal, _export, _regular = self._segments()
        desk = self._k1(extra_reason="peak", peak_qty=1000, peak_object_ids=[Command.set(seasonal.ids)])
        run = self._k1_run(desk)
        self.assertAlmostEqual(self._e_result(run, seasonal).capacity_cost, 56000.0, places=2)
        self.assertRecordValues(self._e_row(run, desk.activity), [{"unused_cost": 11200.0, "unused_planned_cost": 0.0, "unused_unplanned_cost": 11200.0}])
        self._e_assert_conserved(run)

    def test_ac15_peak_that_was_used(self):
        # FS-0405 AC-15: "still unused at the end of the period": with 4,700 orders only 300 of the peak are charged
        seasonal, _export, _regular = self._segments()
        desk = self._k1(extra_reason="peak", peak_qty=1000, peak_object_ids=[Command.set(seasonal.ids)])
        run = self._k1_run(desk, (4000, 700))
        self.assertAlmostEqual(self._e_result(run, seasonal).capacity_cost, 16800.0, places=2)
        self.assertAlmostEqual(run.unused_capacity_cost, 0.0, places=2)
        self._e_assert_conserved(run)

    def test_ac15_two_beneficiaries(self):
        # FS-0405 par. 5.1: more customers or segments share the peak in equal parts
        seasonal, export, _regular = self._segments()
        desk = self._k1(extra_reason="peak", peak_qty=1000, peak_object_ids=[Command.set((seasonal | export).ids)])
        run = self._k1_run(desk)
        for segment in (seasonal, export):
            self.assertAlmostEqual(self._e_result(run, segment).capacity_cost, 28000.0, places=2)
        self._e_assert_conserved(run)

    # ---- roles ------------------------------------------------------------

    def test_role_responsible_sees_the_unused_capacity_of_his_centres(self):
        # FS-0405 par. 3: Mario reads usage and unused capacity of Purchasing; the Press department is not his
        c = self.content
        self._sheet(c.chase, practical_method="manual", manual_reason="Two people", capacity_practical=4)
        self._sheet(c.setup, practical_method="manual", manual_reason="Two shifts", capacity_practical=348)
        run = self._a_run()
        rows = self.env(user=self.responsible)["cmc.abc.activity.cost"].search([("run_id", "=", run.id), ("unused_cost", ">", 0)])
        self.assertEqual(rows.activity_id, c.chase)
        self.assertRecordValues(rows, [{"utilization_rate": 50.0, "unused_cost": 3550.0}])
        self._e_assert_conserved(run)


@tagged("post_install", "-at_install")
class TestFs0405Cam(CapacityCase):
    HOURS = (
        ("productive", False, 4800), ("non_productive", "setup", 600), ("non_productive", "maintenance", 400), ("non_productive", "scrap", 200),
        ("idle", "policy", 2000), ("idle", "marketable", 760),
    )

    def _machine(self, cost=175200):
        return self._e_desk("Run the machine", "ECAM", day=date(2028, 6, 15), cost=cost, level="unit", model=self.model)

    def _report(self, hours=HOURS, theoretical=8760, machine=None):
        """The CAM-I report of a machine that costs 175,200 a year, by the Controller."""
        machine = machine or self._machine()
        return self.env(user=self.controller)["cmc.abc.cam.report"].create({
            "resource_id": machine.resource.id, "date_from": date(2028, 1, 1), "date_to": date(2028, 12, 31), "capacity_theoretical": theoretical,
            "line_ids": [Command.create({"state": state, "reason": reason, "hours": qty}) for state, reason, qty in hours],
        })

    def test_ac13_three_states(self):
        # FS-0405 AC-13: 96,000 productive, 24,000 non-productive, 55,200 idle, 175,200 in all, read from the ledger
        report = self._report()
        self.assertRecordValues(report, [{
            "total_cost": 175200.0, "productive_amount": 96000.0, "non_productive_amount": 24000.0, "idle_amount": 55200.0,
            "unclassified_hours": 0.0, "unclassified_amount": 0.0, "unclassified_label": False,
        }])
        amounts = {(line.state, line.reason): line.amount for line in report.line_ids}
        for key, amount in ((("non_productive", "setup"), 12000.0), (("non_productive", "maintenance"), 8000.0), (("non_productive", "scrap"), 4000.0),
                            (("idle", "policy"), 40000.0), (("idle", "marketable"), 15200.0)):
            self.assertAlmostEqual(amounts[key], amount, places=2, msg=str(key))

    def test_ac13_default_assignment(self):
        # FS-0405 par. 6: non-productive hours go to the products that cause them, idle ones to the management; the Controller can change it
        report = self._report()
        self.assertEqual(set(report.line_ids.filtered(lambda ln: ln.state != "idle").mapped("assignment")), {"products"})
        idle = report.line_ids.filtered(lambda ln: ln.state == "idle")
        self.assertEqual(set(idle.mapped("assignment")), {"management"})
        idle[0].assignment = "customer"
        self.assertEqual(idle[0].assignment, "customer")

    def test_ac14_unclassified_hours(self):
        # FS-0405 AC-14: 8,700 hours of 8,760: the 60 missing are shown with their 1,200.00, the total does not move
        report = self._report(hours=(*self.HOURS[:-1], ("idle", "marketable", 700)))
        self.assertRecordValues(report, [{"total_cost": 175200.0, "idle_amount": 54000.0, "unclassified_hours": 60.0, "unclassified_amount": 1200.0}])
        self.assertEqual(report.unclassified_label, "Unclassified hours: 60 (%s)" % formatLang(self.env, 1200.0, currency_obj=self.company_a.currency_id))

    def test_cam_amounts_square_to_the_cent(self):
        # plan invariant 1: 100.00 on 7 hours, one a line
        report = self._report(hours=[("productive", False, 3), ("non_productive", "waiting", 1), ("idle", "policy", 2)], theoretical=7, machine=self._machine(100))
        self.assertAlmostEqual(sum(report.line_ids.mapped("amount")) + report.unclassified_amount, 100.0, places=2)
        self.assertAlmostEqual(
            report.productive_amount + report.non_productive_amount + report.idle_amount + report.unclassified_amount, 100.0, places=2)

    def test_cam_more_hours_than_the_theoretical(self):
        # FS-0405 par. 5.2: the states share the theoretical hours: more than that is a typing error
        machine = self._machine()
        with self.assertRaises(ValidationError):
            self._report(hours=[("productive", False, 9000)], machine=machine)

    def test_cam_reason_belongs_to_its_state(self):
        # FS-0405 par. 5.2: closed lists: a setup is not idle time, an idle hour says why
        machine = self._machine()
        for state, reason in (("idle", "setup"), ("non_productive", "policy"), ("productive", "setup"), ("idle", False)):
            with self.subTest(state=state, reason=reason), self.assertRaises(ValidationError):
                self._report(hours=[(state, reason, 10)], machine=machine)

    def test_cam_is_a_view(self):
        # FS-0405 par. 8.5: the CAM-I report does not change the rate of the run
        desk = self._k1()
        before = self._e_row(self._k1_run(desk), desk.activity).rate
        self._report()
        self.assertAlmostEqual(self._e_row(self._k1_run(desk), desk.activity).rate, before, places=6)

    def test_cam_roles(self):
        # FS-0405 par. 3: the Controller sets the states, the Direction reads, the Responsible sees his centres only
        report = self._report()
        self.assertAlmostEqual(report.with_user(self.direction).idle_amount, 55200.0, places=2)
        with self.assertRaises(AccessError):
            report.with_user(self.direction).line_ids[0].hours = 1
        self.assertFalse(self.env(user=self.responsible)["cmc.abc.cam.report"].search([]))
        report.resource_id.center_id.cmc_manager_id = self.responsible
        self.assertEqual(self.env(user=self.responsible)["cmc.abc.cam.report"].search([]), report)

    def test_actions_are_shipped(self):
        # FS-0405 par. 6: the three screens of the menus
        for name, model in (
            ("action_cmc_abc_capacity_sheet", SHEET), ("action_cmc_abc_unused_capacity", "cmc.abc.activity.cost"), ("action_cmc_abc_cam_report", "cmc.abc.cam.report"),
        ):
            self.assertEqual(self.env.ref("cmc_abc.%s" % name).res_model, model, name)


@tagged("post_install", "-at_install")
class TestFs0405NoVersion(AbcModelCase):
    def test_sheet_needs_a_version(self):
        # DL-366: the capacity sheet is content of a model version
        self.assertIn(SHEET, self.env, "missing contract")
        self.assertTrue(self.env[SHEET]._fields["model_id"].required)
