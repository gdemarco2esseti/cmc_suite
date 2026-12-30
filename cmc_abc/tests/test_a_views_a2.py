"""Spec 04 lot A2, screens: resources, time surveys and bill of costs through forms, menus and buttons, each acting as its role; DL-436 rights."""

from datetime import date

from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests import Form
from odoo.tests.common import tagged

from .test_a_fs0402 import AbcResourceCase


class ViewsA2Case(AbcResourceCase):
    def _open(self, xmlid, user):
        """What the client does on a menu click: run the action, load its views, read the first page."""
        action = self.env.ref("cmc_abc.%s" % xmlid).sudo().action
        env = self.env(user=user)
        action = env["ir.actions.act_window"]._for_xml_id(action.get_external_id()[action.id])
        model = env[action["res_model"]]
        views = model.get_views(action["views"])["views"]
        model.search([], limit=1)
        return views

    def _arch(self, records, user, view_type="form"):
        return etree.fromstring(records.with_user(user).get_view(view_type=view_type)["arch"])

    def _buttons(self, records, user, view_type="form"):
        return set(self._arch(records, user, view_type).xpath("//button/@name"))


@tagged("post_install", "-at_install")
class TestA2Views(ViewsA2Case):
    def test_survey_menus_by_role(self):
        for role, names in {
            "controller": ("menu_cmc_abc_survey", "menu_cmc_abc_survey_responsibility"),
            "analyst": ("menu_cmc_abc_survey", "menu_cmc_abc_survey_responsibility"),
            "direction": ("menu_cmc_abc_survey", "menu_cmc_abc_survey_responsibility"),
            "responsible": ("menu_cmc_abc_survey_responsibility",),
        }.items():
            user = getattr(self, role)
            visible = self.env["ir.ui.menu"].with_user(user).load_menus(False)
            for name in names:
                with self.subTest(role=role, menu=name):
                    self.assertIn(self.env.ref("cmc_abc.%s" % name).id, visible)
                    self._open(name, user)
        hidden = self.env["ir.ui.menu"].with_user(self.responsible).load_menus(False)
        self.assertNotIn(self.env.ref("cmc_abc.menu_cmc_abc_survey").id, hidden)

    def test_survey_screens_show_no_amount(self):
        for user in (self.quality, self.analyst):
            for view_type in ("form", "list"):
                views = self.env["cmc.abc.survey"].with_user(user).get_view(view_type=view_type)
                for model, names in views["models"].items():
                    with self.subTest(user=user.login, view=view_type, model=model):
                        self.assertFalse([name for name in names if self.env[model]._fields[name].type == "monetary"])

    def test_responsible_fills_his_survey_on_the_form(self):
        survey = self._open_surveys().with_user(self.quality)
        with Form(survey) as form:
            for index, share in enumerate((10, 60, 30)):
                with form.line_ids.edit(index) as line:
                    line.percent = share
            self.assertEqual(form.total_percent, 100.0)
            with self.assertRaises(AssertionError):
                form.date_from = date(2027, 2, 1)
        survey.action_cmc_fill()
        self.assertEqual(survey.state, "filled")
        with Form(survey) as form:
            self.assertEqual(form.state, "filled")
        with self.assertRaises(AccessError):
            survey.user_id = self.responsible
        survey.action_cmc_reopen()
        self.assertEqual(survey.state, "to_fill")

    def test_survey_buttons_by_role(self):
        surveys = self.env["cmc.abc.survey"]
        self.assertNotIn("action_cmc_approve", self._buttons(surveys, self.analyst))
        self.assertIn("action_cmc_approve", self._buttons(surveys, self.controller))
        self.assertTrue({"action_cmc_fill", "action_cmc_reopen"} <= self._buttons(surveys, self.quality))
        # the compiler adds and removes no activity
        lines = self._arch(surveys, self.quality).xpath("//field[@name='line_ids']/list")[0]
        self.assertEqual((lines.get("create"), lines.get("delete")), ("False", "False"))

    def test_analyst_prepares_a_survey_on_the_form(self):
        with Form(self.env["cmc.abc.survey"].with_user(self.analyst).with_context(default_model_id=self.model.id)) as form:
            form.name = "Times 2027"
            form.resource_id = self.people
            form.user_id = self.quality
            form.date_from = date(2027, 1, 1)
            form.date_to = date(2027, 12, 31)
        self.assertEqual(len(form.record.line_ids), 3)

    def test_controller_sets_parameters_and_opens_surveys(self):
        with Form(self.model.with_user(self.controller)) as form:
            form.survey_step_pct = 10.0
            form.coverage_min_pct = 80.0
        self.assertEqual((self.model.survey_step_pct, self.model.coverage_min_pct), (10.0, 80.0))
        self.assertIn("action_cmc_open_surveys", self._buttons(self.model, self.controller))
        self.assertNotIn("action_cmc_open_surveys", self._buttons(self.model, self.analyst))
        action = self.model.with_user(self.controller).action_cmc_open_surveys()
        found = self.env[action["res_model"]].with_user(self.controller).search(action["domain"])
        self.assertEqual(found.resource_id, self.people)

    def test_resource_on_the_form(self):
        self._supplies()
        with Form(self.env["cmc.abc.resource"].with_user(self.controller).with_context(default_model_id=self.model.id)) as form:
            form.name = "Buying people"
            form.code = "F204BP"
            form.center_id = self._a_center("Buying")
            form.driver_basis = "timesheet"
            form.paid_hours_driver_id = self._a_driver("Paid hours", "F204PH", "duration")
            form.headcount = 3
        self.assertEqual(form.record.cost_type, "effort")
        with Form(self.people.with_user(self.controller)) as form:
            self.assertAlmostEqual(form.period_cost, 100000.0, places=2)
            self.assertFalse(form.resource_warning)
            form.cost_type = "non_effort"
        self.assertTrue(self.people.resource_warning)

    def test_activity_account_on_the_form(self):
        plan = self.env["account.analytic.plan"].create({"name": "F2-04 activities"})
        account = self.env["account.analytic.account"].create({"name": "Complaints", "plan_id": plan.id, "company_id": self.company_a.id})
        with Form(self.complaints.with_user(self.analyst)) as form:
            form.analytic_account_id = account
        self.assertEqual(self.complaints.analytic_account_id, account)

    def test_run_screens_from_pool_to_ledger_line(self):
        run = self._compute(self._lines(self.people, "percent", {self.first_lot: 60, self.sampling: 40}))
        with Form(run) as form:
            self.assertEqual(len(form.survey_ids), 0)
        self.assertIn("action_cmc_unclassified_hours", self._buttons(run, self.analyst))
        hours = run.action_cmc_unclassified_hours()
        arch = self.env[hours["res_model"]].with_user(self.analyst).get_view(hours["views"][0][0], "list")["arch"]
        self.assertIn('name="unit_amount"', arch)
        row = run.activity_cost_ids.filtered(lambda r: r.activity_id == self.first_lot)
        action = row.action_cmc_bill_of_costs()
        flows = self.env[action["res_model"]].with_user(self.analyst).search(action["domain"])
        view = flows.get_view(action["views"][0][0], "list")
        self.assertIn('name="bill_share"', view["arch"])
        self.assertAlmostEqual(sum(flows.mapped("bill_share")), 100.0, places=2)
        lines = flows[:1].action_cmc_open_lines()
        self.assertAlmostEqual(sum(self.env["account.analytic.line"].search(lines["domain"]).mapped("amount")), -100000.0, places=2)
        # the default list of the flows has no share: its rows belong to many activities
        self.assertNotIn("bill_share", flows.get_view(view_type="list")["arch"])
        # Direction reads the bill of costs, without the way into the ledger
        direction = self.env["cmc.abc.flow"].with_user(self.direction).get_view(action["views"][0][0], "list")["arch"]
        self.assertNotIn("action_cmc_open_lines", direction)

    def test_bill_shares_of_the_spec(self):
        # FS-0402 AC-14 figures on the screen: 10,000 and 5,000 are 66.67% and 33.33%
        supplies = self._supplies()
        run = self._compute(self._supplies_lines(supplies) + self._lines(self.people, "percent", {
            self.complaints: 10, self.first_lot: 60, self.sampling: 30}))
        action = run.activity_cost_ids.filtered(lambda r: r.activity_id == self.complaints).action_cmc_bill_of_costs()
        flows = self.env["cmc.abc.flow"].with_user(self.analyst).search(action["domain"], order="amount desc")
        self.assertEqual([round(share, 2) for share in flows.mapped("bill_share")], [66.67, 33.33])


@tagged("post_install", "-at_install")
class TestA2Rights(ViewsA2Case):
    """DL-436: the Analyst prepares draft versions and their resources; approved ones are the Controller's."""

    def test_analyst_creates_and_edits_a_draft_version(self):
        with Form(self.env["cmc.abc.model"].with_user(self.analyst)) as form:
            form.name = "Model 2"
            form.date_from = date(2028, 1, 1)
            form.date_to = date(2028, 12, 31)
        model = form.record
        with Form(model) as form:
            form.assumptions = "One average salary"
            form.materiality_pct = 4.0
            form.survey_max_pct = 75.0
        self.assertEqual((model.state, model.materiality_pct, model.survey_max_pct), ("draft", 4.0, 75.0))
        for button in ("action_cmc_approve", "action_cmc_new_version", "action_cmc_archive_version", "action_cmc_open_surveys"):
            self.assertNotIn(button, self._buttons(model, self.analyst))
        for label, call in (("approve", model.action_cmc_approve), ("copy", model.action_cmc_new_version),
                            ("archive", model.action_cmc_archive_version), ("duplicate", model.copy), ("delete", model.unlink)):
            with self.subTest(refused=label), self.assertRaises(AccessError):
                call()

    def test_analyst_creates_and_edits_resources_of_a_draft_version(self):
        with Form(self.env["cmc.abc.resource"].with_user(self.analyst).with_context(default_model_id=self.model.id)) as form:
            form.name = "Store people"
            form.code = "F204ST"
            form.center_id = self._a_center("Store")
        resource = form.record
        with Form(resource) as form:
            form.headcount = 4
            with form.origin_ids.new() as origin:
                origin.center_id = self._a_center("Store annex")
        self.assertEqual((resource.headcount, len(resource.origin_ids)), (4, 1))
        resource.origin_ids.unlink()
        with self.assertRaises(AccessError):
            resource.unlink()

    def test_analyst_never_touches_a_version_out_of_draft(self):
        model = self.approved_model.with_user(self.analyst)
        resource = self.content.res_press.with_user(self.analyst)
        controller_origin = self.env["cmc.abc.resource.origin"].with_user(self.controller).create(
            {"resource_id": resource.id, "center_id": self.inspection.id, "cost_element_ids": [(6, 0, self.consumables.ids)]})
        draft = self._resource("Draft people", "F204DP", self._a_center("Draft"), self.salaries)
        base = {"company_id": self.company_a.id, "center_id": self._a_center("Other").id}
        for label, call in (
            ("version", lambda: model.write({"assumptions": "Changed"})),
            ("resource", lambda: resource.write({"headcount": 9})),
            ("new resource", lambda: resource.create({**base, "name": "New", "code": "F204NW", "model_id": model.id})),
            ("moved into it", lambda: draft.with_user(self.analyst).write({"model_id": model.id})),
            ("moved out", lambda: resource.write({"model_id": self.model.id})),
            ("origin", lambda: controller_origin.with_user(self.analyst).write({"center_id": self.press.id})),
            ("new origin", lambda: resource.origin_ids.create({"resource_id": resource.id, "center_id": base["center_id"]})),
            ("no version", lambda: resource.create({**base, "name": "Free", "code": "F204FR"})),
        ):
            with self.subTest(refused=label), self.assertRaises(AccessError):
                call()
        # the Controller keeps an approved model no run has confirmed
        self.approved_model.with_user(self.controller).assumptions = "Still editable"
        with Form(resource) as form, self.assertRaises(AssertionError):
            form.headcount = 9
        with Form(model) as form, self.assertRaises(AssertionError):
            form.assumptions = "Changed"

    def test_analyst_moves_no_activity_into_an_approved_version(self):
        process = self._a_process(self.approved_model, "Moved", "F204MP")
        activity = self._a_activity(self.model, self.env["cmc.abc.activity"], "Drafted", "F204DR", driver=self.setup_hours).with_user(self.analyst)
        with self.assertRaises(AccessError):
            activity.write({"model_id": self.approved_model.id, "process_id": process.id})

    def test_the_others_still_read_only(self):
        for user in (self.responsible, self.direction):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self.model.with_user(user).assumptions = "Changed"
        with self.assertRaises(AccessError):
            self.people.with_user(self.direction).headcount = 3
