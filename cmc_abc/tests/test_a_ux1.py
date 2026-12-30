"""Defects found by the user test on the ABC screens."""
from datetime import date

from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from ..models.cmc_abc_extend import SAMPLE_RULES
from .a_abm_common import JAN, A8Case


@tagged("post_install", "-at_install")
class TestUx1Screens(A8Case):

    def _arch(self, model, user, view_type="form", xmlid=None):
        view_id = self.env.ref("cmc_abc.%s" % xmlid).id if xmlid else False
        return etree.fromstring(self.env(user=user)[model].get_view(view_id, view_type)["arch"])

    def _sustained_run(self):
        return self._a_run()

    def test_new_records_offer_the_records_of_the_active_companies(self):
        allowed = {"company_id": False, "allowed_company_ids": self.company_a.ids}
        resource = self.content.res_press
        for name in ("cmc.abc.capacity.sheet", "cmc.abc.refresh", "cmc.abc.campaign", "cmc.abc.macro", "cmc.abc.survey"):
            with self.subTest(model=name):
                domain = self.env(user=self.controller)[name].fields_get(["model_id"])["model_id"]["domain"]
                found = self.env(user=self.controller)["cmc.abc.model"].search(safe_eval(domain, allowed) if isinstance(domain, str) else domain)
                self.assertIn(self.approved_model, found)
        report = self.env(user=self.controller)["cmc.abc.cam.report"]
        domain = report.fields_get(["resource_id"])["resource_id"]["domain"]
        self.assertIn(resource, self.env(user=self.controller)["cmc.abc.resource"].search(safe_eval(domain, allowed)))
        self.assertEqual(report.new({}).display_name, "New")

    def test_rates_and_quantities_have_no_total(self):
        for model, names in (
            ("cmc.abc.activity.cost", ("rate", "used_qty", "cost_share", "center_share", "pareto_rank")),
            ("cmc.abc.flow", ("driver_qty", "rate")),
            ("cmc.abc.capacity.sheet", ("capacity_practical", "rate_practical")),
        ):
            described = self.env[model].fields_get(list(names), ["aggregator"])
            for name in names:
                with self.subTest(model=model, field=name):
                    self.assertFalse(described[name].get("aggregator"))

    def test_reports_open_on_one_run(self):
        work = self._work("Handle the order", [(self.press, 1000)])
        first = self._confirmed(self._run_vals([work]))
        second = self._e_compute(self._run_vals([work]))
        costs = self.env(user=self.analyst)["cmc.abc.activity.cost"]
        domain = [("run_id.cmc_is_reference", "=", True)]
        self.assertEqual(costs.search(domain).run_id, first, "the confirmed run wins over a newer computed one")
        first.with_user(self.controller).action_reset_to_draft()
        self.assertEqual(costs.search(domain).run_id, second, "none confirmed: the last computed one")
        no_period = self.env["cmc.abc.run"].create({"name": "No period", "company_id": self.company_a.id})
        self.env.cr.execute("UPDATE cmc_abc_run SET state = 'done' WHERE id = %s", [no_period.id])
        self.env.invalidate_all()
        self.assertEqual(costs.env["cmc.abc.run"]._cmc_reference_run(), second, "a run without a period is not the last one")
        self._e_compute(self._run_vals([], date_from=date(2030, 1, 1), date_to=date(2030, 1, 31)))
        self.assertEqual(costs.env["cmc.abc.run"]._cmc_reference_run(), second, "a run without costs would open the reports empty")
        action = self.env.ref("cmc_abc.action_cmc_abc_process_costs")
        self.assertIn("search_default_reference_run", action.context)

    def test_every_profile_opens_the_reports_on_the_same_run(self):
        # DL-538: the Responsible reads no cost of a run, yet the reports open for him too
        run = self._confirmed(self._run_vals([self._work("Handle the order", [(self.press, 1000)])]))
        actions = self.env["ir.actions.act_window"].search([
            ("context", "ilike", "search_default_reference_run"), ("res_model", "=like", "cmc.abc.%")])
        self.assertGreater(len(actions), 10)
        for user in (self.responsible, self.analyst, self.controller):
            for action in actions:
                model = self.env(user=user)[action.res_model]
                if not model.has_access("read"):
                    continue
                with self.subTest(user=user.login, action=action.name):
                    rows = model.search([("run_id.cmc_is_reference", "=", True)])
                    self.assertLessEqual(rows.sudo().run_id, run)

    def test_threshold_of_the_variance_is_not_negative(self):
        with self.assertRaisesRegex(ValidationError, "cannot be negative"):
            self.company_a.cmc_abm_variance_pct = -5

    def test_sensitivity_rows_add_up_to_the_totals(self):
        run = self._sustained_run()
        wizard = self.env(user=self.analyst)["cmc.abc.sensitivity"].create({
            "run_id": run.id, "line_ids": [(0, 0, {"activity_id": self.content.ledger.id, "change_percent": 10})]})
        wizard.action_compute()
        self._money(wizard, {
            "base_total": sum(wizard.result_ids.mapped("base_amount")), "new_total": sum(wizard.result_ids.mapped("new_amount"))})
        sustaining = wizard.result_ids.filtered(lambda r: r.label == "Business-sustaining activities")
        self.assertEqual(len(sustaining), 1)
        self.assertGreater(sustaining.difference, 0)

    def test_compute_fills_the_edges_from_the_quantities(self):
        work = self._work("Handle the order", [(self.press, 1000)])
        self._e_approve(self.model)
        vals = self._run_vals([work])
        del vals["line_ids"]
        run = self.env(user=self.analyst)["cmc.abc.run"].create(vals)
        with self._a_refused("No quantity in January 2028"):
            run.action_compute()
        self._e_fact(self.setups, 5, JAN[0], self.obj_p1)
        run.action_compute()
        self.assertEqual(run.line_ids.cost_object_id, self.obj_p1)
        self.assertEqual(run.state, "done")

    def test_responsible_gets_no_link_he_cannot_open(self):
        def options(user):
            arch = self._arch("cmc.abc.activity.cost", user, "list")
            return arch.find(".//field[@name='run_id']").get("options") or ""

        self.assertNotIn("no_open", options(self.controller))
        self.assertIn("no_open", options(self.responsible))

    def test_judgements_are_separate_fields(self):
        activity, _resources = self._work("Judged", [(self.press, 1)], ("COQ", "prevention"))
        judged = activity.with_user(self.controller)
        value = self._values(("VA_CLASS", "VA1"))
        judged.cmc_value_added_id = value
        self.assertEqual(judged.cmc_attribute_value_ids, value | self._values(("COQ", "prevention")))
        self.assertEqual(judged.cmc_coq_id, self._values(("COQ", "prevention")))
        described = judged.fields_get(["cmc_value_added_id"])["cmc_value_added_id"]["domain"]
        offered = self.env["cmc.attribute.value"].search(safe_eval(described, {"model_id": self.model.id, "company_id": self.company_a.id}))
        self.assertIn(value, offered)
        self.assertFalse({"VA", "BVA", "NVA"} & set(offered.mapped("code")))

    def test_two_judgements_in_one_save(self):
        value = {code: self.env["cmc.attribute.value"].search([("attribute_id.code", "=", code), ("company_id", "=", False)], limit=1)
                 for code in ("IMPORTANCE", "PERFORMANCE")}
        activity = self.env["cmc.abc.activity"].search([("model_id", "=", self.model.id), ("node_type", "=", "activity")], limit=1) \
            or self._work("Judge twice", [(self.press, 10)])[0]
        activity.write({"cmc_importance_id": value["IMPORTANCE"].id, "cmc_performance_id": value["PERFORMANCE"].id})
        self.env.invalidate_all()
        self.assertEqual((activity.cmc_importance_id, activity.cmc_performance_id), (value["IMPORTANCE"], value["PERFORMANCE"]))

    def test_new_activity_driver_stays_in_its_list(self):
        action = self.env.ref("cmc_abc.action_cmc_abc_driver")
        context = safe_eval(action.context)
        with Form(self.env(user=self.controller)["cmc.cost.driver"].with_context(context)) as form:
            form.name, form.code, form.measure_type = "Visits", "UX1VIS", "transaction"
        self.assertTrue(form.record.filtered_domain(safe_eval(action.domain or "[]")))
        self.assertTrue(form.record.use_activity_driver)

    def test_survey_compiler_without_manager(self):
        center = self._a_center("UX1 Warehouse")
        resource = self._e_resource("UX1 people", "UX1R", center, model=self.model)
        vals = {"name": "UX1", "model_id": self.model.id, "resource_id": resource.id, "company_id": self.company_a.id,
                "date_from": JAN[0], "date_to": JAN[1]}
        surveys = self.env(user=self.controller)["cmc.abc.survey"]
        self.assertEqual(surveys.create(vals).user_id, self.controller)
        self.env["cmc.responsibility.center"].create({
            "name": "UX1 logistics", "owner_id": self.responsible.id, "company_id": self.company_a.id, "center_ids": [(6, 0, center.ids)]})
        survey = surveys.create(vals)
        self.assertEqual(survey.user_id, self.responsible)
        survey.user_id = self.analyst
        self.assertEqual(survey.sudo().activity_ids.user_id, self.analyst)

    def test_confirmed_run_reset_is_for_the_controller(self):
        def visible(user, confirmed):
            arch = self._arch("cmc.abc.run", user)
            self.assertTrue(arch.findall(".//widget[@name='web_ribbon']"))
            values = {"state": "done", "cmc_confirmed": confirmed, "cmc_is_manager": user == self.controller}
            return [button.get("confirm") for button in arch.iterfind(".//button[@name='action_reset_to_draft']")
                    if not safe_eval(button.get("invisible") or "False", dict(values))]

        self.assertEqual(len(visible(self.analyst, False)), 1)
        self.assertFalse(visible(self.analyst, True))
        self.assertIn("deletes its confirmed results", visible(self.controller, True)[0])

    def test_outcome_messages(self):
        model = self._a_model("UX1 sample", year=2030)
        message = model.with_user(self.controller).action_cmc_load_sample()["params"]["message"]
        self.assertIn("Sample dictionary loaded", message)
        prototype = self.env(user=self.controller)["cmc.abc.prototype"].create(
            {"date_from": "2028-01-01", "date_to": "2028-12-31", "average_salary": 1, "company_id": self.company_a.id})
        with self._a_refused("has no activity"):
            prototype.action_compute()
        work = self._work("Idle month", [(self.press, 0)])
        run = self._e_compute(self._run_vals([work]))
        self.assertIn("No cost in the period", run.compute_warning)

    def test_closing_a_campaign_asks_first(self):
        activity, _resources = self._work("To judge", [(self.press, 1)])
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create(
            {"name": "UX1", "model_id": self.model.id, "company_id": self.company_a.id})
        campaign.action_cmc_open()
        dialog = campaign.action_cmc_ask_close()
        self.assertEqual((dialog["target"], dialog["res_id"], campaign.state), ("new", campaign.id, "open"))
        self.assertEqual(campaign.missing_judgement_count, 4 * len(campaign.line_ids))
        self.assertTrue(activity in campaign.line_ids.activity_id)

    def test_activating_a_driver_without_its_app_names_the_app(self):
        missing = [xmlid for xmlid, vals in SAMPLE_RULES.items() if vals["document_model"] not in self.env]
        if not missing:
            self.skipTest("every document app is installed")
        driver = self.env.ref("cmc_abc.%s" % missing[0]).with_user(self.controller)
        with self._a_refused("install the"):
            driver.active = True

    def test_activity_list_edits_in_block(self):
        arch = self._arch("cmc.abc.activity", self.controller, "list", "view_cmc_abc_activity_list")
        self.assertEqual(arch.get("multi_edit"), "1")
        editable = {field.get("name") for field in arch.iterfind("field") if field.get("readonly") not in ("1", "True")}
        self.assertEqual(editable, {"center_id", "process_id", "driver_id"} | ({"company_id"} & editable))
