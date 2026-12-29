"""FS-0412 US-04, US-05 - periodic refresh of the model with its three tests, and ABC aging.

CONTRACT (names in ``CONTRACT`` and ``METHODS``; time surveys, ``headcount`` and ``_cmc_period_cost`` of the resources are lot A2's)
``cmc.abc.model``, parameters kept by a new version: ``headcount_change_pct`` 10, ``object_change_pct`` 5, ``survey_deadline_days`` 10,
  ``study_max_months`` 12, ``aging_variance_pct`` 15. Above the threshold is a change, the threshold itself is not.
Refresh, ``cmc.abc.refresh``: ``name``, ``model_id``, ``company_id``, ``date_from``, ``date_to``, ``state`` draft / launched, ``previous_run_id`` (proposed: the last
  confirmed run of the version, or of the ones it comes from, before the period), ``deadline``.
- ``group_ids`` -> ``cmc.abc.refresh.group``, created with it, one per resource of people of the version: ``resource_id``, ``center_id``, ``previous_headcount``
  (last launched refresh of the group, else the resource), ``headcount`` (proposed: actual fact of the shipped driver Headcount on the center in the
  period, else the previous one; editable), ``change_percent``, ``is_changed``, ``previous_spending`` (the run), ``spending`` (the ledger of the period),
  ``survey_id``, ``survey_status`` none / waiting / filled / default.
- ``action_cmc_run_tests()`` (Analyst): ``test_headcount``, ``test_objects``, ``test_activities``; ``object_ids`` -> ``cmc.abc.refresh.object`` (``cost_object_id``, ``change``
  new / removed, ``amount``, ``share_percent``), ``object_share_percent``; ``activity_ids`` -> ``cmc.abc.refresh.activity`` (``activity_id``, ``change`` new / removed).
- Revenue per object = hook ``_cmc_object_revenue(date_from, date_to)`` -> {cost object id: amount}; by default the income lines of the analytic ledger that
  carry the object. New = revenue now and no cost in the previous run; removed = in the previous run with revenue then and none now.
- ``action_cmc_launch()`` (Controller): the tests, then one survey per changed group, to its Responsible, with the previous shares, and the deadline.
- After the deadline the daily cron ``cmc_abc.ir_cron_cmc_abc_refresh_deadline`` puts the previous shares back, closes the survey as filled (so that the
  run finds it) and marks the group ``default``. A survey reopened and filled later is ``filled``.
Aging, ``cmc.abc.aging`` (transient): ``model_id``, ``date``; ``action_compute()`` -> ``line_ids``: ``center_id``, ``last_study_date``, ``study_months``, ``variance_percent``,
  ``verdict`` up_to_date / watch / restudy. Last study = the latest ``last_study_date`` of the activities and resources of the center (typed, or set when the
  Controller approves a survey); writable on a version in use, since it enters no figure. Variance = that of FS-0410 over the last 6 months, on the ABC cost.
"""

from datetime import date, timedelta

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .a_abm_common import FEB, JAN, A8Case

LAUNCH = date(2028, 3, 1)
PARAMETERS = {"headcount_change_pct": 10, "object_change_pct": 5, "survey_deadline_days": 10, "study_max_months": 12, "aging_variance_pct": 15}


@tagged("post_install", "-at_install")
class TestFs0412Refresh(A8Case):
    CONTRACT = {
        "cmc.abc.model": tuple(PARAMETERS),
        "cmc.abc.resource": ("headcount", "cost_type", "last_study_date"),
        "cmc.abc.survey": ("resource_id", "user_id", "state", "line_ids"),
        "cmc.abc.refresh": (
            "name", "model_id", "company_id", "date_from", "date_to", "state", "previous_run_id", "deadline", "group_ids", "test_headcount",
            "test_objects", "test_activities", "object_ids", "object_share_percent", "activity_ids"),
        "cmc.abc.refresh.group": (
            "resource_id", "center_id", "previous_headcount", "headcount", "change_percent", "is_changed", "previous_spending", "spending",
            "survey_id", "survey_status"),
        "cmc.abc.refresh.object": ("cost_object_id", "change", "amount", "share_percent"),
        "cmc.abc.refresh.activity": ("activity_id", "change"),
    }
    METHODS = {
        "cmc.abc.refresh": ("action_cmc_run_tests", "action_cmc_launch", "_cmc_object_revenue"),
        "cmc.abc.model": ("action_cmc_open_surveys",),
    }
    SHARES = {"Sales": (50, 30, 20), "Warehouse": (60, 40), "Accounts": (75, 25)}

    @classmethod
    def _e_build(cls):
        """Three groups of 50 people with their January surveys filled in, and the confirmed run of January."""
        super()._e_build()
        cls.groups, cls.works = {}, {}
        for name, shares in cls.SHARES.items():
            manager = cls.responsible if name == "Sales" else cls._a_user("f204_%s" % name.lower(), "cmc_base.group_cmc_responsible")
            center = cls._a_center(name, manager=manager)
            cls.works[name] = [
                cls._e_activity("%s work %s" % (name, index), cls._next("A8-"), cls.process, center, "batch", cls.setups, cls.model)
                for index in range(len(shares))]
            cls.groups[name] = cls._e_resource("%s people" % name, cls._next("A8R"), center, cls.salaries, cls.model)
            cls.groups[name].headcount = 50
            cls._a_cost(center, 1000, JAN[0])
        cls.model.with_user(cls.controller).action_cmc_open_surveys(date_from=JAN[0], date_to=JAN[1])
        for survey in cls.env["cmc.abc.survey"].search([("model_id", "=", cls.model.id)]):
            cls._answer(survey, next(cls.SHARES[name] for name, group in cls.groups.items() if group == survey.resource_id))
        cls._e_approve(cls.model)
        cls.previous = cls.env(user=cls.analyst)["cmc.abc.run"].create({
            "name": "January", "company_id": cls.company_a.id, "model_id": cls.model.id, "date_from": JAN[0], "date_to": JAN[1],
            "resource_line_ids": [
                Command.create({"resource_id": cls.groups[name].id, "activity_id": activity.id, "percent": share})
                for name, shares in cls.SHARES.items() for activity, share in zip(cls.works[name], shares)],
            "line_ids": [cls._e_edge(activity, obj, 1) for works in cls.works.values() for activity in works for obj in (cls.obj_p1, cls.obj_p2)],
        })
        cls.previous.action_compute()
        cls.previous.with_user(cls.controller).action_cmc_confirm()

    @classmethod
    def _answer(cls, survey, shares, fill=True):
        for line, share in zip(survey.line_ids.sorted("activity_id"), shares):
            line.percent = share
        if fill:
            survey.action_cmc_fill()

    def _refresh(self, user=None, model=None, span=FEB, **headcounts):
        """A refresh of February; ``headcounts`` = people of today by group."""
        refresh = self.env(user=user or self.controller)["cmc.abc.refresh"].create({
            "name": "February refresh", "model_id": (model or self.model).id, "date_from": span[0], "date_to": span[1]})
        for name, people in headcounts.items():
            self._group(refresh, name).headcount = people
        return refresh

    def _group(self, refresh, name):
        return refresh.group_ids.filtered(lambda g: g.resource_id == self.groups[name])

    def _launch(self, **headcounts):
        refresh = self._refresh(**headcounts)
        with freeze_time(LAUNCH):
            refresh.action_cmc_launch()
        return refresh

    def _revenue(self, obj, amount, day=FEB[0]):
        # AD-005: a positive line without a cost classification is revenue
        self.env["account.analytic.line"].create({
            "name": "Invoice", "account_id": self.press.id, "amount": amount, "company_id": self.company_a.id, "date": day, "cmc_cost_object_id": obj.id})

    def _cron(self, day):
        # the action of the cron record, in this transaction: the trigger of the scheduler commits and works on a cursor of its own
        with freeze_time(day):
            self.env.ref("cmc_abc.ir_cron_cmc_abc_refresh_deadline").ir_actions_server_id.run()

    def _shares(self, survey):
        return survey.line_ids.sorted("activity_id").mapped("percent")

    # ---- test 1 and surveys -----------------------------------------------

    def test_ac12_one_survey_for_the_changed_group(self):
        # FS-0412 AC-12: Sales +12 % (threshold 10 %), the others stable: one survey, to the manager of Sales, with the shares of before
        before = self.env["cmc.abc.survey"].search([])
        refresh = self._launch(Sales=56)
        self.assertEqual((refresh.state, refresh.test_headcount, refresh.previous_run_id), ("launched", True, self.previous))
        self.assertEqual(refresh.group_ids.filtered("is_changed"), self._group(refresh, "Sales"))
        self.assertAlmostEqual(self._group(refresh, "Sales").change_percent, 12.0, places=2)
        survey = self.env["cmc.abc.survey"].search([]) - before
        self.assertRecordValues(survey, [{
            "resource_id": self.groups["Sales"].id, "user_id": self.responsible.id, "state": "to_fill", "date_from": FEB[0], "date_to": FEB[1]}])
        self.assertEqual(self._group(refresh, "Sales").survey_id, survey)
        self.assertEqual(self._shares(survey), [50.0, 30.0, 20.0])
        self.assertEqual(survey.activity_ids.user_id, self.responsible)
        self.assertEqual({g.resource_id.name: g.survey_status for g in refresh.group_ids}, {
            "Sales people": "waiting", "Warehouse people": "none", "Accounts people": "none"})

    def test_ac12_headcount_from_the_measure(self):
        # FS-0412 AC-12: the people of today are proposed from the Headcount measure of the center, when somebody records it
        self.env["cmc.measure.quantity"].create({
            "driver_id": self.env.ref("cmc_base.cmc_driver_headcount").id, "center_id": self.groups["Sales"].center_id.id, "company_id": self.company_a.id,
            "date": FEB[0], "quantity": 56, "note": "Staff office"})
        refresh = self._refresh()
        self.assertEqual({g.resource_id.name: g.headcount for g in refresh.group_ids}, {
            "Sales people": 56.0, "Warehouse people": 50.0, "Accounts people": 50.0})

    def test_ac12_threshold_and_sign(self):
        # FS-0412 par. 5.3: over +/-10 %: 55 people (+10 %) is not a change, 44 (-12 %) is; the threshold is a parameter
        refresh = self._refresh(user=self.analyst, Sales=55, Warehouse=44)
        refresh.action_cmc_run_tests()
        self.assertEqual(refresh.group_ids.filtered("is_changed"), self._group(refresh, "Warehouse"))
        self.assertFalse(refresh.group_ids.survey_id)

    def test_ac12_next_refresh_starts_from_this_one(self):
        # FS-0412 US-04: 56 people are the "before" of the next refresh: the same 56 in March are not a change
        self._launch(Sales=56)
        refresh = self._refresh(span=(date(2028, 3, 1), date(2028, 3, 31)), Sales=56)
        refresh.action_cmc_run_tests()
        self.assertEqual(self._group(refresh, "Sales").previous_headcount, 56.0)
        self.assertFalse(refresh.test_headcount)

    def test_us04_spending_is_reloaded(self):
        # FS-0412 par. 7.3 step 1 and 8.6: the spending of the period comes from the ledger, next to the one of the previous run
        self._a_cost(self.groups["Sales"].center_id, 1300, FEB[0])
        refresh = self._refresh()
        refresh.action_cmc_run_tests()
        self._money(self._group(refresh, "Sales"), {"previous_spending": 1000, "spending": 1300})
        self._money(self._group(refresh, "Accounts"), {"previous_spending": 1000, "spending": 0})

    # ---- tests 2 and 3 ----------------------------------------------------

    def _new_products(self, *amounts):
        """P1 and P2 sell 9,300 together; the new products sell ``amounts``."""
        self._revenue(self.obj_p1, 5000)
        self._revenue(self.obj_p2, 4300)
        products = self.env["product.product"].create([{"name": "New %s" % index} for index in range(len(amounts))])
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(products, company=self.company_a)
        for obj, amount in zip(objects, amounts):
            self._revenue(obj, amount)
        return objects

    def test_ac13_new_products(self):
        # FS-0412 AC-13: three new products make 700 of 10,000 = 7 % (threshold 5 %): test 2 positive with the list, test 3 negative
        objects = self._new_products(300, 250, 150)
        refresh = self._refresh(user=self.analyst)
        refresh.action_cmc_run_tests()
        self.assertEqual((refresh.test_headcount, refresh.test_objects, refresh.test_activities), (False, True, False))
        self.assertAlmostEqual(refresh.object_share_percent, 7.0, places=2)
        self.assertEqual(refresh.object_ids.cost_object_id, objects)
        self.assertEqual(set(refresh.object_ids.mapped("change")), {"new"})
        self.assertEqual(sorted(round(share, 2) for share in refresh.object_ids.mapped("share_percent")), [1.5, 2.5, 3.0])

    def test_ac13_small_novelty(self):
        # FS-0412 AC-13: under the threshold the test is negative, the new products are listed all the same
        objects = self._new_products(100)
        refresh = self._refresh()
        refresh.action_cmc_run_tests()
        self.assertFalse(refresh.test_objects)
        self.assertEqual(refresh.object_ids.cost_object_id, objects)

    def test_ac13_removed_product(self):
        # FS-0412 par. 5.3: a product that sold in January and no more is a change too, weighed on the revenue of then
        self._revenue(self.obj_p1, 9000, JAN[0])
        self._revenue(self.obj_p2, 1000, JAN[0])
        self._revenue(self.obj_p1, 9000)
        refresh = self._refresh()
        refresh.action_cmc_run_tests()
        self.assertTrue(refresh.test_objects)
        self.assertRecordValues(refresh.object_ids, [{"cost_object_id": self.obj_p2.id, "change": "removed", "share_percent": 10.0}])

    def test_ac13_no_revenue_at_all(self):
        # FS-0412 AC-13: a period without revenue divides by nothing
        refresh = self._refresh()
        refresh.action_cmc_run_tests()
        self.assertEqual((refresh.test_objects, refresh.object_share_percent), (False, 0.0))

    def test_ac13_new_and_removed_activities(self):
        # FS-0412 par. 5.3, test 3: compared with the previous run through the origin: a copied activity is not a new one
        new = self._a_new_version(self.model)
        unchanged = self._refresh(model=new)
        unchanged.action_cmc_run_tests()
        self.assertEqual((unchanged.previous_run_id, unchanged.test_activities), (self.previous, False))
        gone = new.activity_ids.filtered(lambda a: a.origin_id == self.works["Accounts"][1])
        gone.active = False
        added = self._e_activity("Sell on line", "A8-NEW", new.activity_ids.filtered(lambda a: a.node_type == "process"),
                                 self.groups["Sales"].center_id, "batch", self.setups, new)
        refresh = self._refresh(model=new)
        refresh.action_cmc_run_tests()
        self.assertTrue(refresh.test_activities)
        self.assertEqual({row.activity_id: row.change for row in refresh.activity_ids}, {added: "new", gone: "removed"})

    # ---- deadline ---------------------------------------------------------

    def test_ac14_default_after_the_deadline(self):
        # FS-0412 AC-14: ten days without an answer: the previous shares stay, half-typed ones included, and the refresh says so
        refresh = self._launch(Sales=56)
        group = self._group(refresh, "Sales")
        self.assertEqual(refresh.deadline, LAUNCH + timedelta(days=10))
        self._answer(group.survey_id.with_user(self.responsible), (10, 30, 20), fill=False)
        self._cron(refresh.deadline)
        self.assertEqual((group.survey_status, group.survey_id.state), ("waiting", "to_fill"), "the last day is still good")
        self._cron(refresh.deadline + timedelta(days=1))
        self.assertEqual((group.survey_status, group.survey_id.state), ("default", "filled"))
        self.assertEqual(self._shares(group.survey_id), [50.0, 30.0, 20.0])
        label = dict(group._fields["survey_status"]._description_selection(self.env))["default"]
        self.assertEqual(label, "Default not confirmed")

    def test_ac14_without_complete_previous_shares_the_survey_stays_open(self):
        # DL-451: the default puts the previous shares back; where there are none, nothing typed is lost and nothing is called default
        refresh = self._launch(Sales=56)
        group = self._group(refresh, "Sales")
        group.survey_id.line_ids.sudo().previous_percent = 0.0
        self._answer(group.survey_id.with_user(self.responsible), (10, 30, 20), fill=False)
        self._cron(refresh.deadline + timedelta(days=1))
        self.assertEqual((group.survey_status, group.survey_id.state), ("waiting", "to_fill"))
        self.assertEqual(self._shares(group.survey_id), [10.0, 30.0, 20.0])

    def test_ac14_answer_in_time_is_kept(self):
        # FS-0412 AC-14: a survey filled in before the deadline is not touched
        refresh = self._launch(Sales=56)
        group = self._group(refresh, "Sales")
        self._answer(group.survey_id.with_user(self.responsible), (40, 40, 20))
        self._cron(refresh.deadline + timedelta(days=1))
        self.assertEqual(group.survey_status, "filled")
        self.assertEqual(self._shares(group.survey_id), [40.0, 40.0, 20.0])

    def test_ac14_late_answer(self):
        # FS-0412 par. 7.4: the default is a stopgap: reopened and filled in, the survey is an answer
        refresh = self._launch(Sales=56)
        group = self._group(refresh, "Sales")
        self._cron(refresh.deadline + timedelta(days=1))
        group.survey_id.with_user(self.controller).action_cmc_reopen()
        self._answer(group.survey_id.with_user(self.responsible), (45, 35, 20))
        self._cron(refresh.deadline + timedelta(days=2))
        self.assertEqual(group.survey_status, "filled")
        self.assertEqual(self._shares(group.survey_id), [45.0, 35.0, 20.0])

    def test_ac14_cron_is_daily(self):
        # FS-0412 AC-14: "when the deadline comes": nobody has to press a button
        cron = self.env.ref("cmc_abc.ir_cron_cmc_abc_refresh_deadline")
        self.assertRecordValues(cron, [{"active": True, "interval_number": 1, "interval_type": "days"}])

    # ---- roles, parameters, access cost ------------------------------------

    def test_role_analyst_tests_controller_launches(self):
        # FS-0412 par. 3: the Analyst runs the tests, the Controller launches; Direction reads; a Responsible sees his survey only
        refresh = self._refresh(user=self.analyst, Sales=56)
        refresh.action_cmc_run_tests()
        with self.assertRaises(AccessError):
            refresh.action_cmc_launch()
        refresh.with_user(self.controller).action_cmc_launch()
        self.assertTrue(refresh.with_user(self.direction).test_headcount)
        with self.assertRaises(AccessError):
            refresh.with_user(self.direction).action_cmc_run_tests()
        with self.assertRaises(AccessError):
            refresh.with_user(self.responsible).read(["name"])
        self.assertEqual(self._shares(refresh.group_ids.survey_id.with_user(self.responsible)), [50.0, 30.0, 20.0])

    def test_role_only_the_headcount_is_typed(self):
        # server side: what the system computes is not written by hand, and a launched refresh does not change
        refresh = self._refresh()
        group = self._group(refresh, "Sales").with_user(self.analyst)
        for record, vals in ((group, {"spending": 1.0}), (group, {"previous_headcount": 1.0}),
                             (refresh.with_user(self.analyst), {"test_headcount": True})):
            with self.assertRaises(UserError):
                record.write(vals)
        group.headcount = 56
        launched = self._launch(Sales=56)
        with self.assertRaises(UserError):
            launched.with_user(self.analyst).write({"date_to": FEB[0]})

    def test_other_company_sees_no_refresh(self):
        refresh = self._refresh()
        company_b = self.env["res.company"].create({"name": "CMC F2-04 refresh B"})
        user_b = self._a_user("f204_refresh_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=user_b, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        for records in (refresh, refresh.group_ids):
            self.assertFalse(env_b[records._name].search([("id", "in", records.ids)]), records._name)

    def test_parameters_belong_to_the_version(self):
        # FS-0412 par. 6: thresholds and deadline are parameters, and a new version keeps the ones of its origin
        fresh = self._a_model("Fresh", year=2031)
        self.assertEqual({name: fresh[name] for name in PARAMETERS}, PARAMETERS)
        fresh.write({name: value + 1 for name, value in PARAMETERS.items()})
        new = self._a_new_version(fresh)
        self.assertEqual({name: new[name] for name in PARAMETERS}, {name: value + 1 for name, value in PARAMETERS.items()})

    def test_refresh_query_count(self):
        # access cost: 30 groups are read and tested together, as 3
        def refresh(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            for index in range(count):
                center = self._a_center("Group %s of %s" % (index, count))
                self._e_resource("Group %s" % index, "V%03d" % index, center, self.salaries, model).headcount = 10
                self._a_cost(center, 100, date(year, 2, 1))
            created = self._refresh(model=model, span=(date(year, 2, 1), date(year, 2, 28)))
            self.assertEqual(len(created.group_ids), count)
            return created

        small, big = refresh(3, 2033), refresh(30, 2034)
        few, many = self._count_queries(small.action_cmc_run_tests), self._count_queries(big.action_cmc_run_tests)
        self.assertAlmostEqual(sum(big.group_ids.mapped("spending")), 3000.0, places=2)
        self.assertLessEqual(many, few + 8)

    def test_label_and_screens(self):
        # FS-0412 par. 6 and 7.4
        self._assert_italian({"Default not confirmed": "default non confermato"})
        for user in (self.controller, self.analyst):
            self._assert_screens(user, "action_cmc_abc_refresh", "action_cmc_abc_aging")


@tagged("post_install", "-at_install")
class TestFs0412Aging(A8Case):
    CONTRACT = {
        "cmc.abc.model": ("study_max_months", "aging_variance_pct"),
        "cmc.abc.activity": ("last_study_date",),
        "cmc.abc.resource": ("last_study_date",),
        "cmc.abm.variance": ("run_id", "reference_run_id"),
        "cmc.abc.aging": ("model_id", "date", "line_ids"),
        "cmc.abc.aging.line": ("center_id", "last_study_date", "study_months", "variance_percent", "verdict"),
    }
    METHODS = {"cmc.abc.aging": ("action_compute",), "cmc.abc.survey": ("action_cmc_approve",)}
    TODAY = date(2028, 3, 31)
    OLD, RECENT = date(2027, 1, 31), date(2027, 12, 31)  # 14 and 3 months before
    # department -> (ABC cost of January, spending of February, last study)
    DEPARTMENTS = {
        "Department B": (145775, 180150, OLD), "Department C": (100000, 108000, OLD), "Department D": (100000, 123000, RECENT),
        "Department E": (100000, 108000, RECENT), "Department F": (100000, 100000, False),
    }

    def _departments(self):
        """The variance rows come from FS-0410: January is the reference of February."""
        self.centers, works = {}, []
        for name, (january, february, study) in self.DEPARTMENTS.items():
            self.centers[name] = self._a_center(name)
            work = self._work("Run %s" % name, [(self.centers[name], january)])
            self._e_cost(self.centers[name], february, work[1].cost_element_ids, FEB[0])
            work[1].last_study_date = study
            works.append(work)
        reference, run = (self._e_compute(self._run_vals(works, span)) for span in (JAN, FEB))
        report = self.env(user=self.analyst)["cmc.abm.variance"].create({
            "name": "February", "company_id": self.company_a.id, "run_id": run.id, "reference_run_id": reference.id})
        report.action_compute()
        return works

    def _aging(self, day=None):
        aging = self.env(user=self.analyst)["cmc.abc.aging"].create({"model_id": self.model.id, "date": day or self.TODAY})
        aging.action_compute()
        return {name: aging.line_ids.filtered(lambda row, c=center: row.center_id == c) for name, center in self.centers.items()}

    def test_ac15_verdicts(self):
        # FS-0412 AC-15: old and off by 23.58 %: to study again; only one of the two: to watch; neither: up to date; never studied counts as old
        self._departments()
        rows = self._aging()
        self.assertEqual({name: row.verdict for name, row in rows.items()}, {
            "Department B": "restudy", "Department C": "watch", "Department D": "watch", "Department E": "up_to_date", "Department F": "watch"})
        self.assertEqual((rows["Department B"].study_months, rows["Department B"].last_study_date), (14, self.OLD))
        self.assertAlmostEqual(rows["Department B"].variance_percent, 23.58, places=2)

    def test_ac15_twelve_months_are_not_too_old(self):
        # FS-0412 par. 5.4: "older than 12 months": exactly twelve is still good, one day more is not
        works = self._departments()
        works[0][1].last_study_date = date(2027, 3, 31)
        self.assertEqual(self._aging()["Department B"].verdict, "watch")
        works[0][1].last_study_date = date(2027, 3, 30)
        self.assertEqual(self._aging()["Department B"].verdict, "restudy")

    def test_ac15_only_the_last_six_months(self):
        # FS-0412 par. 5.4: a variance of February says nothing in October: B is old, no more than that
        self._departments()
        row = self._aging(date(2028, 10, 31))["Department B"]
        self.assertAlmostEqual(row.variance_percent, 0.0, places=2)
        self.assertEqual(row.verdict, "watch")

    def test_ac15_latest_study_of_the_center(self):
        # FS-0412 par. 5.4: a stopwatch study of the activity counts as much as an interview of the group, also on a version in use
        works = self._departments()
        self._e_approve(self.model)
        self.env["cmc.abc.run"].search([("model_id", "=", self.model.id)]).with_user(self.controller).action_cmc_confirm()
        works[0][0].with_user(self.controller).last_study_date = self.RECENT
        row = self._aging()["Department B"]
        self.assertEqual((row.last_study_date, row.verdict), (self.RECENT, "watch"))

    def test_ac15_approved_survey_is_a_study(self):
        # FS-0412 par. 5.4: the date is set by the system when the Controller approves an interview
        activity, resource = self._work("Inspect", [(self.press, 100)])
        self._e_activity("Test", "A8-TEST", self.process, self.press, "batch", self.setups, self.model)
        self.model.with_user(self.controller).action_cmc_open_surveys(date_from=JAN[0], date_to=JAN[1])
        survey = self.env["cmc.abc.survey"].search([("resource_id", "=", resource.id)])
        for line in survey.line_ids:
            line.percent = 60 if line.activity_id == activity else 40
        survey.action_cmc_fill()
        self.assertFalse(resource.last_study_date)
        with freeze_time(self.RECENT):
            survey.with_user(self.controller).action_cmc_approve()
        self.assertEqual(resource.last_study_date, self.RECENT)
