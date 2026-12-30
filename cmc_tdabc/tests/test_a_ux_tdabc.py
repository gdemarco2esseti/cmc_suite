"""Defects of the user test on the Time-Driven ABC screens: lookups of a new record, prefill, rates per execution, approval, dashboard."""
from datetime import date
from itertools import product

from odoo import Command
from odoo.exceptions import UserError, ValidationError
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


    def test_new_measure_takes_the_documents_of_its_equation(self):
        self._timed()
        equation = self.env[EQUATION].search([("activity_id", "=", self.pick.id)])
        measure = self.env(user=self.controller)[MEASURE].new({"model_id": self.model.id, "equation_id": equation.id})
        measure._onchange_equation_id()
        self.assertEqual(
            (measure.document_model, measure.date_field, measure.activity_id.name), ("account.analytic.line", "date", "Pick"))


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


@tagged("post_install", "-at_install")
class TestUnitOfTheUsedQuantity(UxCase):
    """DL-535: who reads the used quantity of an activity knows its unit; one test per case of the table."""

    def _row(self, run, activity=None):
        return run.activity_cost_ids.filtered(lambda r: r.activity_id == (activity or self.pick))

    def _published(self, driver):
        return self.env["cmc.rate"].sudo().search([
            ("holder_model", "=", "cmc.abc.activity"), ("holder_id", "=", self.pick.id), ("driver_id", "=", driver.id), ("component", "=", "total")], limit=1)

    def _timed_run(self, mtype, uom=False):
        """2 documents of 3 minutes: 6 minutes."""
        driver = self._a_driver("Work", "UXWORK", mtype)
        driver.uom_id = uom
        self.pick.driver_id = driver
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        run = self._t_run()
        row = self._row(run)
        self.assertTrue(row.in_minutes)
        self.assertAlmostEqual(row.used_qty, 6.0)
        return run, row, driver

    def test_transaction_driver_counts_documents(self):
        run, row, driver = self._timed_run("transaction")
        self.assertAlmostEqual(row.driver_unit_qty, 2.0)
        self.assertAlmostEqual(self._published(driver).value, row.rate * 3.0, places=4)
        self.assertAlmostEqual(row._cmc_unit_cost(), row.rate * 3.0, places=4)
        edges, mute = run._cmc_consumption()
        self.assertEqual([(e["activity_id"], e["cost_object_id"], round(e["driver_qty"], 6)) for e in edges], [(self.pick.id, self.obj_a.id, 2.0)])
        self.assertFalse(mute)

    def test_reports_show_documents_and_their_executions(self):
        run, row, _driver = self._timed_run("transaction")
        self.assertEqual((row.shown_qty, row.shown_unit), (2.0, "documents"))
        self.assertAlmostEqual(row.shown_rate * row.shown_qty, row.used_qty * row.rate, places=4)
        self.assertEqual(run._cmc_object_executions(), {(self.pick.id, self.obj_a.id): 2})

    def test_driver_that_counts_lines_is_not_the_documents(self):
        # RN-183: 2 documents, 8 order lines: no rate per line, no comparison
        driver = self._a_driver("Lines", "UXLIN", "transaction")
        self.pick.driver_id = driver
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        self.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "cost_object_id": self.obj_a.id, "quantity": 8, "date": JAN_FROM, "company_id": self.company_a.id, "note": "UX"})
        run = self._t_run()
        row = self._row(run)
        self.assertEqual((row.driver_unit_qty, row.shown_qty, row.shown_unit), (0.0, 6.0, "min"))
        self.assertFalse(self._published(driver))
        self.assertIn("Pick", run.compute_warning)

    def test_driver_that_counts_some_of_the_documents(self):
        # RN-186: same model, not the same documents: neither a subset counted nor a subset timed is a unit of the driver
        def driver(code, domain):
            found = self._a_driver(code, code, "transaction")
            found.write({"source": "documents", "count_rule_ids": [Command.create({
                "document_model": "account.analytic.line", "document_domain": domain, "date_field": "date", "count_kind": "documents",
                "object_path": "partner_id"})]})
            return found
        everything, urgent = "[('name', 'like', 'UXJ')]", "[('name', '=', 'UXJ urgent')]"
        self._t_jobs("UXJ normal", count=8)
        self._t_jobs("UXJ urgent", count=2)
        cases = ((everything, everything, 10.0), (urgent, everything, 0.0), (everything, urgent, 0.0))
        for loaded, (counted, timed, expected) in product((True, False), cases):
            with self.subTest(loaded=loaded, counted=counted, timed=timed), self.cr.savepoint() as savepoint:
                self.pick.driver_id = driver("UXSUB", counted)
                self._timed(document_domain=timed)
                if loaded:
                    self.env["cmc.measure.quantity"]._cmc_refresh_feeders(JAN_FROM, JAN_FROM, company=self.company_a)
                run = self._t_run()
                row = self._row(run)
                self.assertEqual((row.driver_unit_qty, row.driver_unit_assumed), (expected, False))
                self.assertEqual(bool(self._published(self.pick.driver_id)), bool(expected))
                self.assertEqual("Pick (UXSUB" in (run.compute_warning or ""), not expected)
                savepoint.rollback()
                self.env.invalidate_all()

    def test_document_without_object_is_not_in_the_driver(self):
        driver = self.pick.driver_id = self._a_driver("Orders", "UXORD", "transaction")
        self._timed()
        self._t_jobs("Pick", count=2)
        self._t_jobs("Pick", partner=self.env["res.partner"])
        self.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "cost_object_id": self.obj_a.id, "quantity": 2, "date": JAN_FROM, "company_id": self.company_a.id, "note": "UX"})
        # RN-187: the cost is of the 3 documents, so is the rate; 3 is not a quantity of the driver, and is not compared
        run = self._t_run()
        row = self._row(run)
        self.assertEqual((row.driver_unit_qty, row.driver_unit_assumed, row.shown_unit), (3.0, True, "documents"))
        self.assertAlmostEqual(row.shown_rate, row.total_cost / 3, places=4)
        self.assertAlmostEqual(self._published(driver).value, row.shown_rate, places=4)

    def test_quantities_loaded_before_the_last_documents(self):
        # RN-188: the nightly load is older than Compute; an index of drivers without quantities is not a document either
        driver = self.pick.driver_id = self._a_driver("Counted", "UXCNT", "transaction")
        driver.write({"source": "documents", "count_rule_ids": [Command.create({
            "document_model": "account.analytic.line", "document_domain": "[('name', '=', 'Pick')]", "date_field": "date",
            "count_kind": "documents", "object_path": "partner_id"})]})
        self._timed()
        self._t_jobs("Pick", count=2)
        self.env["cmc.measure.quantity"]._cmc_refresh_feeders(JAN_FROM, JAN_FROM, company=self.company_a)
        self._t_jobs("Pick", count=3)
        row = self._row(self._t_run())
        self.assertEqual((row.driver_unit_qty, row.driver_unit_assumed), (5.0, False))
        index = self._a_driver("Index", "UXIDX", "transaction")
        index.cmc_component_ids = [Command.create({"component_driver_id": self._a_driver("Part", "UXPRT", "transaction").id, "weight": 2.0})]
        self.pick.driver_id = index
        self.assertFalse(self._row(self._t_run()).driver_unit_qty)

    def test_version_of_a_group_with_shares_or_archived_resources(self):
        other = self._a_model("Another version")
        self.people.active = False
        with self.assertRaisesRegex(ValidationError, "another model version"), self.cr.savepoint():
            self.group.model_id = other
        self.group.with_context(active_test=False).resource_ids.time_group_id = False
        self.env["cmc.abc.time.share"].create({"group_id": self.group.id, "activity_id": self.pick.id, "percent": 30})
        with self.assertRaisesRegex(ValidationError, "another model version"), self.cr.savepoint():
            self.group.model_id = other

    def test_version_of_a_group_with_resources(self):
        # RN-182: what the web client sends: the values of onchange, then web_save
        group = self.group.with_user(self.controller)
        other = self._a_model("Another version")
        answer = group.onchange({"model_id": other.id}, ["model_id"], {"model_id": {}, "resource_ids": {"fields": {}}})
        self.assertNotIn("resource_ids", answer["value"], "a line taken away by an onchange is deleted on save")
        with self.assertRaisesRegex(ValidationError, "another model version"):
            group.web_save({"model_id": other.id}, {"model_id": {}})
        self.assertTrue(self.people.exists())

    def test_reports_show_minutes_without_a_driver_unit(self):
        run, row, _driver = self._timed_run("duration")
        self.assertEqual((row.shown_qty, row.shown_unit), (6.0, "min"))
        self.assertEqual(run._cmc_object_executions(), {})

    def test_duration_driver_in_hours(self):
        _run, row, driver = self._timed_run("duration", self.env.ref("uom.product_uom_hour"))
        self.assertAlmostEqual(row.driver_unit_qty, 0.1)
        self.assertAlmostEqual(self._published(driver).value, row.rate * 60.0, places=4)

    def test_driver_without_a_unit_of_time_publishes_no_rate(self):
        run, row, driver = self._timed_run("duration", self.env.ref("uom.product_uom_kgm"))
        self.assertFalse(row.driver_unit_qty)
        self.assertFalse(self._published(driver))
        self.assertIn("no rate is published", run.compute_warning)
        self.assertEqual(run._cmc_consumption(), ([], self.pick))
        other = self.env["cmc.abc.activity.cost"].new({"activity_id": self.pick.id, "used_qty": 5.0})
        self.assertIsNone(row._cmc_comparable_qty(other), "not comparable, which is not a quantity of 0")
        self.assertEqual(row._cmc_comparable_qty(self.env["cmc.abc.activity.cost"]), (6.0, 0.0), "gone from the other run")

    def test_unknown_unit_gives_no_figure_not_a_zero(self):
        # RN-180: 1,000 units without times, then minutes that have no driver unit
        driver = self._a_driver("Work", "UXWORK", "duration")
        self.pick.driver_id = driver
        self.people.time_group_id = False
        before = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals(
            line_ids=[Command.create({"activity_id": self.pick.id, "cost_object_id": self.obj_a.id, "driver_qty": 1000})],
            resource_line_ids=[Command.create({"resource_id": self.people.id, "activity_id": self.pick.id, "percent": 100})]))
        before.action_compute()
        self.people.time_group_id = self.group
        self._timed()
        self._t_jobs("Pick", count=2, quantity=3)
        after = self._t_run()
        initiative = self.env["cmc.abm.initiative"].create({
            "name": "Faster picking", "company_id": self.company_a.id, "owner_id": self.controller.id,
            "activity_id": self.pick.id, "baseline_run_id": before.id, "review_run_id": after.id})
        self.assertTrue(initiative.freed_capacity_unknown)
        self.assertEqual((initiative.freed_capacity_qty, initiative.freed_capacity_cost), (0.0, 0.0))
        report = self.env["cmc.abm.variance"].create({
            "name": "Times", "company_id": self.company_a.id, "run_id": after.id, "reference_run_id": before.id})
        report.action_compute()
        self.assertIn("Pick", report.warning)
        self.assertAlmostEqual(sum(report.line_ids.mapped("abc_amount")), self._row(before).total_cost, places=2)

    def test_quantities_of_two_runs(self):
        run, row, _driver = self._timed_run("transaction")
        other = self.env["cmc.abc.activity.cost"].new({"activity_id": self.pick.id, "used_qty": 5.0})
        self.assertEqual(row._cmc_comparable_qty(row), (row.used_qty, row.used_qty), "both in minutes")
        self.assertTrue(row.driver_unit_assumed)
        self.assertIsNone(row._cmc_comparable_qty(other), "a document is only assumed to be a unit of the driver")
        self.env["cmc.measure.quantity"].create({
            "driver_id": row.driver_id.id, "cost_object_id": self.obj_a.id, "quantity": 2, "date": JAN_FROM, "company_id": self.company_a.id, "note": "UX"})
        row = self._row(self._t_run())
        self.assertFalse(row.driver_unit_assumed)
        self.assertEqual(row._cmc_comparable_qty(other), (2.0, 5.0), "one in minutes: units of the driver")

    def test_performance_reads_driver_units(self):
        errors = self._a_driver("Errors", "UXERR", "transaction")
        errors.measure_kind = "statistical"
        self.env["cmc.abc.activity.measure"].create({"activity_id": self.pick.id, "role": "quality", "measure_id": errors.id})
        run, _row, _driver = self._timed_run("transaction")
        performance = self.env["cmc.abc.activity.performance"].search([("run_id", "=", run.id), ("activity_id", "=", self.pick.id)])
        self.assertAlmostEqual(performance.output_qty, 2.0)

    def test_secondary_activity_stays_in_its_driver_units(self):
        support = self._a_driver("Support units", "UXSUP", "transaction")
        orders = self._a_driver("Orders", "UXORD", "transaction")
        order = self._t_activity("Order", "UX-ORD", center=self._a_center("Desk"), driver_id=orders.id)
        self.pick.write({"activity_type": "secondary", "reassign_driver_id": support.id, "driver_id": False})
        self._timed()
        self._t_jobs("Pick", count=9, quantity=3)
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._t_run_vals(line_ids=[
            Command.create({"activity_id": self.pick.id, "target_activity_id": order.id, "driver_qty": 5}),
            Command.create({"activity_id": order.id, "cost_object_id": self.obj_a.id, "driver_qty": 10}),
        ]))
        run.action_compute()
        row = self._row(run)
        self.assertFalse(row.in_minutes)
        self.assertEqual((row.used_qty, row._cmc_driver_qty(), run._cmc_executions_qty(row, 1)), (5.0, 5.0, 1), "5 support units, not 9 documents")
