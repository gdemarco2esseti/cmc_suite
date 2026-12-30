"""Security review of spec 04: what each role reads and writes through the ORM, as RPC would (DL-498, DL-499, DL-403)."""

from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .a_common import JAN_FROM, JAN_TO, AbcModelCase

DIRECTION = "cmc_base.group_cmc_direction"


def view_specification(node):
    """The ``web_read`` specification of an arch: every field, the columns of its sub-lists included."""
    spec = {}
    for child in node:
        if child.tag != "field":
            spec.update(view_specification(child))
            continue
        columns = view_specification(child)
        spec[child.get("name")] = {"fields": columns or {"display_name": {}}}
    return spec


@tagged("post_install", "-at_install")
class TestSecurityRuns(AbcModelCase):
    def test_analyst_cannot_create_a_confirmed_run(self):
        context = {
            "default_cmc_confirmed": True, "default_cmc_confirmed_by_id": self.controller.id,
            "default_cmc_confirmed_on": "2027-02-01 10:00:00",
        }
        for name, value in context.items():
            with self.subTest(default=name), self._a_refused("A run is confirmed with Confirm only."):
                self.env(user=self.analyst)["cmc.abc.run"].with_context(**{name: value}).create(self._a_run_vals(self.content))

    def test_every_amount_of_the_run_header_is_for_the_direction_and_above(self):
        # DL-499: a field added later is caught here too
        fields_ = self.env["cmc.abc.run"]._fields
        open_ = [
            name for name, field in fields_.items()
            # rate_note is a fixed sentence
            if field.type in ("monetary", "float", "json", "text", "char") and name not in ("name", "display_name", "rate_note") and field.groups != DIRECTION
        ]
        self.assertFalse(open_)

    def test_responsible_reads_no_company_total(self):
        run = self._a_run()
        names = [name for name, field in run._fields.items() if field.groups == DIRECTION]
        self.assertIn("total_resource_cost", names)
        for name in names:
            with self.subTest(field=name), self.assertRaises(AccessError):
                run.with_user(self.responsible).read([name])
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                self.assertAlmostEqual(run.with_user(user).read(names)[0]["total_resource_cost"], 70000.0, places=2)
        self.assertTrue(run.with_user(self.responsible).display_name)

    def test_responsible_dashboard_opens_without_the_run_figures(self):
        self._a_run()
        period = {"kind": "month", "ref": "2027-01-15"}
        for user, expected in ((self.responsible, False), (self.direction, True)):
            with self.subTest(user=user.login):
                data = self.env(user=user)["cmc.cockpit"].get_dashboard_data(period)
                self.assertEqual("abc.run" in [card["key"] for card in data["cards"]], expected)


@tagged("post_install", "-at_install")
class TestSecurityBlind(AbcModelCase):
    """DL-498: while any blind campaign is open in the company, the Responsible reads no ABC cost of it."""

    def _sources(self):
        run = self._a_run()
        controller = self.env(user=self.controller)
        controller["cmc.abc.capacity.sheet"].create({
            "model_id": self.content.model.id, "activity_id": self.content.chase.id, "practical_method": "manual", "manual_reason": "Two people",
            "capacity_practical": 100, "historical_cost": 7100, "historical_qty": 100, "budget_cost": 7000,
        })
        controller["cmc.abc.cam.report"].create({
            "resource_id": self.content.res_purchasing.id, "date_from": JAN_FROM, "date_to": JAN_TO, "capacity_theoretical": 100,
            "line_ids": [Command.create({"state": "productive", "hours": 50})],
        })
        return {
            "cmc.abc.activity.cost": [("run_id", "=", run.id)], "cmc.abc.flow": [("run_id", "=", run.id)],
            "cmc.abc.capacity.sheet": [], "cmc.abc.cam.report": [], "cmc.abc.cam.line": [],
        }

    def _campaign(self, model, blind=True):
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create({"name": "Judge", "model_id": model.id, "blind": blind})
        campaign.action_cmc_open()
        return campaign

    def _assert_read(self, sources, user, readable):
        self.env.flush_all()
        self.env.invalidate_all()
        for model, domain in sources.items():
            with self.subTest(user=user.login, model=model):
                self.assertEqual(bool(self.env(user=user)[model].search(domain)), readable)

    def test_owner_of_an_action_reads_no_cost_of_the_activity(self):
        # DL-498: baseline and savings follow from the cost of the activity
        costs = {"baseline_annual_cost", "expected_annual_saving", "realized_annual_saving", "freed_capacity_cost"}
        for user, seen in ((self.responsible, set()), (self.direction, costs)):
            with self.subTest(user=user.login):
                self.assertEqual(costs & self.env(user=user)["cmc.abm.initiative"].fields_get().keys(), seen)

    def test_figures_of_a_compute_are_not_planted_at_creation(self):
        runs = self.env(user=self.analyst)["cmc.abc.run"]
        vals = {"name": "Planted", "company_id": self.company_a.id, "date_from": JAN_FROM, "date_to": JAN_TO}
        planted = {"total_activity_cost": 5.0}
        for create in (lambda: runs.create({**vals, **planted}), lambda: runs.with_context(default_total_activity_cost=5.0).create(vals)):
            with self.assertRaisesRegex(UserError, "The results of a run are written by Compute only."):
                create()
        self.assertTrue(runs.create(vals))

    def test_his_menus_open_without_a_campaign(self):
        sources = self._sources()
        # the sheet of a resource of his centre is named by the resource, which he has no right to read
        self.env(user=self.controller)["cmc.abc.capacity.sheet"].create({
            "model_id": self.content.model.id, "resource_id": self.content.res_purchasing.id, "practical_method": "manual",
            "manual_reason": "Two people", "capacity_practical": 100,
        })
        for model, domain in sources.items():
            if model == "cmc.abc.cam.line":
                continue  # read inside its report
            with self.subTest(model=model):
                self._open(self.env(user=self.responsible)[model], domain)

    def _open(self, Model, domain):
        """What the web client reads for the list, then for each form; an RPC starts with an empty cache."""
        views = Model.get_views([(False, "list"), (False, "form")])["views"]
        list_spec, form_spec = (view_specification(etree.fromstring(views[kind]["arch"])) for kind in ("list", "form"))
        self.env.flush_all()
        self.env.invalidate_all()
        records = Model.search(domain)
        self.assertTrue(records)
        records.web_read(list_spec)
        self.env.invalidate_all()
        # the title of the form is the display name
        records.web_read({"display_name": {}, **form_spec})

    def test_blind_campaign_on_another_version_hides_the_costs(self):
        sources = self._sources()
        records = {model: self.env(user=self.responsible)[model].search(domain) for model, domain in sources.items()}
        campaign = self._campaign(self.draft_model)
        self._assert_read(sources, self.responsible, False)
        for model, found in records.items():
            with self.subTest(model=model), self.assertRaises(AccessError):
                found.read()
        for user in (self.direction, self.analyst, self.controller):
            self._assert_read(sources, user, True)
        campaign.action_cmc_close()
        self._assert_read(sources, self.responsible, True)

    def test_open_campaign_that_is_not_blind_hides_nothing(self):
        sources = self._sources()
        self._campaign(self.draft_model, blind=False)
        self._assert_read(sources, self.responsible, True)

    def test_blind_campaign_hides_the_last_cost_of_every_campaign(self):
        work = self._a_content(self.draft_model)
        self._a_run(work)
        line = self._campaign(work.model, blind=False).line_ids.filtered(lambda ln: ln.activity_id == work.chase)
        self.assertAlmostEqual(line.with_user(self.responsible).last_cost, 7100.0, places=2)
        self._campaign(self._a_model("Model 2", year=2028))
        self.env.invalidate_all()
        self.assertEqual(line.with_user(self.responsible).last_cost, 0.0)
        self.assertAlmostEqual(line.with_user(self.controller).last_cost, 7100.0, places=2)


@tagged("post_install", "-at_install")
class TestSecurityVersionContent(AbcModelCase):
    def test_analyst_cannot_move_a_capacity_sheet_into_an_approved_version(self):
        work = self._a_content(self.draft_model)
        sheet = self.env(user=self.analyst)["cmc.abc.capacity.sheet"].create({"model_id": work.model.id, "activity_id": work.receive.id})
        with self.assertRaises(AccessError):
            sheet.write({"model_id": self.content.model.id, "activity_id": self.content.setup.id})
        self.assertEqual(sheet.model_id, work.model)

    def test_measure_cannot_move_into_a_version_read_by_confirmed_runs(self):
        work = self._a_content(self.draft_model)
        driver = self.env["cmc.cost.driver"].create({
            "name": "Defects", "code": "F204DEF", "measure_kind": "statistical", "measure_type": "transaction", "company_id": self.company_a.id,
        })
        measure = self.env(user=self.controller)["cmc.abc.activity.measure"].create(
            {"activity_id": work.chase.id, "measure_id": driver.id, "role": "output"})
        self._a_run(confirm=True)
        with self._a_refused("Model used by confirmed runs"):
            measure.write({"activity_id": self.content.chase.id})

    def test_judgements_of_a_campaign_are_written_directly_by_the_controller_only(self):
        # DL-403
        work = self._a_content(self.draft_model)
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create({"name": "Judge", "model_id": work.model.id})
        campaign.action_cmc_open()
        chase = work.chase.with_user(self.analyst)
        values = [self._a_value(*pair) for pair in (("VA_CLASS", "VA4"), ("IMPORTANCE", "critical"), ("PERFORMANCE", "below"), ("IMPROVEMENT", "I5"))]
        for value in values:
            with self.subTest(value=value.code), self.assertRaises(AccessError):
                chase.cmc_attribute_value_ids = [Command.link(value.id)]
        self.assertFalse(work.chase.cmc_attribute_value_ids)
        # the other attributes stay his
        coq = self._a_value("COQ", "prevention")
        chase.cmc_attribute_value_ids = [Command.link(coq.id)]
        work.chase.with_user(self.controller).cmc_attribute_value_ids = [Command.link(values[0].id)]
        chase.write({"name": "Chase late suppliers", "cmc_attribute_value_ids": [Command.set((coq | values[0]).ids)]})
        with self.assertRaises(AccessError):
            chase.cmc_attribute_value_ids = [Command.set(coq.ids)]
        campaign.action_cmc_close()
        chase.cmc_attribute_value_ids = [Command.set(coq.ids)]
        self.assertEqual(work.chase.cmc_attribute_value_ids, coq)
