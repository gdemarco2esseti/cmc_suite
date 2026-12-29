"""Security of the time equations and measures (spec 04): nothing per person (DL-500), no average of less than three (DL-501), the rights of the
Responsible (DL-498) and the figures only the system writes."""

from datetime import date
from pathlib import Path

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, tagged

from .a_common import CAPACITY, COST, GROUP, JAN_DAY, JAN_FROM, JAN_TO, SHARE, TimeCase
from .test_a_fs0407 import DETECTION, OBSERVATION, PATH, PATH_LINE, PROPOSAL, BillCase, Fs0407Case

MSG_PERSON = "A time is never tied to a person"
MSG_FEW = "Fewer than 3 valid observations: no average, median or deviation is computed."
SOURCES = (
    "A time is never tied to a person: users, employees and who created or changed a record cannot be used (%s).",
    MSG_FEW,
    "A time is validated with Validate only.",
    "The figures of a detection are written by Detect only.",
    "A detection that holds figures keeps its measure and its period: create a new one.",
    "The figures of a proposal are written by the detection only.",
    "The variants are written by Compute only.",
)


@tagged("post_install", "-at_install")
class TestSecurityPeople(BillCase):
    def test_dl500_equation_never_goes_through_a_person(self):
        clerk = self.clerk.id
        cases = [
            {"document_domain": "[('create_uid', '=', %d)]" % clerk},
            {"document_domain": "[('invoice_user_id', '=', %d)]" % clerk},
            {"document_domain": "[('invoice_user_id.name', 'ilike', 'Adele')]"},
            {"document_domain": "[('partner_id', 'any', [('user_ids', '!=', False)])]"},
            {"document_domain": "[('line_ids', 'not any', (('write_uid', '=', %d),))]" % clerk},
            {"document_domain": "[('message_ids.author_id', '=', %d)]" % self.clerk.partner_id.id},
            {"document_domain": "[('message_partner_ids', 'in', [%d])]" % self.clerk.partner_id.id},
            {"date_field": "create_uid.create_date"},
            {"object_path": "create_uid.partner_id"},
            {"object_path": "invoice_user_id.partner_id"},
            {"term_ids": [Command.create({"name": "who", "kind": "quantity", "minutes": 1, "quantity_path": "create_uid.id"})]},
            {"term_ids": [Command.create({"name": "who", "kind": "condition", "minutes": 1, "condition_domain": "[('write_uid', '!=', False)]"})]},
        ]
        for vals in cases:
            with self.subTest(vals=vals), self._a_refused(MSG_PERSON):
                self.bill_equation.with_user(self.controller).write(vals)

    def test_dl500_employee_of_a_timesheet_line(self):
        if "employee_id" not in self.env["account.analytic.line"]._fields:
            self.skipTest("hr_timesheet is not installed")
        activity = self._t_activity("By employee", "T-EMP")
        for domain in ("[('employee_id', '!=', False)]", "[('employee_id', 'any', [('id', '=', 1)])]"):
            with self.subTest(domain=domain), self._a_refused(MSG_PERSON):
                self._t_equation(activity, 5, document_domain=domain)

    def test_dl500_measure_never_goes_through_a_person(self):
        person = str(self.clerk.id)
        step = {"start_event": "enter", "start_field": "invoice_user_id", "start_value": person,
                "end_event": "leave", "end_field": "invoice_user_id", "end_value": person}
        for vals in (step, {"document_domain": "[('create_uid', '=', %s)]" % person}, {**step, "active": False}):
            with self.subTest(vals=vals), self._a_refused(MSG_PERSON):
                self._bill_measure(**vals)

    def test_dl500_variants_never_go_through_a_person(self):
        base = {"name": "Path", "document_model": "account.move", "date_field": "invoice_date", "date_from": JAN_FROM, "date_to": JAN_TO}
        for vals in ({"tracked_field": "invoice_user_id"}, {"document_domain": "[('create_uid', 'any', (('id', '=', %d),))]" % self.clerk.id}):
            with self.subTest(vals=vals), self._a_refused(MSG_PERSON):
                self.env(user=self.analyst)[PATH].create({**base, **vals})

    def test_dl500_counts_keep_their_filters(self):
        # quantity counts are not times
        model = self.env["account.move"].with_user(self.controller)
        self.assertTrue(self.env["cmc.abc.count.rule"]._cmc_domain_allowed(model, [("create_uid", "=", self.clerk.id)]))


@tagged("post_install", "-at_install")
class TestSecurityFigures(Fs0407Case):
    def test_responsible_comments_a_proposal_without_its_amounts(self):
        # DL-498: a cost read there would leak during a blind campaign
        amounts = {"used_cost_effect", "unused_cost_effect"}
        for user, seen in ((self.responsible, set()), (self.direction, amounts)):
            with self.subTest(user=user.login):
                self.assertEqual(amounts & self.env(user=user)[PROPOSAL].fields_get().keys(), seen)

    def test_dl501_no_average_under_three_observations(self):
        measure = self._timed([80], min_sample=1, permanent_periods=1)
        empty = {"average": 0.0, "median": 0.0, "average_hours": 0.0, "median_hours": 0.0, "deviation": 0.0, "outcome": "insufficient", "message": MSG_FEW}
        detection = self._detect(measure)
        for count in (1, 2):
            with self.subTest(count=count):
                detection.action_cmc_detect()
                self.assertRecordValues(detection.with_user(self.direction), [{"valid_count": count, **empty}])
                self.assertEqual(self._minutes(detection), [80.0] * count)
                self.assertFalse(self._proposals(measure))
            self._t_jobs("Set up by hand", quantity=80)
        detection.action_cmc_detect()
        self.assertRecordValues(detection, [{"valid_count": 3, "average": 80.0, "median": 80.0, "deviation": 100.0, "message": False}])

    def test_dl501_lead_time_and_median_beside_the_process(self):
        calendar = self.env["resource.calendar"].create({"name": "Office 40 h", "company_id": self.company_a.id, "tz": "UTC"})
        measure = self._measure(
            result_type="lead", calendar_id=calendar.id, process_id=self.process.id, document_model="account.analytic.line",
            document_domain="[('name', '=', 'Lead')]", date_field="date", minutes_field="unit_amount")
        run = self.env["cmc.abc.run"].create({
            "name": "January", "company_id": self.company_a.id, "model_id": self.model.id, "date_from": JAN_FROM, "date_to": JAN_TO})
        self._t_jobs("Lead", count=2, quantity=60)
        detection = self._detect(measure)
        self.assertRecordValues(detection, [{"valid_count": 2, "average_hours": 0.0, "median_hours": 0.0, "outcome": "insufficient", "message": MSG_FEW}])
        self.assertEqual(run.with_user(self.direction)._cmc_process_elapsed(), {})
        self._t_jobs("Lead", quantity=60)
        detection.action_cmc_detect()
        self.assertEqual(detection.median_hours, 1.0)
        self.assertEqual(run.with_user(self.direction)._cmc_process_elapsed(), {self.process.id: 1.0})

    def test_figures_of_a_detection_are_not_given_by_the_client(self):
        measure = self._timed([40] * 5)
        vals = {"measure_id": measure.id, "date_from": JAN_FROM, "date_to": JAN_TO}
        for context in ({"default_average": 99.0}, {"default_outcome": "first_out"}, {"default_valid_count": 500}, {"default_message": "Fine"}):
            with self.subTest(context=context), self.assertRaises(UserError):
                self.env(user=self.analyst, context=dict(self.env.context, **context))[DETECTION].create(vals)
        # the type of result stays that of the measure: the median beside a process reads it
        detection = self.env(user=self.analyst, context=dict(self.env.context, default_result_type="lead"))[DETECTION].create(vals)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(detection.result_type, "work")

    def test_a_detected_period_does_not_move(self):
        measure = self._timed([40] * 5)
        other = self._measure(measure.equation_id, name="Another")
        detection = self.env(user=self.analyst)[DETECTION].create({"measure_id": measure.id, "date_from": JAN_FROM, "date_to": JAN_DAY})
        detection.date_to = JAN_TO
        detection.action_cmc_detect()
        for vals in ({"date_from": date(2026, 12, 1)}, {"date_to": date(2027, 3, 31)}, {"measure_id": other.id}, {"result_type": "lead"}):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                detection.write(vals)
        detection.write({"date_from": JAN_FROM, "measure_id": measure.id})

    def test_a_time_is_not_validated_at_creation(self):
        activity = self._t_activity("Forged", "T-FORG")
        forged = {"validated_on": JAN_FROM, "validated_by_id": self.responsible.id}
        for fname, value in forged.items():
            with self.subTest(vals=fname), self.assertRaises(UserError):
                self._t_equation(activity, 5, **{fname: value})
            context = dict(self.env.context, **{"default_%s" % fname: value})
            with self.subTest(default=fname), self.assertRaises(UserError):
                self._t_equation(activity, 5, env=self.env(user=self.controller, context=context))

    def test_figures_of_a_proposal_are_written_by_the_detection(self):
        measure = self._timed([80] * 5, permanent_periods=1)
        self._detect(measure)
        proposal = self._proposals(measure).with_user(self.controller)
        self.assertEqual(proposal.proposed_minutes, 80.0)
        for vals in ({"proposed_minutes": 1.0}, {"current_minutes": 1.0}, {"used_cost_effect": 1.0}, {"detection_ids": [Command.clear()]}):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                proposal.write(vals)
        proposal.reason = "A new jig"

    def test_figures_of_the_variants_are_written_by_compute(self):
        vals = {"name": "Path", "document_model": "account.move", "date_field": "invoice_date", "date_from": JAN_FROM, "date_to": JAN_TO}
        with self.assertRaises(UserError):
            self.env(user=self.analyst, context=dict(self.env.context, default_document_count=500))[PATH].create(vals)
        path = self.env(user=self.analyst)[PATH].create(vals)
        with self.assertRaises(UserError):
            path.document_count = 500
        path.action_cmc_compute()
        self.assertEqual(path.document_count, 0)


@tagged("post_install", "-at_install")
class TestSecurityRights(TimeCase):
    """Mario answers for Purchasing; the group Warehouse people has its resources in the Warehouse."""

    @classmethod
    def _t_build(cls):
        cls.buyers = cls._t_group(
            "Buyers", cls._t_resource("Buyers", "F204BUY", cls.purchasing, headcount=1), unit_count=1, theoretical_minutes=10000, practical_percent=100,
            standard_cost=3000)
        cls.chase = cls._t_activity("Chase", "T-CHA", center=cls.purchasing)
        cls.chase_equation = cls._t_equation(cls.chase, 5, group_id=cls.buyers.id)
        # an activity of Mario whose time comes from the people of another centre
        cls.borrowed = cls._t_equation(cls._t_activity("Borrowed", "T-BOR", center=cls.purchasing), 5)

    def test_responsible_reads_the_groups_of_his_centres_without_their_cost(self):
        seen = self.env(user=self.responsible)[GROUP].search([("model_id", "=", self.model.id)])
        self.assertEqual(seen.ids, self.buyers.ids)
        with self.assertRaises(AccessError):
            self.group.with_user(self.responsible).read(["name"])
        for fname in ("standard_cost", "rate", "hourly_rate"):
            with self.subTest(fname=fname), self.assertRaises(AccessError):
                seen.read([fname])
        with self.assertRaises(AccessError):
            self.chase_equation.with_user(self.responsible).read(["group_rate"])
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                self.assertEqual(self.group.with_user(user).standard_cost, 80000.0)
                self.assertAlmostEqual(self.chase_equation.with_user(user).group_rate, 0.3, places=6)

    def test_responsible_opens_and_validates_an_equation_on_a_group_of_another_centre(self):
        equation = self.borrowed.with_user(self.responsible)
        self.assertEqual(Form(equation).group_id, self.group)
        row = equation.web_read({"name": {}, "group_id": {"fields": {"display_name": {}}}})[0]
        self.assertEqual(row["group_id"]["display_name"], "Warehouse people")
        equation.action_cmc_validate()
        self.assertEqual(self.borrowed.validated_by_id, self.responsible)

    def test_responsible_reads_the_shares_of_his_activities_and_no_variants(self):
        share_of = {}
        for activity, group in ((self._t_activity("Plan", "T-PLA", center=self.purchasing), self.buyers),
                                (self._t_activity("Tidy", "T-TID"), self.group)):
            share_of[group] = self.env(user=self.controller)[SHARE].create({"group_id": group.id, "activity_id": activity.id, "percent": 10})
        self.assertEqual(self.env(user=self.responsible)[SHARE].search([]).ids, share_of[self.buyers].ids)
        self.assertEqual(len(self.env(user=self.direction)[SHARE].search([("group_id.model_id", "=", self.model.id)])), 2)
        for model in (PATH, PATH_LINE):
            with self.subTest(model=model):
                self.assertFalse(self.env(user=self.responsible)[model].has_access("read"))
                self.assertTrue(self.env(user=self.direction)[model].has_access("read"))
        self.assertFalse(self.env(user=self.responsible)[OBSERVATION].has_access("read"))

    def test_dl498_blind_campaign_closes_the_time_costs(self):
        self._t_jobs("Chase", count=2)
        run = self._t_run()

        def seen(user):
            env = self.env(user=user)
            return env[COST].search_count([("run_id", "=", run.id)]), env[CAPACITY].search_count([("run_id", "=", run.id)])

        self.assertEqual(seen(self.responsible), (2, 1))
        campaigns = self.env(user=self.controller)["cmc.abc.campaign"]
        # another version than the one of the run: the costs of two versions are nearly the same
        opened = campaigns.create({"name": "Open", "model_id": self.draft_model.id, "blind": False})
        opened.action_cmc_open()
        self.assertEqual(seen(self.responsible), (2, 1))
        opened.action_cmc_close()
        blind = campaigns.create({"name": "Blind", "model_id": self.draft_model.id})
        blind.action_cmc_open()
        self.assertEqual(seen(self.responsible), (0, 0))
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                self.assertEqual(seen(user), (2, 2))
        blind.action_cmc_close()
        self.assertEqual(seen(self.responsible), (2, 1))


@tagged("post_install", "-at_install")
class TestSecurityMessages(TransactionCase):
    def test_new_messages_have_their_italian(self):
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source in SOURCES:
            with self.subTest(source=source):
                self.assertTrue(catalogue.get(source))
