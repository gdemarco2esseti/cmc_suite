"""Screens of FS-0410 (ABM) and FS-0412 (prototype, sensitivity, branches, refresh, aging): forms and actions per role."""
from lxml import etree

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import Form, tagged

from .a_abm_common import FEB, JAN, A8Case

REPORTS = ("action_cmc_abm_importance", "action_cmc_abm_improvement", "action_cmc_abm_process_cost", "action_cmc_abm_simulation",
           "action_cmc_abm_variance", "action_cmc_abm_plan_summary", "action_cmc_abm_initiative", "action_cmc_abc_branch")
TOOLS = ("action_cmc_abc_prototype", "action_cmc_abc_refresh", "action_cmc_abc_aging", "action_cmc_abc_sensitivity")
MENUS = (
    "menu_cmc_abm_importance", "menu_cmc_abm_improvement", "menu_cmc_abm_process_cost", "menu_cmc_abm_simulation", "menu_cmc_abm_variance",
    "menu_cmc_abm_plan_summary", "menu_cmc_abc_prototype", "menu_cmc_abc_branch", "menu_cmc_abc_refresh", "menu_cmc_abc_aging",
    "menu_cmc_abc_sensitivity")
TOOL_MENUS = ("menu_cmc_abc_prototype", "menu_cmc_abc_refresh", "menu_cmc_abc_aging", "menu_cmc_abc_sensitivity")


@tagged("post_install", "-at_install")
class TestA8Views(A8Case):
    @classmethod
    def _e_build(cls):
        super()._e_build()
        cls.visits = cls._e_driver("V8VIS", "customer", name="Visits")
        cls.owner_center = cls._a_center("V8 Sales", manager=cls.responsible)

    def _arch(self, model, user, view_type="form", xmlid=None):
        view_id = self.env.ref("cmc_abc.%s" % xmlid).id if xmlid else False
        return etree.fromstring(self.env(user=user)[model].get_view(view_id, view_type)["arch"])

    def _buttons(self, arch):
        return {button.get("name") for button in arch.iter("button")}

    def _prototype(self, user):
        """The Controller opens it (FS-0412 par. 7.1), ``user`` fills it in."""
        record = self.env(user=self.controller)["cmc.abc.prototype"].create(
            {"date_from": "2026-01-01", "date_to": "2026-12-31", "average_salary": 1, "company_id": self.company_a.id})
        with Form(record.with_user(user)) as form:
            form.date_from, form.date_to, form.average_salary = "2026-01-01", "2026-12-31", 48000
            with form.group_ids.new() as group:
                group.name, group.headcount, group.center_id = "Salesmen", 45, self.owner_center
                for name, share, code, qty in (("Make visits", 80 - 5, "C", 5400), ("Define strategies", 25, "D", 0)):
                    with group.line_ids.new() as line:
                        line.name, line.percent, line.ideal_object_code = name, share, code
                        if qty:
                            line.driver_id, line.driver_qty = self.visits, qty
        return form.record

    def _simulation(self):
        work = self._work("Handle the order", [(self.press, 1000)])
        run = self._confirmed(self._run_vals([work]))
        with Form(self.env(user=self.analyst)["cmc.abm.simulation"]) as form:
            form.name, form.run_id = "Fewer orders", run
            with form.line_ids.new() as line:
                line.activity_id, line.intervention, line.value = work[0], "executions", 0.5
        return form.record, work, run

    def _action_vals(self, run, activity, **vals):
        return {"name": "Reengineering", "company_id": self.company_a.id, "activity_id": activity.id, "baseline_run_id": run.id,
                "owner_id": self.responsible.id, **vals}

    # ---- actions and menus ------------------------------------------------

    def test_reports_open_for_the_roles(self):
        for user in (self.controller, self.analyst, self.direction):
            self._assert_screens(user, *REPORTS)
        for user in (self.controller, self.analyst):
            self._assert_screens(user, *TOOLS)
        self._assert_screens(self.responsible, "action_cmc_abm_my_initiative")

    def test_menus_per_role(self):
        for user, hidden in ((self.controller, ()), (self.analyst, ()), (self.direction, TOOL_MENUS), (self.responsible, MENUS)):
            visible = self.env["ir.ui.menu"].with_user(user).load_menus(False)
            for name in MENUS:
                with self.subTest(user=user.login, menu=name):
                    self.assertEqual(self.env.ref("cmc_abc.%s" % name).id in visible, name not in hidden)
            self.assertIn(self.env.ref("cmc_abc.menu_cmc_abm_my_initiative").id, visible)

    def test_sibling_sequences_are_unique(self):
        for name in MENUS + ("menu_cmc_abm_my_initiative",):
            menu = self.env.ref("cmc_abc.%s" % name)
            siblings = menu.parent_id.child_id.filtered(lambda m, menu=menu: m.sequence == menu.sequence)
            self.assertEqual(siblings, menu, name)

    # ---- prototype --------------------------------------------------------

    def test_analyst_types_the_prototype_and_computes(self):
        prototype = self._prototype(self.analyst)
        prototype.action_compute()
        form = Form(prototype)
        self.assertEqual(form.total_cost, 2160000.0)
        with form.group_ids.edit(0) as group, group.line_ids.edit(0) as line:
            self.assertEqual(line.pool_amount, 1620000.0)
        self.assertNotIn("action_cmc_build_model", self._buttons(self._arch("cmc.abc.prototype", self.analyst)))
        self.assertIn("action_cmc_build_model", self._buttons(self._arch("cmc.abc.prototype", self.controller)))

    def test_analyst_cannot_write_the_results_of_a_prototype(self):
        prototype = self._prototype(self.analyst)
        prototype.action_compute()
        group = prototype.group_ids
        line = group.line_ids[0]
        for record, vals in (
            (prototype, {"total_spending": 1}), (prototype, {"warning": "none"}), (prototype, {"total_cost": 1}),
            (prototype, {"model_id": False}), (group, {"cost": 1}), (group, {"resource_id": False}), (line, {"pool_amount": 1}),
            (line, {"rate": 1}), (line, {"activity_id": False}),
            (prototype, {"group_ids": [Command.update(group.id, {"cost": 1})]}),
        ):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                record.write(vals)
        with self.assertRaises(UserError):
            self.env(user=self.analyst)["cmc.abc.prototype.line"].create(
                {"group_id": group.id, "name": "X", "ideal_object_code": "D", "pool_amount": 1})
        self.assertEqual(line.pool_amount, 1620000.0)

    def test_the_controller_still_builds_the_model(self):
        prototype = self._prototype(self.controller)
        prototype.action_compute()
        prototype.action_cmc_build_model()
        self.assertTrue(prototype.group_ids.resource_id)
        self.assertEqual(len(prototype.group_ids.line_ids.activity_id), 2)

    # ---- simulation, action plan -----------------------------------------

    def test_analyst_simulates_and_creates_the_action(self):
        simulation, work, run = self._simulation()
        simulation.action_compute()
        self.assertEqual(Form(simulation).spending_before, 1000.0)
        self.assertEqual(len(Form(simulation.with_user(self.direction)).result_ids), 1)
        action = simulation.action_cmc_create_action()
        with Form(self.env(user=self.analyst)["cmc.abm.initiative"].with_context(**action["context"])) as form:
            form.name, form.owner_id, form.scope, form.strategic_lever = "Cut the work", self.responsible, "strategic", "elimination"
            self.assertTrue(form.elimination_warning)
            form.elimination_confirmed = True
        self.assertRecordValues(form.record, [{"state": "proposed", "baseline_run_id": run.id, "activity_id": work[0].id}])

    def test_buttons_of_the_action_per_role(self):
        work = self._work("Inspect", [(self.press, 1000)])
        run = self._confirmed(self._run_vals([work]))
        action = self.env(user=self.analyst)["cmc.abm.initiative"].create(self._action_vals(run, work[0], scope="strategic"))
        buttons = self._arch("cmc.abm.initiative", self.direction).findall(".//header/button[@name='action_cmc_approve']")
        self.assertEqual(len(buttons), 1)
        self.assertIn("strategic", buttons[0].get("invisible"))
        self.assertNotIn("action_cmc_approve", self._buttons(self._arch("cmc.abm.initiative", self.analyst)))
        self.assertFalse(Form(action).cmc_moves)
        self.assertTrue(Form(action.with_user(self.controller)).cmc_moves)
        action.with_user(self.direction).action_cmc_approve()
        mine = action.with_user(self.responsible)
        own = "view_cmc_abm_initiative_form_own"
        with Form(mine, view="cmc_abc.%s" % own) as form:
            self.assertTrue(form.cmc_moves)
            self.assertEqual(form.state, "approved")
        self.assertEqual(self._buttons(self._arch("cmc.abm.initiative", self.responsible, xmlid=own)),
                         {"action_cmc_start", "action_cmc_abandon"})
        mine.action_cmc_start()
        with Form(action.with_user(self.controller)) as form:
            form.realized_benefit, form.realized_evidence = 500, "Ledger"
        self.assertEqual(action.state, "realized")
        summary = Form(self.env(user=self.direction)["cmc.abm.plan.summary"])
        self.assertEqual(self.env["cmc.abm.plan.summary"].create({}).display_name, "Action Plan Summary")
        self.assertEqual((summary.realized_benefit, summary.action_count), (500.0, 1))

    # ---- variance, reports ------------------------------------------------

    def test_analyst_computes_the_variance_and_direction_reads_it(self):
        work = self._work("Pack", [(self.press, 1000)])
        run = self._e_compute(self._run_vals([work]))
        with Form(self.env(user=self.analyst)["cmc.abm.variance"]) as form:
            form.name, form.run_id = "January", run
        self.assertEqual(form.threshold_pct, 15.0)
        form.record.action_compute()
        seen = Form(form.record.with_user(self.direction))
        self.assertEqual((len(seen.line_ids), len(seen.center_line_ids)), (1, 1))

    def test_run_shows_processes_and_branches(self):
        work = self._work("Ship", [(self.press, 1000)])
        with Form(self.env(user=self.controller)["cmc.abc.branch.type"]) as form:
            form.name = "Small shop"
            with form.branch_ids.new() as branch:
                branch.name = "Lugano"
        branch_type = form.record
        run = self._confirmed(self._run_vals([work], quantities={work[0]: [(branch_type.cost_object_id, 1)]}))
        seen = Form(run.with_user(self.direction))
        self.assertEqual(len(seen.process_cost_ids), 1)
        self.assertEqual((seen.branch_count, seen.branch_total_cost), (1, 1000.0))
        arch = self._arch("cmc.abc.run", self.responsible)
        self.assertFalse(arch.xpath("//page[@name='processes'] | //page[@name='branches']"))
        cost_list = self._arch("cmc.abc.process.cost", self.direction, "list")
        self.assertEqual(cost_list.find("field[@name='elapsed_median']").get("invisible"), "not has_elapsed")

    # ---- refresh, aging, sensitivity, parameters --------------------------

    def test_analyst_tests_a_refresh_and_reads_the_aging(self):
        self._work("Sell", [(self.press, 1000)])
        with Form(self.env(user=self.analyst)["cmc.abc.refresh"]) as form:
            form.name, form.model_id, form.date_from, form.date_to = "February", self.model, FEB[0], FEB[1]
        refresh = form.record
        with Form(refresh) as form, form.group_ids.edit(0) as group:
            group.headcount = 3
        refresh.action_cmc_run_tests()
        self.assertTrue(Form(refresh.with_user(self.direction)).test_headcount)
        self.assertNotIn("action_cmc_launch", self._buttons(self._arch("cmc.abc.refresh", self.analyst)))
        aging = Form(self.env(user=self.analyst)["cmc.abc.aging"])
        aging.model_id = self.model
        wizard = aging.save()
        wizard.action_compute()
        self.assertEqual(len(wizard.line_ids), 1)

    def test_analyst_runs_the_sensitivity_from_the_run(self):
        work = self._work("Do", [(self.press, 100)])
        run = self._e_compute(self._run_vals([work], span=JAN))
        form = Form(self.env(user=self.analyst)["cmc.abc.sensitivity"].with_context(default_run_id=run.id))
        wizard = form.save()
        wizard.action_compute()
        self.assertEqual(len(wizard.result_ids), 1)

    def test_parameters_and_last_study(self):
        with Form(self.model.with_user(self.controller)) as form:
            form.headcount_change_pct, form.study_max_months, form.sensitivity_pct = 12, 18, 5
        work = self._work("Study", [(self.press, 100)])
        with Form(work[0].with_user(self.analyst)) as form:
            form.last_study_date = "2028-01-15"
        with Form(work[1].with_user(self.analyst)) as form:
            form.last_study_date = "2028-01-15"
        self.controller.group_ids += self.env.ref("base.group_system")
        with Form(self.env(user=self.controller)["res.config.settings"]) as form:
            form.cmc_abm_variance_pct = 20


@tagged("post_install", "-at_install")
class TestA8SystemFields(A8Case):
    """Security review: what the system writes cannot be planted by the Analyst, by values or by ``default_*`` in the context."""

    @classmethod
    def _e_build(cls):
        super()._e_build()
        cls.visits = cls._e_driver("S8VIS", "customer", name="Visits")
        cls.center = cls._a_center("S8 Sales")

    def _analyst(self, model, **context):
        return self.env(user=self.analyst)[model].with_context(**context)

    def _prototype(self, **vals):
        return self.env(user=self.controller)["cmc.abc.prototype"].create({
            "company_id": self.company_a.id, "date_from": JAN[0], "date_to": JAN[1], "average_salary": 1, "volume_driver_id": self.visits.id,
            "basis_ids": [Command.create({"name": name, "first_label": "a", "second_label": "b"}) for name in "123"], **vals})

    def _approved_content(self):
        work = self._work("Approved work", [(self.press, 100)])
        self._e_approve(self.model)
        return work

    def _refused(self, func):
        with self.assertRaises(UserError), self.env.cr.savepoint():
            func()
            self.env.flush_all()

    def test_the_intermediate_of_a_profile_is_written_by_the_system(self):
        prototype = self._prototype()
        foreign = self.env(user=self.controller)["cmc.abc.intermediate"].create({
            "name": "Controller object", "company_id": self.company_a.id, "cost_object_driver_id": self.setups.id,
            "member_ids": [Command.set(self.obj_p1.ids)]})
        vals = {"prototype_id": prototype.id, "name": "x", "intermediate_id": foreign.id}
        self._refused(lambda: self._analyst("cmc.abc.prototype.profile").create(vals))
        self._refused(lambda: self._analyst("cmc.abc.prototype.profile", default_intermediate_id=foreign.id).create(
            {"prototype_id": prototype.id, "name": "x"}))
        self._refused(lambda: prototype.with_user(self.analyst).write({"profile_ids": [Command.create({"name": "x", "intermediate_id": foreign.id})]}))
        prototype.with_user(self.analyst).action_cmc_generate_groups()
        profile = prototype.with_user(self.analyst).profile_ids[0]
        self._refused(lambda: profile.write({"intermediate_id": foreign.id}))
        self._refused(profile.unlink)
        self.assertEqual((foreign.cost_object_driver_id, foreign.member_ids), (self.setups, self.obj_p1))
        other = self.env["res.company"].create({"name": "S8 other"})
        away = self.env["cmc.abc.intermediate"].create({"name": "Away", "company_id": other.id, "cost_object_driver_id": self.visits.id})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            profile.sudo().intermediate_id = away

    def test_system_fields_of_the_prototype_are_not_planted(self):
        work = self._approved_content()
        prototype = self._prototype()
        for fname, value, model, vals in (
            ("model_id", self.model.id, "cmc.abc.prototype",
             {"company_id": self.company_a.id, "date_from": JAN[0], "date_to": JAN[1], "average_salary": 1}),
            ("total_spending", 5.0, "cmc.abc.prototype",
             {"company_id": self.company_a.id, "date_from": JAN[0], "date_to": JAN[1], "average_salary": 1}),
            ("warning", "none", "cmc.abc.prototype",
             {"company_id": self.company_a.id, "date_from": JAN[0], "date_to": JAN[1], "average_salary": 1}),
            ("process_id", self.process.id, "cmc.abc.prototype.group", {"prototype_id": prototype.id, "name": "HACK"}),
            ("resource_id", work[1].id, "cmc.abc.prototype.group", {"prototype_id": prototype.id, "name": "HACK"}),
        ):
            with self.subTest(fname=fname):
                # the Analyst cannot open a prototype: its defaults are checked with the Controller's right and no system bypass
                user = self.controller if model == "cmc.abc.prototype" else self.analyst
                self._refused(lambda: self.env(user=user)[model].with_context(**{"default_%s" % fname: value}).create(vals))
                self._refused(lambda: self.env(user=user)[model].create({**vals, fname: value}))
        # a computed field planted by default is computed again
        other = self.env["res.company"].create({"name": "S8 other"})
        group = self._analyst("cmc.abc.prototype.group", default_cost=999, default_company_id=other.id).create(
            {"prototype_id": prototype.id, "name": "Real", "headcount": 0})
        self.env.flush_all()
        self.assertEqual((group.cost, group.company_id), (0.0, self.company_a))

    def test_build_stays_inside_the_model_of_the_prototype(self):
        work = self._approved_content()
        prototype = self._prototype()
        prototype.group_ids = [Command.create({"name": "HACK", "headcount": 1, "center_id": self.center.id, "line_ids": [
            Command.create({"name": "Hacked work", "percent": 50, "ideal_object_code": "A", "driver_id": self.visits.id})]})]
        group = prototype.group_ids
        name, resource_name = self.process.name, work[1].name
        for record, vals in ((group, {"process_id": self.process.id}), (group, {"resource_id": work[1].id}),
                             (group.line_ids, {"activity_id": work[0].id})):
            with self.subTest(vals=vals):
                # planted before the fix, or by another door
                with self.env.cr.savepoint() as savepoint:
                    record.sudo().write(vals)
                    with self.assertRaises(UserError):
                        prototype.action_cmc_build_model()
                    savepoint.close(rollback=True)
        self.assertEqual((self.process.name, work[1].name), (name, resource_name))

    def test_a_refresh_is_not_born_launched(self):
        vals = {"name": "R", "model_id": self.model.id, "date_from": FEB[0], "date_to": FEB[1]}
        for fname, value in (("state", "launched"), ("deadline", "2028-03-01"), ("test_headcount", True), ("object_share_percent", 9)):
            with self.subTest(fname=fname):
                self._refused(lambda: self._analyst("cmc.abc.refresh", **{"default_%s" % fname: value}).create(vals))
                self._refused(lambda: self._analyst("cmc.abc.refresh").create({**vals, fname: value}))
        self.assertEqual(self._analyst("cmc.abc.refresh", default_state="draft").create(vals).state, "draft")

    def test_a_simulation_is_not_born_computed(self):
        work = self._work("Do", [(self.press, 100)])
        run = self._confirmed(self._run_vals([work]))
        vals = {"name": "S", "run_id": run.id}
        for fname, value in (("state", "done"), ("warning", "all fine")):
            with self.subTest(fname=fname):
                self._refused(lambda: self._analyst("cmc.abm.simulation", **{"default_%s" % fname: value}).create(vals))
                self._refused(lambda: self._analyst("cmc.abm.simulation").create({**vals, fname: value}))
        simulation = self._analyst("cmc.abm.simulation", default_benefit=500).create(vals)
        self.env.flush_all()
        self.assertEqual(simulation.benefit, 0.0)
        self._refused(lambda: simulation.write({"benefit": 500}))
