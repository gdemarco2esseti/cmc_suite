"""FS-0407 - times measured from timesheets, recorded work intervals and the tracked history of the documents; quality control, proposals, lead times.

CONTRACT (on top of a_common)
``cmc.abc.time.measure`` (inherits ``cmc.abc.document.mixin``, same document types as the equations):
- ``name``, ``model_id``, ``company_id``, ``active``, ``activity_id``, ``equation_id`` and ``term_id`` (the time it measures; no term: the base time),
  ``process_id`` (process of a lead time), ``source`` estimate / timesheet / interval / event_log, ``result_type`` work / lead.
- history: ``start_event`` create / enter / leave / previous_same_user, ``start_field``, ``start_value``; ``end_event`` enter / leave, ``end_field``,
  ``end_value``. The values are the technical ones ("posted", or the id of a stage): the history stores labels in the language of who acted.
- interval: ``minutes_field``, the number of the document that holds the recorded minutes (``duration`` of a work order).
- quality: ``pause_minutes`` 30, ``min_minutes`` 1, ``max_factor`` 3 (x the estimate; 0: no maximum), ``outlier_rule`` none / iqr (above Q3 + 3 x the
  interquartile range), ``min_sample`` 30, ``min_coverage`` 60, ``deviation_threshold`` 10, ``permanent_periods`` 2; ``calendar_id`` (required by a lead time).
``cmc.abc.time.detection`` (one per measure and period, launched by the Analyst): ``measure_id``, ``date_from``, ``date_to``, ``company_id``, ``result_type``,
  ``action_cmc_detect()`` (again: replaces), ``event_count``, ``valid_count``, ``excluded_count`` and by reason ``below_min_count``, ``above_max_count``,
  ``outlier_count``, ``over_pause_count``, ``no_previous_count``, ``cancelled_count``; ``coverage`` (%), ``average`` / ``median`` (minutes),
  ``average_hours`` / ``median_hours``, ``estimate`` (of the equation valid in the period), ``deviation`` (%), ``message``, ``proposal_id``,
  ``outcome`` insufficient / within / first_out / proposal (empty for a lead time).
  The period of an event is the date of its end event, of a recorded interval the reference date of its document.
``cmc.abc.time.observation``: ``detection_id``, ``document_model``, ``document_id``, ``date_start``, ``date_end``, ``minutes``, ``status`` valid / excluded,
  ``reason`` below_min / above_max / outlier / over_pause / no_previous / cancelled; ``action_cmc_open_document()``.
``cmc.abc.time.proposal`` (``mail.thread``): ``measure_id``, ``equation_id``, ``term_id``, ``current_minutes``, ``proposed_minutes``, ``detection_ids`` (the periods
  behind it), ``used_cost_effect``, ``unused_cost_effect``, ``state`` proposed / approved / rejected, ``reason``, ``new_equation_id``,
  ``action_cmc_approve()`` / ``action_cmc_reject()`` (Controller).
``cmc.abc.time.path`` (variants): ``name``, ``company_id``, ``document_model``, ``document_domain``, ``date_field``, ``tracked_field``, ``date_from``,
  ``date_to``, ``action_cmc_compute()``, ``document_count``, ``line_ids`` -> ``cmc.abc.time.path.line``: ``path``, ``frequency``, ``share`` (%).
  A path = the old value of the first recorded change, then every new value, without a "Draft" at the head: an order confirms its delivery while creating
  it and leaves no Draft -> Ready behind, a delivery written by hand does; they followed the same path.

Readings of the spec fixed here
- "Previous event of the same user" = the previous end event of the same measure by the same user (consecutive completions), whatever the order of the documents.
- A cancelled document is excluded, but its event still closes the gap of the next one: the work was done.
- PRIVACY: the user is read while the detection runs and is written nowhere: no field, no text. Responsible and Direction read the aggregates only, they have no
  access to the observations; Analyst and Controller see the observations without a name.
- The figures of 600 hours / 2,400 orders are scaled by 100 (AC-04); AC-09 and AC-10 count 1,200 real documents a month.
"""

from datetime import date, datetime, timedelta
from pathlib import Path

import polib
from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.tests.day_common import CompanyDayMixin

from .a_common import EQUATION, JAN_DAY, JAN_FROM, JAN_TO, TERM, TimeCase

MEASURE, DETECTION, OBSERVATION = "cmc.abc.time.measure", "cmc.abc.time.detection", "cmc.abc.time.observation"
PROPOSAL, PATH, PATH_LINE = "cmc.abc.time.proposal", "cmc.abc.time.path", "cmc.abc.time.path.line"
NOVEMBER, DECEMBER = (date(2027, 11, 1), date(2027, 11, 30)), (date(2027, 12, 1), date(2027, 12, 31))

MSG_LEAD = "Lead time includes waits and queues: it cannot feed a cost. Use a working-time method."
MSG_TRACKED = "The chosen state changes are not recorded in the history of the document %s."
MSG_COVERAGE = "Only %s%% of the events can be used: the method is not reliable for this activity."
MSG_REASON = "Indicate why you reject the proposal."
ITALIAN = {
    MSG_LEAD: "Il tempo di attraversamento comprende attese e code: non può alimentare un costo. Usa un metodo di tempo di lavoro.",
    MSG_TRACKED: "I passaggi di stato scelti non sono registrati nella storia del documento %s.",
    MSG_COVERAGE: "Solo il %s%% degli eventi è usabile: il metodo non è affidabile per questa attività.",
    MSG_REASON: "Indica perché respingi la proposta.",
}


class Fs0407Case(TimeCase):
    CONTRACT = {
        **TimeCase.CONTRACT,
        MEASURE: (
            "name", "model_id", "company_id", "active", "activity_id", "equation_id", "term_id", "process_id", "source", "result_type", "document_model",
            "document_domain", "date_field", "start_event", "start_field", "start_value", "end_event", "end_field", "end_value", "minutes_field",
            "pause_minutes", "min_minutes", "max_factor", "outlier_rule", "min_sample", "min_coverage", "deviation_threshold", "permanent_periods", "calendar_id",
        ),
        DETECTION: (
            "measure_id", "date_from", "date_to", "company_id", "result_type", "observation_ids", "event_count", "valid_count", "excluded_count",
            "below_min_count", "above_max_count", "outlier_count", "over_pause_count", "no_previous_count", "cancelled_count", "coverage", "average", "median",
            "average_hours", "median_hours", "estimate", "deviation", "message", "outcome", "proposal_id",
        ),
        OBSERVATION: ("detection_id", "document_model", "document_id", "date_start", "date_end", "minutes", "status", "reason"),
        PROPOSAL: (
            "measure_id", "equation_id", "term_id", "current_minutes", "proposed_minutes", "detection_ids", "used_cost_effect", "unused_cost_effect", "state",
            "reason", "new_equation_id", "message_ids",
        ),
        PATH: ("name", "company_id", "document_model", "document_domain", "date_field", "tracked_field", "date_from", "date_to", "document_count", "line_ids"),
        PATH_LINE: ("path", "frequency", "share"),
    }
    METHODS = {
        **TimeCase.METHODS, DETECTION: ("action_cmc_detect",), PROPOSAL: ("action_cmc_approve", "action_cmc_reject"), PATH: ("action_cmc_compute",),
        OBSERVATION: ("action_cmc_open_document",),
    }

    # ---- measures and detections ---------------------------------------------

    def _measure(self, equation=None, user=None, **vals):
        """A measure of the base time of ``equation`` on its own documents, by the Controller."""
        base = {"name": "Measure", "model_id": self.model.id, "source": "interval", "result_type": "work", "min_sample": 5}
        if equation:
            base.update({
                "name": equation.name, "activity_id": equation.activity_id.id, "equation_id": equation.id, "document_model": equation.document_model,
                "document_domain": equation.document_domain, "date_field": equation.date_field, "minutes_field": "unit_amount"})
        return self.env(user=user or self.controller)[MEASURE].create({**base, **vals})

    def _detect(self, measure, period=(JAN_FROM, JAN_TO), user=None):
        detection = self.env(user=user or self.analyst)[DETECTION].create({"measure_id": measure.id, "date_from": period[0], "date_to": period[1]})
        detection.action_cmc_detect()
        return detection

    def _proposals(self, measure):
        return self.env[PROPOSAL].search([("measure_id", "=", measure.id)])

    def _minutes(self, detection, status="valid"):
        """The minutes of the observations, in the order of their end."""
        return detection.observation_ids.filtered(lambda o: o.status == status).sorted(lambda o: (o.date_end or datetime.min, o.id)).mapped("minutes")

    def _reasons(self, detection):
        return sorted(detection.observation_ids.filtered(lambda o: o.status == "excluded").mapped("reason"))

    def _t_flush(self):
        """The history of a document is written at the end of the transaction."""
        self.env.flush_all()
        self.cr.flush()

    # ---- timed work of the jobs ----------------------------------------------

    def _timed(self, minutes, estimate=40, name="Set up by hand", day=JAN_DAY, **vals):
        """A measure on jobs that lasted ``minutes`` each."""
        equation = self._t_equation(self._t_activity(name, "T-%s" % name[-4:].upper()), estimate)
        for value in minutes:
            self._t_jobs(name, quantity=value, day=day)
        return self._measure(equation, **vals)


class BillCase(Fs0407Case):
    """Vendor bills posted by a clerk with her own user."""

    BILLS = ((9, 0), (9, 7), (9, 13), (9, 21), (10, 5), (10, 12), (10, 18))

    @classmethod
    def _t_build(cls):
        cls.clerk = cls._a_user("f204_adele", "account.group_account_invoice", name="Adele Clerk")
        expense, payable = cls.env["account.account"].create([
            {"name": "Purchases", "code": "F204600", "account_type": "expense", "company_ids": [Command.set(cls.company_a.ids)]},
            {"name": "Vendors", "code": "F204400", "account_type": "liability_payable", "reconcile": True, "company_ids": [Command.set(cls.company_a.ids)]},
        ])
        cls.expense = expense
        cls.bills = cls.env["account.journal"].create({
            "name": "Bills", "code": "F204", "type": "purchase", "default_account_id": expense.id, "company_id": cls.company_a.id})
        cls.vendor = cls.env["res.partner"].create({"name": "Vendor"})
        cls.vendor.with_company(cls.company_a).property_account_payable_id = payable
        cls.register = cls._t_activity("Register the vendor bill", "T-BILL", center=cls.purchasing)
        cls.bill_equation = cls._t_equation(
            cls.register, 8, document_model="account.move", document_domain="[('move_type', '=', 'in_invoice')]", date_field="invoice_date")

    def _bill_measure(self, **vals):
        return self._measure(self.bill_equation, **{
            "source": "event_log", "start_event": "previous_same_user", "end_event": "enter", "end_field": "state", "end_value": "posted",
            "minutes_field": False, **vals})

    def _post(self, times, user=None, day=JAN_DAY):
        """Bills posted at ``times`` of ``day``, one by one."""
        user = user or self.clerk
        env = self.env(user=user, context=dict(self.env.context, lang=user.lang))
        moves = env["account.move"]
        for hour, minute in times:
            with freeze_time(datetime(day.year, day.month, day.day, hour, minute)):
                move = env["account.move"].create({
                    "move_type": "in_invoice", "partner_id": self.vendor.id, "invoice_date": day, "journal_id": self.bills.id,
                    "invoice_line_ids": [Command.create({"name": "Goods", "quantity": 1, "price_unit": 10, "account_id": self.expense.id, "tax_ids": []})]})
                self._t_flush()
                move.action_post()
                self._t_flush()
            moves |= move
        return moves


@tagged("post_install", "-at_install")
class TestFs0407Bills(CompanyDayMixin, BillCase):
    # ---- US-01: the measure -----------------------------------------------------

    def test_ac01_measure_on_the_history(self):
        # FS-0407 AC-01: end = the bill becomes Posted, start = the previous event of the same user; the thresholds have their defaults
        measure = self._bill_measure()
        self.assertTrue(measure.active)
        self.assertRecordValues(measure, [{
            "source": "event_log", "result_type": "work", "pause_minutes": 30.0, "min_minutes": 1.0, "max_factor": 3.0, "outlier_rule": "none",
            "min_coverage": 60.0, "deviation_threshold": 10.0, "permanent_periods": 2, "company_id": self.company_a.id,
        }])
        defaults = self.env[MEASURE].default_get(["min_sample", "result_type"])
        self.assertEqual(defaults, {"min_sample": 30, "result_type": "work"})

    def test_events_after_midnight_are_of_the_month_of_the_company(self):
        # DL-547: posted at 23:50 of 31 January and at 00:30 of 1 February in Italy
        self._set_company_zone(self.company_a)
        self._post([(22, 50), (23, 30)], day=date(2027, 1, 31))
        measure = self._bill_measure(max_factor=0)
        for env in self._callers(self.analyst):
            counts = []
            for period in ((JAN_FROM, JAN_TO), (date(2027, 2, 1), date(2027, 2, 28))):
                detection = env[DETECTION].create({"measure_id": measure.id, "date_from": period[0], "date_to": period[1]})
                detection.action_cmc_detect()
                counts.append(detection.event_count)
            self.assertEqual(counts, [1, 1])

    def test_spread_of_the_times_warns_on_a_transaction_driver(self):
        # FS-0403 par. 11, rule 2: 10, 10, 100: spread 106 %: the count of the bills does not follow the work
        message = "The executions have very different durations: consider a duration or weighted driver."
        measure = self._timed([10, 10, 100], estimate=40, max_factor=0, min_sample=1)
        activity = measure.equation_id.activity_id
        detection = self._detect(measure)
        self.assertAlmostEqual(detection.variation, 106.07, places=2)
        self.assertFalse(detection.driver_warning, "no transaction driver")
        driver = self.env["cmc.cost.driver"].create({"name": "Bills", "code": "T-BILLS", "measure_type": "transaction", "cmc_abc_level": "batch"})
        activity.driver_id = driver
        self.assertEqual(detection.with_user(self.controller).driver_warning, message)
        measure.variation_threshold = 110
        self.assertFalse(detection.driver_warning)
        measure.variation_threshold = 50
        driver.measure_type = "duration"
        self.assertFalse(detection.driver_warning)

    def test_ac02_step_that_is_not_tracked(self):
        # FS-0407 AC-02: the reference of a bill leaves no trace in its history: refused, at the start and at the end
        label = dict(self.env[MEASURE]._cmc_document_models())["account.move"]
        for vals in ({"start_event": "enter", "start_field": "auto_post", "start_value": "no"}, {"end_field": "auto_post", "end_value": "no"}):
            with self.subTest(vals=vals), self._a_refused(MSG_TRACKED % label):
                self._bill_measure(**vals)

    def test_ac02_step_that_does_not_exist(self):
        # FS-0407 par. 5.1: a wrong field, a wrong state or a missing step is refused when it is written
        for vals in ({"end_field": "no_such_field"}, {"end_value": "no_such_state"}, {"end_event": False}, {"start_event": False},
                     {"start_event": "enter", "start_field": "state", "start_value": False}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self._bill_measure(**vals)

    # ---- US-03: consecutive events of the same user -------------------------------

    def test_ac05_consecutive_events(self):
        # FS-0407 AC-05: 7, 6, 8, 7, 6 minutes; 09:00 has nothing before, 10:05 comes 44 minutes later; 71.4 %, 6.8, -15 %
        bills = self._post(self.BILLS)
        detection = self._detect(self._bill_measure())
        self.assertEqual(self._minutes(detection), [7.0, 6.0, 8.0, 7.0, 6.0])
        excluded = detection.observation_ids.filtered(lambda o: o.status == "excluded").sorted("date_end")
        self.assertRecordValues(excluded, [
            {"document_id": bills[0].id, "reason": "no_previous", "document_model": "account.move"},
            {"document_id": bills[4].id, "reason": "over_pause", "document_model": "account.move"},
        ])
        self.assertRecordValues(detection, [{
            "event_count": 7, "valid_count": 5, "excluded_count": 2, "no_previous_count": 1, "over_pause_count": 1, "average": 6.8, "median": 7.0,
            "estimate": 8.0, "outcome": "first_out",
        }])
        self.assertAlmostEqual(detection.coverage, 71.4, places=1)
        self.assertAlmostEqual(detection.deviation, -15.0, places=2)
        self.assertFalse(self._proposals(detection.measure_id))

    def test_ac05_pause_of_exactly_thirty_minutes(self):
        # FS-0407 par. 5.1: "beyond the threshold" is not work: 30 minutes are, 31 are not
        self._post([(9, 0), (9, 30), (10, 1)])
        detection = self._detect(self._bill_measure(min_sample=1, max_factor=0))
        self.assertEqual(self._minutes(detection), [30.0])
        self.assertEqual(self._reasons(detection), ["no_previous", "over_pause"])

    def test_ac05_each_user_has_his_own_sequence(self):
        # FS-0407 AC-05: "of the same user": two clerks at work together do not shorten each other's times
        other = self._a_user("f204_bruno", "account.group_account_invoice", name="Bruno Clerk")
        self._post([(9, 0), (9, 10)])
        self._post([(9, 5), (9, 17)], user=other)
        detection = self._detect(self._bill_measure(min_sample=1))
        self.assertEqual(self._minutes(detection), [10.0, 12.0])
        self.assertEqual(detection.no_previous_count, 2)

    def test_ac05_language_of_the_clerk(self):
        # the history stores the label of the state in the language of who acted: a French clerk posts bills too
        self.env["res.lang"]._activate_lang("fr_FR")
        posted = self.env["ir.model.fields.selection"].search([("field_id.model", "=", "account.move"), ("field_id.name", "=", "state"), ("value", "=", "posted")])
        posted.with_context(lang="fr_FR").name = "Comptabilisé"
        self.clerk.lang = "fr_FR"
        self._post([(9, 0), (9, 7)])
        self.clerk.lang = "en_US"
        self._post([(9, 13)])
        detection = self._detect(self._bill_measure(min_sample=1))
        self.assertEqual(self._minutes(detection), [7.0, 6.0])

    def test_other_periods_and_filters_stay_out(self):
        # FS-0407 par. 5.2: the events of the month, on the documents of the filter; the last day is whole
        self._post([(9, 0), (9, 7)])
        self._post([(9, 0), (9, 6)], day=date(2027, 1, 31))
        self._post([(9, 0), (9, 9)], day=date(2027, 2, 1))
        measure = self._bill_measure(min_sample=1)
        self.assertEqual(self._detect(measure).event_count, 4)
        measure.document_domain = "[('move_type', '=', 'in_refund')]"
        self.assertEqual(self._detect(measure, (date(2027, 2, 1), date(2027, 2, 28))).event_count, 0)

    # ---- US-04: quality -------------------------------------------------------------

    def test_ac08_cancelled_document(self):
        # FS-0407 AC-08: the bill of 09:13 was cancelled after the posting: out with its reason, and valid + excluded = events read
        bills = self._post(self.BILLS)
        with freeze_time("2027-01-20 10:00:00"):
            bills[2].button_draft()
            self._t_flush()
            bills[2].button_cancel()
            self._t_flush()
        detection = self._detect(self._bill_measure(min_sample=1))
        self.assertEqual(self._minutes(detection), [7.0, 8.0, 7.0, 6.0])
        self.assertEqual(self._reasons(detection), ["cancelled", "no_previous", "over_pause"])
        self.assertRecordValues(detection, [{"event_count": 7, "valid_count": 4, "excluded_count": 3, "cancelled_count": 1}])

    def test_open_the_document_of_an_observation(self):
        # FS-0407 par. 8.3: an observation opens its document for who may read it: here not the Analyst
        bills = self._post([(9, 0), (9, 7)])
        detection = self._detect(self._bill_measure(min_sample=1))
        observation = detection.observation_ids.filtered(lambda o: o.status == "valid")
        self.assertFalse(self.env["account.move"].with_user(self.analyst).has_access("read"))
        with self.assertRaises(AccessError):
            observation.with_user(self.analyst).action_cmc_open_document()
        accountant = self._a_user("f204_accountant", "cmc_base.group_cmc_user,account.group_account_invoice")
        action = observation.with_user(accountant).action_cmc_open_document()
        self.assertEqual((action["res_model"], action["res_id"]), ("account.move", bills[1].id))

    # ---- privacy ------------------------------------------------------------------------

    def test_ac15_responsible_sees_no_name(self):
        # FS-0407 AC-15: Mario reads averages and counts of his centre; the observations of the only clerk are not his to read
        self._post(self.BILLS)
        detection = self._detect(self._bill_measure())
        for user in (self.responsible, self.direction):
            with self.subTest(user=user.login):
                seen = self.env(user=user)[DETECTION].search([("measure_id", "=", detection.measure_id.id)])
                self.assertRecordValues(seen, [{"average": 6.8, "median": 7.0, "valid_count": 5, "excluded_count": 2}])
                self.assertFalse(self.env(user=user)[OBSERVATION].has_access("read"))

    def test_ac15_the_user_is_written_nowhere(self):
        # FS-0407 par. 11 / invariant 6: not a matter of rights: the name is not in the data, for the Controller either
        self._post(self.BILLS)
        detection = self._detect(self._bill_measure()).with_user(self.controller)
        for record in (detection, detection.observation_ids):
            people = [name for name, field in record._fields.items() if field.comodel_name in ("res.users", "hr.employee", "res.partner")
                      and name not in ("create_uid", "write_uid")]
            self.assertFalse(people, record._name)
            text = str(record.read([name for name in record._fields if name not in ("create_uid", "write_uid")]))
            self.assertNotIn("Adele", text)
            self.assertNotIn("f204_adele", text)
            self.assertNotIn(self.clerk, record.create_uid | record.write_uid)

    # ---- roles --------------------------------------------------------------------------

    def test_role_analyst_detects_controller_defines(self):
        # FS-0407 par. 3: the Analyst launches, the Controller defines, Responsible and Direction look
        with self.assertRaises(AccessError):
            self._bill_measure(user=self.analyst)
        measure = self._bill_measure()
        with self.assertRaises(AccessError):
            measure.with_user(self.analyst).pause_minutes = 60
        for user in (self.responsible, self.direction):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self._detect(measure, user=user)
        self._post([(9, 0), (9, 7)])
        self.assertEqual(self._detect(measure).event_count, 2, "without any right on the bills")

    def test_role_responsible_sees_his_centres(self):
        # FS-0407 par. 3: the detections of Purchasing, not those of the Warehouse
        mine = self._detect(self._bill_measure())
        other = self._detect(self._timed([40] * 5))
        seen = self.env(user=self.responsible)[DETECTION].search([("id", "in", (mine | other).ids)])
        self.assertEqual(seen, mine)

    def test_other_company(self):
        # DL-368: the detection reads with more rights than the user: the company is the only limit left
        company_b = self.env["res.company"].create({"name": "CMC F2-04 B"})
        self._post([(9, 0), (9, 7)])
        detection = self._detect(self._bill_measure(min_sample=1))
        stranger = self._a_user("f204_measure_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=stranger, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        model_b = env_b["cmc.abc.model"].create({
            "name": "Model B", "company_id": company_b.id, "date_from": JAN_FROM, "date_to": date(2027, 12, 31), "assumptions": "Own"})
        measure = env_b[MEASURE].create({
            "name": "Bills of B", "model_id": model_b.id, "source": "event_log", "result_type": "work", "document_model": "account.move",
            "document_domain": "[]", "date_field": "invoice_date", "start_event": "previous_same_user", "end_event": "enter", "end_field": "state",
            "end_value": "posted"})
        detection_b = env_b[DETECTION].create({"measure_id": measure.id, "date_from": JAN_FROM, "date_to": JAN_TO})
        detection_b.action_cmc_detect()
        self.assertEqual(detection_b.event_count, 0)
        for record in (detection, detection.measure_id):
            self.assertFalse(env_b[record._name].search([("id", "=", record.id)]))


@tagged("post_install", "-at_install")
class TestFs0407Sources(Fs0407Case):
    # ---- US-02: work orders and timesheets ------------------------------------------

    def test_ac03_setup_times_of_the_work_orders(self):
        # FS-0407 AC-03: ten setups: 180 above 3 x 40, 0.5 below 1 minute; average 40.625, median 40.5, +1.56 %: within the threshold
        self._need("mrp.workorder")
        self._t_warehouse()
        with freeze_time("2027-01-15 10:00:00"):
            center = self.env["mrp.workcenter"].create({"name": "CN machine", "company_id": self.company_a.id})
            production = self.env["mrp.production"].with_company(self.company_a).create({
                "product_id": self.p1.id, "product_qty": 1, "company_id": self.company_a.id})
            orders = self.env["mrp.workorder"].create([{"name": "Setup", "production_id": production.id, "workcenter_id": center.id} for _i in range(10)])
            for order, minutes in zip(orders, (38, 42, 40, 45, 39, 41, 180, 37, 43, 0.5)):
                order.duration = minutes
            orders.button_finish()
        equation = self._t_equation(
            self._t_activity("Set up the CN machine", "T-CN"), 40, document_model="mrp.workorder", date_field="date_finished",
            document_domain="[('state', '=', 'done'), ('name', '=', 'Setup')]", object_path="production_id.product_id")
        measure = self._measure(equation, minutes_field="duration")
        detection = self._detect(measure)
        self.assertRecordValues(detection, [{
            "event_count": 10, "valid_count": 8, "excluded_count": 2, "above_max_count": 1, "below_min_count": 1, "average": 40.625, "median": 40.5,
            "estimate": 40.0, "outcome": "within",
        }])
        self.assertAlmostEqual(detection.deviation, 1.56, places=2)
        excluded = {o.document_id: o.reason for o in detection.observation_ids if o.status == "excluded"}
        self.assertEqual(excluded, {orders[6].id: "above_max", orders[9].id: "below_min"})
        self.assertFalse(self._proposals(measure))

    def test_ac04_timesheet(self):
        # FS-0407 AC-04, scaled by 100: 6 hours on "Issue the purchase orders" / 24 orders confirmed in the period = 15 minutes
        self._need("purchase.order")
        issue = self._t_activity("Issue the purchase orders", "T-PO", center=self.purchasing)
        hour = self.env.ref("uom.product_uom_hour")
        for hours, day in ((4, JAN_DAY), (2, JAN_TO), (5, date(2027, 2, 1))):
            self.env["account.analytic.line"].create({
                "name": "Orders", "account_id": self.purchasing.id, "company_id": self.company_a.id, "date": day, "amount": 0.0, "unit_amount": hours,
                "product_uom_id": hour.id, "cmc_activity_id": issue.id})
        self._t_warehouse()
        with freeze_time("2027-01-15 10:00:00"):
            orders = self.env["purchase.order"].with_company(self.company_a).create([{
                "partner_id": self.customer_a.id, "company_id": self.company_a.id,
                "order_line": [Command.create({"product_id": self.p1.id, "product_qty": 1, "price_unit": 1})]} for _i in range(25)])
            orders[:24].button_confirm()
        equation = self._t_equation(issue, 14, document_model="purchase.order", document_domain="[('state', '=', 'purchase')]", date_field="date_approve")
        detection = self._detect(self._measure(equation, source="timesheet", minutes_field=False))
        self.assertAlmostEqual(detection.average, 15.0, places=2)
        self.assertRecordValues(detection, [{"event_count": 24, "valid_count": 24, "excluded_count": 0, "outcome": "within", "estimate": 14.0}])
        self.assertAlmostEqual(detection.deviation, 7.14, places=2)

    def test_timesheet_without_executions(self):
        # FS-0407 par. 7.4: hours without documents (or documents without hours) measure nothing: insufficient, no division, no proposal at zero minutes
        activity = self._t_activity("Issue the purchase orders", "T-PO")
        measure = self._measure(self._t_equation(activity, 14), source="timesheet", minutes_field=False, permanent_periods=1, min_sample=1)
        self.assertEqual(self._detect(measure).outcome, "insufficient")
        self._t_jobs(activity.name, count=3)
        self.assertEqual(self._detect(measure, (JAN_FROM, JAN_TO)).outcome, "insufficient")
        self.assertFalse(self._proposals(measure))

    def test_estimate_needs_no_document(self):
        # FS-0407 par. 5.1: an estimate is a judgement: no document behind it, and nothing to detect
        measure = self._measure(source="estimate", activity_id=self._t_activity("Think", "T-THI").id)
        self.assertFalse(measure.document_model)
        with self.assertRaises(UserError):
            self._detect(measure)
        with self.assertRaises(ValidationError):
            self._measure(source="interval", document_model=False)

    # ---- US-04: quality -----------------------------------------------------------------

    def test_ac06_sample_too_small(self):
        # FS-0407 AC-06: 8 valid observations of the 30 wanted: nothing is said, however far they are from the estimate
        measure = self._timed([20] * 8, min_sample=30, permanent_periods=1)
        detection = self._detect(measure)
        self.assertRecordValues(detection, [{"valid_count": 8, "outcome": "insufficient", "average": 20.0}])
        self.assertFalse(self._proposals(measure))

    def test_ac07_coverage_too_low(self):
        # FS-0407 AC-07: 50 events out of 100: the Analyst reads that the method does not fit the activity
        measure = self._timed([20] * 50 + [0.5] * 50, permanent_periods=1)
        detection = self._detect(measure)
        self.assertRecordValues(detection, [{"event_count": 100, "valid_count": 50, "coverage": 50.0, "outcome": "insufficient", "message": MSG_COVERAGE % 50}])
        self.assertFalse(self._proposals(measure))

    def test_ac07_coverage_at_the_limit(self):
        # FS-0407 par. 5.1: the minimum is reached: 60 out of 100 are enough
        detection = self._detect(self._timed([40] * 6 + [0.5] * 4))
        self.assertRecordValues(detection, [{"coverage": 60.0, "outcome": "within", "message": False}])

    def test_outliers(self):
        # FS-0407 par. 5.1: under the maximum of 120, but above Q3 + 3 x the interquartile range: out only when the rule is on
        minutes = [38, 39, 40, 40, 41, 41, 42, 42, 43, 45, 100]
        measure = self._timed(minutes, outlier_rule="iqr")
        self.assertRecordValues(self._detect(measure), [{"valid_count": 10, "outlier_count": 1, "above_max_count": 0, "average": 41.1}])
        measure.outlier_rule = "none"
        self.assertRecordValues(self._detect(measure, (JAN_FROM, JAN_TO)), [{"valid_count": 11, "outlier_count": 0}])

    def test_threshold_of_exactly_ten_percent(self):
        # FS-0407 par. 5.1: +-10 % is the tolerance: 44 on 40 is within, 44.5 is not
        self.assertEqual(self._detect(self._timed([44] * 5)).outcome, "within")
        self.assertEqual(self._detect(self._timed([44.5] * 5, name="Set up again")).outcome, "first_out")

    def test_detection_again_replaces(self):
        # FS-0407 par. 5.2: one detection for a measure and a period: launched again it reads the documents again
        measure = self._timed([40] * 5)
        first = self._detect(measure)
        self._t_jobs("Set up by hand", quantity=46)
        first.action_cmc_detect()
        self.assertEqual((first.event_count, len(first.observation_ids)), (6, 6))
        self._detect(measure)
        self.assertEqual(self.env[DETECTION].search_count([("measure_id", "=", measure.id)]), 1)

    # ---- lead time never feeds a cost ------------------------------------------------------

    def _calendar(self):
        return self.env["resource.calendar"].create({"name": "Office 40 h", "company_id": self.company_a.id, "tz": "UTC"})

    def test_ac13_lead_time_cannot_feed_an_equation(self):
        # FS-0407 AC-13: refused at creation, when it is linked later, and when a working time turns into a lead time
        equation = self._t_equation(self._t_activity("Handle the customer order", "T-HCO"), 5)
        calendar = self._calendar()
        with self._a_refused(MSG_LEAD):
            self._measure(equation, result_type="lead", calendar_id=calendar.id)
        lead = self._measure(
            result_type="lead", calendar_id=calendar.id, document_model="account.analytic.line", document_domain="[]", date_field="date",
            minutes_field="unit_amount")
        with self._a_refused(MSG_LEAD):
            lead.equation_id = equation
        with self._a_refused(MSG_LEAD):
            self._measure(equation).write({"result_type": "lead", "calendar_id": calendar.id})

    def test_lead_time_needs_a_calendar(self):
        # FS-0407 par. 5.1: without a calendar the nights would count
        with self.assertRaises(ValidationError):
            self._measure(result_type="lead", document_model="account.analytic.line", document_domain="[]", date_field="date", minutes_field="unit_amount")

    # ---- shipped examples, access cost, messages ---------------------------------------------

    def test_example_measures(self):
        # FS-0407 par. 6: the examples come archived with the sample dictionary, for the installed documents
        model = self._a_model("Sample", year=2030)
        for _i in range(2):
            model.with_user(self.controller).action_cmc_load_sample()
        measures = self.env[MEASURE].with_context(active_test=False).search([("model_id", "=", model.id)])
        self.assertFalse(any(measures.mapped("active")))
        wanted = [name for name in ("mrp.workorder", "account.move", "stock.picking", "sale.order", "project.task", "crm.lead") if name in self.env]
        self.assertEqual(sorted(measures.mapped("document_model")), sorted(wanted))
        self.assertEqual(set(measures.filtered(lambda m: m.document_model == "sale.order").mapped("result_type")), {"lead"})

    def test_new_model_version_copies_the_measures(self):
        # FS-0412 AC-05: the measure of the copy times the equation of the copy
        self._timed([])
        self._t_approve()
        new = self._a_new_version(self.model)
        copy = self.env[MEASURE].search([("model_id", "=", new.id)])
        self.assertRecordValues(copy, [{"name": "Set up by hand", "source": "interval", "min_sample": 5, "minutes_field": "unit_amount"}])
        self.assertEqual((copy.equation_id.model_id, copy.activity_id.model_id), (new, new))

    def test_detection_query_count(self):
        # access cost: 1,000 recorded intervals cost the queries of 20 plus the batches of their inserts
        def cost(size, month):
            self._t_jobs("Set up by hand", count=size, quantity=40, day=date(2027, month, 15))
            detection = self.env(user=self.analyst)[DETECTION].create({
                "measure_id": measure.id, "date_from": date(2027, month, 1), "date_to": date(2027, month, 28)})
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            detection.action_cmc_detect()
            self.env.flush_all()
            queries = self.cr.sql_log_count - start
            self.assertEqual(detection.valid_count, size)
            return queries

        measure = self._timed([])
        cost(1, 5)
        small = cost(20, 6)
        self.assertLess(cost(1000, 7) - small, 40)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0407 par. 11: the Italian user reads the text of the spec
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0407Proposals(Fs0407Case):
    """Registering the vendor bills: 1,200 a month, 8 minutes by estimate, 0.60 a minute in the group Administration."""

    @classmethod
    def _t_build(cls):
        cls.office = cls._a_center("Administration", manager=cls.responsible)
        for month in (11, 12):
            cls._a_cost(cls.office, 60000, day=date(2027, month, 15))
        cls.admin = cls._t_group(
            "Administration", cls._t_resource("Office people", "F204AD", cls.office), unit_count=10, theoretical_minutes=10000, practical_percent=100,
            standard_cost=60000)
        cls.register = cls._t_activity("Register the vendor bill", "T-BILL", center=cls.office)
        cls.equation = cls._t_equation(cls.register, 8, group_id=cls.admin.id)
        cls.measure = cls.env(user=cls.controller)[MEASURE].create({
            "name": "Register the vendor bill", "model_id": cls.model.id, "source": "interval", "result_type": "work", "min_sample": 5,
            "activity_id": cls.register.id, "equation_id": cls.equation.id, "document_model": "account.analytic.line",
            "document_domain": cls.equation.document_domain, "date_field": "date", "minutes_field": "unit_amount"})

    def _month(self, period, minutes=6.8, count=1200):
        self._t_jobs("Register the vendor bill", count=count, quantity=minutes, day=period[0] + timedelta(days=14))

    def _proposal(self, count=1200, **vals):
        """The proposal of AC-09."""
        self.measure.write(vals)
        for period in (NOVEMBER, DECEMBER):
            self._month(period, count=count)
            self._detect(self.measure, period)
        return self._proposals(self.measure)

    def _december_run(self):
        run = self._t_run(date_from=DECEMBER[0], date_to=DECEMBER[1])
        self.assertAlmostEqual(self._e_row(run, self.register).total_cost, 5760.0, places=2)
        return run

    # ---- US-05 --------------------------------------------------------------------------------

    def test_ac09_second_period_out_makes_a_proposal(self):
        # FS-0407 AC-09: November is the first period out; December makes the proposal 8.0 -> 6.8, -864 used and +864 unused
        self._month(NOVEMBER)
        first = self._detect(self.measure, NOVEMBER)
        self.assertRecordValues(first, [{"outcome": "first_out", "average": 6.8, "proposal_id": False}])
        self.assertFalse(self._proposals(self.measure))
        self._month(DECEMBER)
        second = self._detect(self.measure, DECEMBER)
        proposal = self._proposals(self.measure)
        self.assertRecordValues(proposal, [{
            "state": "proposed", "equation_id": self.equation.id, "term_id": False, "current_minutes": 8.0, "proposed_minutes": 6.8,
            "used_cost_effect": -864.0, "unused_cost_effect": 864.0,
        }])
        self.assertEqual(proposal.detection_ids.sorted("date_from"), first | second)
        self.assertRecordValues(second, [{"outcome": "proposal", "proposal_id": proposal.id}])
        self.assertAlmostEqual(second.deviation, -15.0, places=2)
        self.assertEqual(self.equation.base_minutes, 8.0, "nothing moves before the approval")

    def test_ac09_periods_must_be_consecutive(self):
        # FS-0407 par. 11: a permanent change is N periods in a row: a month within, or a month nobody measured, starts again
        self._month(NOVEMBER, count=10)
        self._detect(self.measure, NOVEMBER)
        self._month(DECEMBER, minutes=8, count=10)
        self.assertEqual(self._detect(self.measure, DECEMBER).outcome, "within")
        for period in ((date(2028, 1, 1), date(2028, 1, 31)), (date(2028, 3, 1), date(2028, 3, 31))):
            self._month(period, count=10)
            self.assertEqual(self._detect(self.measure, period).outcome, "first_out")
        self.assertFalse(self._proposals(self.measure))

    def test_ac09_number_of_periods_is_a_parameter(self):
        # FS-0407 par. 5.1: three periods when the Controller wants three
        self.assertFalse(self._proposal(count=10, permanent_periods=3))
        january = (date(2028, 1, 1), date(2028, 1, 31))
        self._month(january, count=10)
        self.assertEqual(self._detect(self.measure, january).outcome, "proposal")
        self.assertEqual(len(self._proposals(self.measure).detection_ids), 3)

    def test_ac09_detection_again_keeps_one_proposal(self):
        # FS-0407 par. 5.3: one open proposal for a time, however many times December is read
        proposal = self._proposal(count=10)
        self._detect(self.measure, DECEMBER)
        self.assertEqual(len(self._proposals(self.measure).filtered(lambda p: p.state == "proposed")), 1)
        self.assertTrue(proposal)

    def _terms_measured(self, minutes):
        """The equation 8 + 5 if foreign on documents that lasted ``minutes``: the last detection."""
        self.equation.with_user(self.controller).term_ids = [Command.create(self._t_condition(5, "[('unit_amount', '>', 0)]", "foreign"))]
        for period in (NOVEMBER, DECEMBER):
            self._month(period, minutes=minutes, count=40)
            detection = self._detect(self.measure, period)
        return detection

    def test_measure_of_the_base_reads_the_whole_equation(self):
        # the measured time is that of the document: base and terms together, or the terms would count twice
        self.assertRecordValues(self._terms_measured(13), [{"estimate": 13.0, "deviation": 0.0, "outcome": "within"}])
        self.assertFalse(self._proposals(self.measure))

    def test_proposal_on_the_base_keeps_the_terms(self):
        detection = self._terms_measured(16)
        self.assertRecordValues(detection, [{"estimate": 13.0, "average": 16.0, "outcome": "proposal"}])
        proposal = self._proposals(self.measure)
        self.assertRecordValues(proposal, [{"current_minutes": 8.0, "proposed_minutes": 11.0, "used_cost_effect": 72.0}])
        proposal.with_user(self.controller).action_cmc_approve()
        document = self.env["account.analytic.line"].search([("name", "=", "Register the vendor bill")], limit=1)
        self.assertEqual(proposal.new_equation_id._cmc_evaluate(document)[document.id]["minutes"], 16.0)

    def test_base_that_cannot_explain_the_deviation(self):
        detection = self._terms_measured(4)
        self.assertEqual(detection.outcome, "first_out")
        self.assertIn("measure the terms", detection.message)
        self.assertFalse(self._proposals(self.measure))

    def test_ac10_approval_opens_a_new_version(self):
        # FS-0407 AC-10: v2 from January 2028 with 6.8 minutes, its origin written; the confirmed December keeps its 5,760.00
        proposal = self._proposal()
        self._t_approve()
        december = self._december_run()
        december.with_user(self.controller).action_cmc_confirm()
        with freeze_time("2028-01-10 09:00:00"):
            proposal.with_user(self.controller).action_cmc_approve()
        self.assertEqual(proposal.state, "approved")
        self.assertRecordValues(proposal.new_equation_id, [{
            "version": 2, "previous_id": self.equation.id, "date_from": date(2028, 1, 1), "base_minutes": 6.8, "base_source": "interval",
            "base_source_date": date(2028, 1, 10), "activity_id": self.register.id, "group_id": self.admin.id,
        }])
        self.assertRecordValues(self.equation, [{"version": 1, "base_minutes": 8.0, "date_to": DECEMBER[1]}])
        self.assertAlmostEqual(self._e_row(december, self.register).total_cost, 5760.0, places=2)
        january = (date(2028, 1, 1), date(2028, 1, 31))
        self._month(january, count=100)
        self.assertAlmostEqual(self._e_row(self._t_run(date_from=january[0], date_to=january[1]), self.register).total_cost, 408.0, places=2)
        self.assertRecordValues(self._detect(self.measure, january), [{"estimate": 6.8, "outcome": "within"}])

    def test_ac10_december_computed_again_gives_the_same(self):
        # invariant 4: December stays with version 1 also when it is computed after the approval
        self._proposal().with_user(self.controller).action_cmc_approve()
        self._december_run()

    def test_ac10_only_the_time_that_was_measured(self):
        # FS-0407 par. 5.1: the measure of a term changes that term; base time and other terms go on as they are
        self.env(user=self.controller)[TERM].create({"equation_id": self.equation.id, "name": "per bill", "kind": "quantity", "minutes": 5, "quantity_path": "unit_amount"})
        term = self.equation.term_ids
        proposal = self._proposal(count=10, term_id=term.id)
        self.assertRecordValues(proposal, [{"term_id": term.id, "current_minutes": 5.0, "proposed_minutes": 6.8}])
        proposal.with_user(self.controller).action_cmc_approve()
        new = proposal.new_equation_id
        self.assertEqual((new.base_minutes, new.term_ids.minutes, new.term_ids.source), (8.0, 6.8, "interval"))
        self.assertEqual(term.minutes, 5.0)

    def test_ac11_rejection_needs_a_reason(self):
        # FS-0407 AC-11: no reason, no rejection; with a reason the equation stays as it is
        proposal = self._proposal(count=10).with_user(self.controller)
        for reason in (False, "   "):
            proposal.reason = reason
            with self.subTest(reason=reason), self._a_refused(MSG_REASON):
                proposal.action_cmc_reject()
        self.assertEqual(proposal.state, "proposed")
        proposal.reason = "A temporary helper"
        proposal.action_cmc_reject()
        self.assertEqual(proposal.state, "rejected")
        self.assertEqual(self.env[EQUATION].search_count([("activity_id", "=", self.register.id)]), 1)
        with self.assertRaises(UserError):
            proposal.action_cmc_approve()

    def test_approved_proposal_is_decided_once(self):
        # FS-0407 par. 5.3: an approved proposal cannot be approved or rejected again, nor its state typed
        proposal = self._proposal(count=10).with_user(self.controller)
        with self.assertRaises(UserError):
            proposal.state = "approved"
        proposal.action_cmc_approve()
        proposal.reason = "Changed my mind"
        for action in (proposal.action_cmc_approve, proposal.action_cmc_reject):
            with self.assertRaises(UserError):
                action()
        self.assertEqual(self.env[EQUATION].search_count([("activity_id", "=", self.register.id)]), 2)

    def test_role_only_the_controller_decides(self):
        # FS-0407 par. 3: the Analyst prepares, the Responsible comments, the Controller decides
        proposal = self._proposal(count=10)
        for user in (self.analyst, self.responsible, self.direction):
            for method in ("action_cmc_approve", "action_cmc_reject"):
                with self.subTest(user=user.login, method=method), self.assertRaises(AccessError):
                    getattr(proposal.with_user(user), method)()
        self.assertEqual(self.env(user=self.responsible)[PROPOSAL].search([("id", "=", proposal.id)]), proposal)
        message = proposal.with_user(self.responsible).message_post(body="The new scanner is here to stay")
        self.assertIn(message, proposal.message_ids)


@tagged("post_install", "-at_install")
class TestFs0407Process(Fs0407Case):
    # ---- US-06: lead times -------------------------------------------------------------------

    def _quotations(self, hours, calendar):
        """Orders sent on Monday 4 January at 8:00 and confirmed after ``hours`` of the calendar."""
        self._need("sale.order")
        self._t_warehouse()
        sent = datetime(2027, 1, 4, 8)
        with freeze_time(sent):
            orders = self.env["sale.order"].with_company(self.company_a).create([{
                "partner_id": self.customer_a.id, "company_id": self.company_a.id, "order_line": [Command.create({"product_id": self.p1.id})]} for _h in hours])
            self._t_flush()
            orders.action_quotation_sent()
            self._t_flush()
        for order, worked in zip(orders, hours):
            with freeze_time(calendar.plan_hours(worked, sent)):
                order.action_confirm()
                self._t_flush()
        return orders

    def _lead(self, calendar, **vals):
        return self._measure(**{
            "name": "Quotation sent -> confirmed", "source": "event_log", "result_type": "lead", "calendar_id": calendar.id, "process_id": self.process.id,
            "document_model": "sale.order", "document_domain": "[]", "date_field": "date_order", "start_event": "enter", "start_field": "state",
            "start_value": "sent", "end_event": "enter", "end_field": "state", "end_value": "sale", **vals})

    def _calendar(self):
        return self.env["resource.calendar"].create({"name": "Office 40 h", "company_id": self.company_a.id, "tz": "UTC"})

    def test_ac12_lead_time(self):
        # FS-0407 AC-12: 6, 30, 12, 50, 18 working hours: the Direction reads median 18 and average 23.2, and no amount anywhere on the screen
        calendar = self._calendar()
        self._quotations((6, 30, 12, 50, 18), calendar)
        self._detect(self._lead(calendar))
        action = self.env["ir.actions.act_window"].with_user(self.direction)._for_xml_id("cmc_tdabc.action_cmc_lead_time")
        self.assertEqual(action["res_model"], DETECTION)
        Detection = self.env(user=self.direction)[DETECTION]
        seen = Detection.search(safe_eval(action["domain"]) + [("company_id", "=", self.company_a.id)])
        self.assertRecordValues(seen, [{"result_type": "lead", "valid_count": 5, "outcome": False, "estimate": 0.0}])
        self.assertAlmostEqual(seen.median_hours, 18.0, places=1)
        self.assertAlmostEqual(seen.average_hours, 23.2, places=1)
        shown = Detection.get_views([view for view in action["views"] if view[1] != "search"])["models"][DETECTION]["fields"]
        self.assertFalse([name for name, field in shown.items() if field["type"] == "monetary"])

    def test_lead_time_beside_the_cost_of_its_process(self):
        # FS-0407 par. 7.3, FS-0410 AC-05: the run reads the median of its own period; of two measures the widest step
        calendar = self._calendar()
        self._quotations((6, 30, 12, 50, 18), calendar)
        run = self.env["cmc.abc.run"].create({
            "name": "January", "company_id": self.company_a.id, "model_id": self.model.id, "date_from": JAN_FROM, "date_to": JAN_TO})
        self.assertEqual(run._cmc_process_elapsed(), {})
        self._detect(self._lead(calendar))
        self._detect(self._lead(calendar, name="Draft", start_value="sale", end_value="sent"))
        elapsed = run.with_user(self.direction)._cmc_process_elapsed()
        self.assertEqual(list(elapsed), [self.process.id])
        self.assertAlmostEqual(elapsed[self.process.id], 18.0, places=1)
        later = run.copy({"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)})
        self.assertEqual(later._cmc_process_elapsed(), {})

    def test_ac12_only_the_lead_times(self):
        # FS-0407 AC-12: the working times are not on that screen
        self._detect(self._timed([40] * 5))
        action = self.env["ir.actions.act_window"]._for_xml_id("cmc_tdabc.action_cmc_lead_time")
        self.assertFalse(self.env[DETECTION].search(safe_eval(action["domain"]) + [("company_id", "=", self.company_a.id)]))

    def test_leaving_a_state(self):
        # FS-0407 par. 5.1: leaving "Quotation" is the moment of entering "Quotation Sent"
        calendar = self._calendar()
        self._quotations((6,), calendar)
        detection = self._detect(self._lead(calendar, start_event="leave", start_value="draft"))
        # one order: no average (DL-501), the observation says it
        self.assertAlmostEqual(self._minutes(detection)[0] / 60.0, 6.0, places=1)

    def test_document_without_the_start_step(self):
        # FS-0407 par. 5.2: an order confirmed without being sent has no lead time: counted among the excluded, never guessed
        calendar = self._calendar()
        self._quotations((6,), calendar)
        with freeze_time("2027-01-15 10:00:00"):
            order = self.env["sale.order"].with_company(self.company_a).create({
                "partner_id": self.customer_a.id, "company_id": self.company_a.id, "order_line": [Command.create({"product_id": self.p1.id})]})
            self._t_flush()
            order.action_confirm()
            self._t_flush()
        detection = self._detect(self._lead(calendar))
        self.assertRecordValues(detection, [{"event_count": 2, "valid_count": 1, "no_previous_count": 1}])

    def test_history_query_count(self):
        # access cost: the history is read for all the documents at once: 40 orders cost the queries of 4
        def cost(size, month):
            with freeze_time(datetime(2027, month, 4, 8)):
                orders = self.env["sale.order"].with_company(self.company_a).create([{
                    "partner_id": self.customer_a.id, "company_id": self.company_a.id,
                    "order_line": [Command.create({"product_id": self.p1.id})]} for _i in range(size)])
                self._t_flush()
                orders.action_quotation_sent()
                self._t_flush()
            with freeze_time(datetime(2027, month, 4, 14)):
                orders.action_confirm()
                self._t_flush()
            detection = self.env(user=self.analyst)[DETECTION].create({
                "measure_id": measure.id, "date_from": date(2027, month, 1), "date_to": date(2027, month, 28)})
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            detection.action_cmc_detect()
            self.env.flush_all()
            queries = self.cr.sql_log_count - start
            self.assertEqual(detection.valid_count, size)
            return queries

        self._need("sale.order")
        self._t_warehouse()
        measure = self._lead(self._calendar())
        cost(1, 5)
        small = cost(4, 6)
        self.assertLess(cost(40, 7) - small, 15)

    # ---- US-06: variants -------------------------------------------------------------------------

    def _paths(self, **vals):
        analysis = self.env(user=self.analyst)[PATH].create({
            "name": "Deliveries of January", "company_id": self.company_a.id, "document_model": "stock.picking",
            "document_domain": "[('state', '=', 'done'), ('picking_type_code', '=', 'outgoing')]", "date_field": "date_done", "tracked_field": "state",
            "date_from": JAN_FROM, "date_to": JAN_TO, **vals})
        analysis.action_cmc_compute()
        return analysis

    def test_ac14_variants_of_the_process(self):
        # FS-0407 AC-14: 90 deliveries ready -> done, 10 went back to waiting: two variants, 90 % and 10 %
        deliveries = self._t_deliveries(self.customer_a, [self.p1], count=60, done=False, flush=self._t_flush)
        # created and confirmed in one go, as a sales order does: the history begins at Ready
        deliveries |= self._t_deliveries(self.customer_a, [self.p1], count=40, done=False)
        self._t_flush()
        with freeze_time("2027-01-16 10:00:00"):
            deliveries[:10].do_unreserve()
            self._t_flush()
            self.assertEqual(set(deliveries[:10].mapped("state")), {"confirmed"})
            deliveries[:10].action_assign()
            self._t_flush()
        with freeze_time("2027-01-17 10:00:00"):
            self._t_validate(deliveries)
            self._t_flush()
        analysis = self._paths()
        action = self.env["ir.actions.act_window"].with_user(self.direction)._for_xml_id("cmc_tdabc.action_cmc_process_path")
        self.assertEqual(action["res_model"], PATH)
        seen = self.env(user=self.direction)[PATH].search([("id", "=", analysis.id)])
        self.assertEqual(seen.document_count, 100)
        state = dict(self.env["stock.picking"]._fields["state"]._description_selection(self.env))
        straight = " → ".join((state["assigned"], state["done"]))
        back = " → ".join((state["assigned"], state["confirmed"], state["assigned"], state["done"]))
        self.assertRecordValues(seen.line_ids.sorted("frequency", reverse=True), [
            {"path": straight, "frequency": 90, "share": 90.0}, {"path": back, "frequency": 10, "share": 10.0}])
        analysis.action_cmc_compute()
        self.assertEqual(len(analysis.line_ids), 2, "computed again, not doubled")

    def test_ac14_variants_need_a_tracked_field(self):
        # FS-0407 par. 6: without a history there is no path
        label = dict(self.env[MEASURE]._cmc_document_models())["stock.picking"]
        with self._a_refused(MSG_TRACKED % label):
            self._paths(tracked_field="move_type")

    def test_ac14_role_direction_reads(self):
        # FS-0407 par. 3: the Direction looks at the variants, it does not compute them
        analysis = self._paths()
        self.assertEqual(analysis.document_count, 0)
        with self.assertRaises(AccessError):
            analysis.with_user(self.direction).action_cmc_compute()
