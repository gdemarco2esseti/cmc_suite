"""Screens of lot A7 (FS-0406, FS-0407): forms and actions as the roles use them."""
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .a_common import EQUATION, GROUP, TERM
from .test_a_fs0407 import MEASURE, PATH, PROPOSAL, BillCase

WIZARD = "cmc.abc.time.version.wizard"


@tagged("post_install", "-at_install")
class TestViewsA7(BillCase):
    def _as(self, record, user):
        return record.with_user(user)

    def test_group_form_of_the_controller(self):
        resource = self._t_resource("Office people", "F204OF", self.purchasing, headcount=3)
        with Form(self.env(user=self.controller)[GROUP]) as form:
            form.name = "Office"
            form.model_id = self.model
            form.resource_ids.add(resource)
            form.theoretical_minutes = 10000
            form.responsibility_id = self.logistics
        group = form.record
        self.assertEqual(resource.time_group_id, group)
        self.assertAlmostEqual(group.practical_minutes, 3 * 10000 * 0.8, places=2)

    def test_version_form_shows_the_groups(self):
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                form = Form(self._as(self.model, user))
                self.assertEqual(len(form.time_group_ids), 1)

    def test_equation_form_and_try_box(self):
        activity = self._t_activity("Pack", "T-PACK")
        job = self._t_jobs("Pack", quantity=4)
        with Form(self.env(user=self.controller)[EQUATION]) as form:
            form.name = "Pack"
            form.activity_id = activity
            form.group_id = self.group
            form.document_model = "account.analytic.line"
            form.date_field = "date"
            form.object_path = "partner_id"
            form.base_minutes = 5
            with form.term_ids.new() as term:
                term.name = "per piece"
                term.kind = "quantity"
                term.minutes = 1.5
                term.quantity_path = "unit_amount"
            form.try_document = "account.analytic.line,%s" % job.id
            self.assertIn("11 min", form.try_result)
        equation = form.record
        self.assertEqual(equation.term_ids.document_model, "account.analytic.line")
        # saving the form with only the try box changed writes nothing, even on a locked equation
        self._t_approve()
        self._t_run().with_user(self.controller).action_cmc_confirm()
        with self.assertRaises(UserError):
            equation.with_user(self.controller).base_minutes = 6
        with Form(equation.with_user(self.controller)) as locked:
            locked.try_document = "account.analytic.line,%s" % job.id
            self.assertIn("11 min", locked.try_result)

    def test_new_version_with_the_date_of_the_user(self):
        equation = self.bill_equation
        with Form(self.env(user=self.controller)[WIZARD].with_context(default_equation_id=equation.id)) as form:
            form.date_from = date(2027, 3, 1)
        action = form.record.action_cmc_create_version()
        new = self.env[EQUATION].browse(action["res_id"])
        self.assertEqual((new.date_from, new.version), (date(2027, 3, 1), 2))
        self.assertEqual(equation.date_to, date(2027, 2, 28))
        with self.assertRaises(AccessError):
            self.env(user=self.analyst)[WIZARD].create({"equation_id": new.id, "date_from": date(2027, 4, 1)})

    def test_responsible_validates_from_the_form(self):
        equation = self.bill_equation
        form = Form(equation.with_user(self.responsible))
        self.assertEqual(form.base_minutes, 8)
        action = self.env.ref("cmc_tdabc.action_cmc_abc_time_equation_validate")
        self.assertIn("search_default_to_validate", action.context)
        equation.with_user(self.responsible).action_cmc_validate()
        self.assertEqual(equation.validated_by_id, self.responsible)

    def test_detection_and_proposal_forms_by_role(self):
        self._post(self.BILLS)
        measure = self._bill_measure(permanent_periods=1)
        with Form(self.env(user=self.analyst)["cmc.abc.time.detection"]) as form:
            form.measure_id = measure
            form.date_from = date(2027, 1, 1)
            form.date_to = date(2027, 1, 31)
        detection = form.record
        detection.action_cmc_detect()
        self.assertEqual(len(Form(detection).observation_ids), 7)
        proposal = detection.proposal_id
        self.assertTrue(proposal)
        # the Responsible and Direction read the figures: the form holds no observation for them
        for user in (self.responsible, self.direction):
            with self.subTest(user=user.login):
                seen = Form(detection.with_user(user))
                self.assertEqual((seen.valid_count, seen.average), (5, 6.8))
                self.assertNotIn("observation_ids", seen._view["fields"])
                Form(proposal.with_user(user))
        proposal.with_user(self.responsible).message_post(body="The pause is too short", message_type="comment")
        with self.assertRaises(UserError):
            proposal.with_user(self.controller).action_cmc_reject()
        with Form(proposal.with_user(self.controller)) as form:
            form.reason = "Holiday month"
        proposal.with_user(self.controller).action_cmc_reject()
        self.assertEqual(proposal.state, "rejected")
        self.assertEqual(self.env[PROPOSAL].browse(proposal.id).reason, "Holiday month")
        self.assertTrue(self.env[MEASURE].browse(measure.id).active)

    def test_run_form_and_reports(self):
        self._post(self.BILLS)
        run = self._t_run()
        form = Form(run)
        self.assertEqual(len(form.time_capacity_ids), 1)
        for user in (self.direction, self.analyst):
            with self.subTest(user=user.login):
                for xmlid in ("action_cmc_time_cost", "action_cmc_time_capacity", "action_cmc_lead_time", "action_cmc_process_path"):
                    model = self.env.ref("cmc_tdabc.%s" % xmlid).res_model
                    self.env(user=user)[model].get_views([(False, "list"), (False, "search")])
                    self.assertTrue(self.env(user=user)[model].has_access("read"))

    def test_process_path_form(self):
        self._post(self.BILLS[:2])
        with Form(self.env(user=self.analyst)[PATH]) as form:
            form.name = "Bills"
            form.document_model = "account.move"
            form.date_field = "invoice_date"
            form.date_from = date(2027, 1, 1)
            form.date_to = date(2027, 1, 31)
        form.record.action_cmc_compute()
        self.assertEqual(Form(form.record.with_user(self.direction)).document_count, 2)

    def test_carry_wizard_form(self):
        with Form(self.env(user=self.controller)["cmc.tdabc.carry"]) as form:
            form.model_id = self.model
            form.responsibility_id = self.logistics
            form.document_model = "account.analytic.line"
            form.date_field = "date"
        form.record.action_cmc_carry()
        self.assertTrue(self.env[TERM].fields_get(["document_model"]))
