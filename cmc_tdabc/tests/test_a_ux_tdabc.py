"""Defects of the user test on the Time-Driven ABC screens: lookups of a new record, prefill, rates per execution, approval, dashboard."""
from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .a_common import EQUATION, GROUP, JAN_DAY, JAN_FROM, JAN_TO, TimeCase
from . import test_a_fs0407 as fs0407

MEASURE, DETECTION = "cmc.abc.time.measure", "cmc.abc.time.detection"


class UxCase(TimeCase):
    @classmethod
    def _t_build(cls):
        cls.pick = cls._t_activity("Pick", "UX-PICK", center=cls._a_center("UX warehouse", manager=cls.responsible))

    def _timed(self, **vals):
        self._t_equation(self.pick, terms=[self._t_quantity(1.0)], **vals)


@tagged("post_install", "-at_install")
class TestUxNewRecord(UxCase):
    def _lookup(self, user, model, fname, **values):
        """What the list of a many2one of a new record offers: the domain the client receives, evaluated on the new record."""
        env = self.env(user=user)
        form = env[model].new(env[model].default_get(list(env[model]._fields)) | values)
        domain = env[model].fields_get([fname])[fname]["domain"]
        context = {"company_id": form.company_id.id, "allowed_company_ids": env.companies.ids}
        return env[env[model]._fields[fname].comodel_name].search(safe_eval(domain, context) if isinstance(domain, str) else domain)

    def test_lookups_of_a_new_record_answer(self):
        self._timed()
        measure = self.env[MEASURE].create({"name": "Time of a pick", "model_id": self.model.id, "source": "estimate", "activity_id": self.pick.id})
        for user, model, fname, expected in (
            (self.controller, GROUP, "model_id", self.model),
            (self.controller, MEASURE, "model_id", self.model),
            (self.controller, DETECTION, "measure_id", measure),
            (self.analyst, DETECTION, "measure_id", measure),
        ):
            with self.subTest(user=user.login, model=model):
                self.assertIn(expected, self._lookup(user, model, fname))

    def test_company_of_a_new_record(self):
        for model in (GROUP, MEASURE, DETECTION, EQUATION):
            with self.subTest(model=model):
                self.assertEqual(Form(self.env(user=self.controller)[model].browse())._values["company_id"], self.company_a.id)

    def test_title_of_a_new_detection(self):
        self.assertEqual(self.env(user=self.analyst)[DETECTION].new({}).display_name, "New")


@tagged("post_install", "-at_install")
class TestUxNames(UxCase):
    def test_version_of_the_equation_and_of_the_activity(self):
        self._timed()
        equation = self.env[EQUATION].search([("activity_id", "=", self.pick.id)])
        equation = equation.with_user(self.controller)
        self.assertEqual(equation.display_name, "Pick")
        new = equation.browse(equation.action_cmc_new_version(date(2028, 1, 1))["res_id"])
        self.assertEqual(new.display_name, "Pick v2")
        name = self.pick.with_context(cmc_show_version=True).display_name
        self.assertIn("[%s]" % self.model.name, name)
        self.assertNotIn(self.model.name, self.pick.display_name)

    def test_readable_fields_for_the_responsible(self):
        self._timed(document_domain="[('partner_id', '!=', False), ('name', 'in', ['Pick', 'Pack'])]")
        responsible = self.responsible
        equation = self.env(user=responsible)[EQUATION].search([("activity_id", "=", self.pick.id)])
        self.assertEqual(equation.object_path_label, "Partner")
        self.assertEqual(equation.date_field_label, "Date")
        self.assertEqual(equation.term_ids.quantity_label, "Quantity")
        label = equation._cmc_condition_label("account.analytic.line", equation.document_domain)
        self.assertEqual(label, "Partner is set and Description is one of Pick, Pack")
        arch = self.env(user=responsible)[EQUATION].get_view(view_type="form")["arch"]
        self.assertIn('name="object_path_label"', arch)
        self.assertNotIn('name="object_path"', arch)


@tagged("post_install", "-at_install")
class TestUxPrefill(UxCase):
    def test_prefill_leaves_the_timed_activities_out(self):
        driver = self._a_driver("Picks", "UXPICK", "transaction")
        other = self._t_activity("Count", "UX-COUNT", driver_id=driver.id)
        self.pick.driver_id = driver
        self._timed()
        self.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "date": JAN_DAY, "company_id": self.company_a.id, "cost_object_id": self.obj_a.id, "quantity": 4, "note": "UX"})
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals())
        run.action_cmc_prefill_lines()
        self.assertEqual(run.line_ids.activity_id, other)

    def test_prefill_with_timed_activities_only(self):
        self.pick.driver_id = self._a_driver("Picks", "UXPICK", "transaction")
        self._timed()
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals())
        run.action_cmc_prefill_lines()
        self.assertFalse(run.line_ids)


@tagged("post_install", "-at_install")
class TestUxRatePerExecution(UxCase):
    def test_published_rate_is_that_of_an_execution(self):
        # 2 documents of 3 pieces at 1 minute: 3 minutes each; a transaction driver is worth one document, not one minute
        driver = self._a_driver("Picks", "UXPICK", "transaction")
        self.pick.driver_id = driver
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        run = self._t_run()
        row = run.activity_cost_ids.filtered(lambda r: r.activity_id == self.pick)
        self.assertAlmostEqual(row.used_qty, 6.0)
        rate = self.env["cmc.rate"].sudo().search([
            ("holder_model", "=", "cmc.abc.activity"), ("holder_id", "=", self.pick.id), ("driver_id", "=", driver.id), ("component", "=", "total")], limit=1)
        self.assertAlmostEqual(rate.value, row.rate * 3.0, places=4)

    def test_executions_of_a_timed_activity(self):
        # 2 documents of 3 minutes: performance and comparisons between runs read 2 executions, not 6
        self.pick.driver_id = self._a_driver("Picks", "UXPICK", "transaction")
        errors = self._a_driver("Errors", "UXERR", "transaction")
        errors.measure_kind = "statistical"
        self.env["cmc.abc.activity.measure"].create({"activity_id": self.pick.id, "role": "quality", "measure_id": errors.id})
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        run = self._t_run()
        row = run.activity_cost_ids.filtered(lambda r: r.activity_id == self.pick)
        self.assertAlmostEqual(row.used_qty, 6.0)
        self.assertAlmostEqual(row._cmc_executions(), 2.0)
        performance = self.env["cmc.abc.activity.performance"].search([("run_id", "=", run.id), ("activity_id", "=", self.pick.id)])
        self.assertAlmostEqual(performance.output_qty, 2.0)
        untimed = self.env["cmc.abc.activity.cost"].new({"run_id": self.env["cmc.abc.run"].new({}), "activity_id": self.pick.id, "used_qty": 5.0})
        self.assertEqual(row._cmc_comparable_qty(row), (row.used_qty, row.used_qty))
        self.assertEqual(row._cmc_comparable_qty(untimed), (2.0, 5.0))

    def test_dashboard_shows_the_unused_capacity_of_the_hybrid_model(self):
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        run = self._t_run()
        resource = self.env["cmc.tdabc.resource"].create({
            "name": "Desk", "cost": 1000.0, "theoretical_time": 1000.0, "util_factor": 100.0, "company_id": self.company_a.id})
        activity = self.env["cmc.tdabc.activity"].create({
            "name": "Old", "code": "UX-OLD", "resource_id": resource.id, "base_time": 1.0, "company_id": self.company_a.id})
        self.env["cmc.tdabc.run"].create({
            "name": "Stand-alone", "company_id": self.company_a.id, "date_from": JAN_FROM, "date_to": JAN_TO, "line_ids": [Command.create({
                "activity_id": activity.id, "cost_object_type": "customer", "partner_id": self.customer_a.id, "volume": 10})],
        }).action_compute()
        cockpit = self.env(user=self.direction)["cmc.cockpit"].with_context(allowed_company_ids=self.company_a.ids)
        data = cockpit.get_dashboard_data({"kind": "month", "ref": JAN_FROM.isoformat()})
        tile = next(kpi for kpi in data["kpis"] if kpi["slot"] == "capacity")
        self.assertEqual(tile["key"], "abc.capacity")
        self.assertAlmostEqual(tile["raw"], run.unused_capacity_cost, places=2)


@tagged("post_install", "-at_install")
class TestUxProposalAfterTheVersion(fs0407.Fs0407Case):
    # why by attribute: the fixture of the proposals, without running their tests again
    _t_build = classmethod(fs0407.TestFs0407Proposals.__dict__["_t_build"].__func__)
    _month = fs0407.TestFs0407Proposals._month
    _proposal = fs0407.TestFs0407Proposals._proposal

    def test_message_says_what_to_do(self):
        self.model.date_to = date(2027, 12, 31)
        proposal = self._proposal()
        message = (
            "The change starts on 01/01/2028, after the end of the version %s: open the new version and type the time there." % self.model.name)
        with self.assertRaises(UserError) as caught:
            proposal.with_user(self.controller).action_cmc_approve()
        self.assertEqual(str(caught.exception), message)
        self.assertEqual(proposal.state, "proposed")
        self._t_approve()
        new = self.model.browse(self.model.with_user(self.controller).action_cmc_new_version()["res_id"])
        with self.assertRaises(UserError) as caught:
            proposal.with_user(self.controller).action_cmc_approve()
        self.assertEqual(str(caught.exception), "%s The version %s already holds this equation: type the time there." % (message, new.name))
