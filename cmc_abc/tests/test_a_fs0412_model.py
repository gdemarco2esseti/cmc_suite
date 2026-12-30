"""FS-0412 US-02 - versions of the ABC model: copy, approval, lock once used by a confirmed run, change log, side by side.

CONTRACT (see a_common)
- ``action_cmc_new_version()`` copies activities (``origin_id``), processes, tasks, macro-activities, attributes, measures and resources; the
  drivers are shared records, the copy links the same ones. The copy is a draft with a ``copy`` row in its log.
- Changing the driver of an activity logs kind ``driver``: "driver changed: transaction → duration" (the nature of the two drivers).
- ``_cmc_check_editable()`` holds for the model, its activities, macro-activities and resources; archiving an activity stays allowed.
- Run lines (``cmc.abc.resource.line``, ``cmc.abc.line``, ``cmc.abc.capacity``) hold content of ``run.model_id`` only; a run without a version
  holds content without a version.
- ``cmc.abc.version.compare`` (transient): ``base_run_id``, ``new_run_id``, ``action_compute()`` -> ``line_ids`` (``cost_object_id``,
  ``base_amount``, ``new_amount``, ``difference``, ``difference_percent``), ``base_total``, ``new_total``, ``log_ids`` (log of the new version).
The figures of AC-06 (60,000 on P1 and P2) come with lot A3; here the fixture of a_common: hours 30 / 144 against setups 5 / 1.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .a_common import AbcModelCase

MSG_USED = "Model used by confirmed runs: create a new version."
MSG_OVERLAP = "An approved model already exists for these periods."
MSG_ASSUMPTIONS = "Document the assumptions of the model before approving it."


@tagged("post_install", "-at_install")
class TestFs0412Model(AbcModelCase):
    def _model_with_activity(self, name, **vals):
        model = self._a_model(name, **vals)
        self._a_activity(model, self._a_process(model), "Set up the machine", "A-ATT-01", driver=self.setup_hours)
        return model

    # ---- copy -------------------------------------------------------------

    def test_ac05_new_version_is_a_draft_copy(self):
        # FS-0412 AC-05: the Controller copies an approved model: draft, linked to its origin, same content
        new = self._a_new_version(self.approved_model)
        self.assertEqual(len(new), 1)
        self.assertRecordValues(new, [{
            "state": "draft", "origin_id": self.approved_model.id, "company_id": self.company_a.id, "kind": "strategic", "materiality_pct": 5.0,
        }])
        self.assertEqual(self.approved_model.state, "approved")
        for fname in ("activity_ids", "resource_ids"):
            self.assertEqual(sorted(new[fname].mapped("code")), sorted(self.approved_model[fname].mapped("code")), fname)
            self.assertFalse(new[fname] & self.approved_model[fname])
        self.assertEqual(new.activity_ids.origin_id, self.approved_model.activity_ids)
        self.assertEqual(new.activity_ids.driver_id, self.approved_model.activity_ids.driver_id)
        self.assertEqual(new.activity_ids.reassign_driver_id, self.headcount)

    def test_ac05_copy_points_inside_the_new_version(self):
        # FS-0412 AC-05: process, macro-activity and task links are those of the copy, never of the origin
        self.env["cmc.abc.activity"].create({
            "name": "Load the die", "code": "A-TASK-01", "node_type": "task", "parent_id": self.content.setup.id,
            "model_id": self.approved_model.id, "company_id": self.company_a.id,
        })
        new = self._a_new_version(self.approved_model)
        copy = self._a_copy_content(self.content, new)
        self.assertEqual(copy.setup.process_id, copy.produce)
        self.assertEqual(copy.setup.child_ids.name, "Load the die")
        self.assertEqual(copy.macro.activity_ids, copy.custrec | copy.itemrec)
        self.assertEqual(new.activity_ids.parent_id.model_id, new)
        self.assertEqual(self.content.macro.activity_ids, self.content.custrec | self.content.itemrec)

    def test_ac05_copy_keeps_the_attributes(self):
        # FS-0401 par. 15 (proposal taken): the judgements are inherited by the new version
        values = self._a_value("VA_CLASS", "VA2") | self._a_value("COQ", "prevention")
        self.content.setup.cmc_attribute_value_ids = [Command.set(values.ids)]
        new = self._a_new_version(self.approved_model)
        self.assertEqual(self._a_copy_content(self.content, new).setup.cmc_attribute_value_ids, values)

    def test_ac05_copy_is_logged(self):
        # FS-0412 par. 7.2 step 1: the new version opens its own change log
        entry = self._a_new_version(self.approved_model).log_ids.filtered(lambda log: log.kind == "copy")
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry.user_id, self.controller)
        self.assertTrue(entry.date)
        self.assertIn("Model 1", entry.description)

    def test_ac05_copy_query_count(self):
        # access cost: a dictionary has up to 300 activities: the copy must stay under one query per activity
        def version(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            process = self._a_process(model)
            self.env["cmc.abc.activity"].create([
                self._a_activity_vals(model, process, "Do work %s" % index, "W%03d" % index, driver=self.setup_hours) for index in range(count)
            ])
            return model

        def cost(model):
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            self._a_new_version(model)
            self.env.flush_all()
            return self.cr.sql_log_count - start

        small = cost(version(4, 2032))
        self.assertLess(cost(version(64, 2033)) - small, 60)

    # ---- approval ---------------------------------------------------------

    def test_ac08_overlapping_approved_models_refused(self):
        # FS-0412 AC-08: one approved model per period
        model = self._model_with_activity("Model 2", date_from=date(2027, 6, 1)).with_user(self.controller)
        with self._a_refused(MSG_OVERLAP):
            model.action_cmc_approve()
        self.assertEqual(model.state, "draft")

    def test_ac08_dates_moved_after_the_approval(self):
        # FS-0412 AC-08: the rule holds also when the validity of an approved model is moved
        model = self._model_with_activity("Model 2", year=2028)
        model.with_user(self.controller).action_cmc_approve()
        with self._a_refused(MSG_OVERLAP):
            model.date_from = date(2027, 12, 1)

    def test_ac08_archived_and_other_company_do_not_clash(self):
        # FS-0412 AC-08: an archived version frees its periods, another company has its own model
        self.approved_model.with_user(self.controller).action_cmc_archive_version()
        self.assertEqual(self.approved_model.state, "archived")
        model = self._model_with_activity("Model 2").with_user(self.controller)
        model.action_cmc_approve()
        self.assertEqual(model.state, "approved")
        company_b = self.env["res.company"].create({"name": "CMC F2-04 model B"})
        env_b = self.env(context=dict(self.env.context, allowed_company_ids=company_b.ids))
        other = env_b["cmc.abc.model"].create({
            "name": "Model B", "company_id": company_b.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31), "assumptions": "Own",
        })
        other.action_cmc_approve()
        self.assertEqual(other.state, "approved")

    def test_ac09_assumptions_are_needed_to_approve(self):
        # FS-0412 AC-09: a model without documented assumptions is not approved
        model = self._model_with_activity("Model 2", year=2028, assumptions=False).with_user(self.controller)
        with self._a_refused(MSG_ASSUMPTIONS):
            model.action_cmc_approve()

    def test_role_only_the_controller_approves(self):
        # FS-0412 par. 3: approval, archive and copy are the Controller's; nobody types the state
        model = self._model_with_activity("Model 2", year=2028)
        for user in (self.responsible, self.direction, self.analyst):
            with self.subTest(user=user.login):
                with self.assertRaises(AccessError):
                    model.with_user(user).action_cmc_approve()
                with self.assertRaises(AccessError):
                    self.approved_model.with_user(user).action_cmc_archive_version()
                with self.assertRaises(AccessError):
                    self.approved_model.with_user(user).action_cmc_new_version()
        with self.assertRaises(UserError):
            model.with_user(self.controller).state = "approved"
        self.assertEqual(model.state, "draft")

    # ---- confirmed runs ---------------------------------------------------

    def test_ac18_confirm_needs_an_approved_model(self):
        # FS-0412 AC-18: computing on a draft model is allowed, confirming is not
        run = self._a_run(self._a_content(self.draft_model))
        self.assertEqual(run.state, "done")
        with self._a_refused("The model Model 0 is not approved: approve it before confirming the run."):
            run.with_user(self.controller).action_cmc_confirm()
        self.assertFalse(run.cmc_confirmed)

    def test_ac18_approved_model_is_confirmed(self):
        # FS-0412 AC-18: with an approved model the confirmation goes through and nothing is lost on the way
        run = self._a_run(confirm=True)
        self.assertTrue(run.cmc_confirmed)
        self.assertAlmostEqual(run.total_object_cost, 67000.0, places=2)
        self.assertAlmostEqual(run.sustaining_cost, 3000.0, places=2)

    def test_ac07_used_model_is_locked(self):
        # FS-0412 AC-07: a driver, an activity, a resource, a macro-activity or an assumption behind a confirmed run does not move
        self._a_run(confirm=True)
        env = self.env(user=self.controller)
        c = self.content
        for label, edit in (
            ("driver", lambda: c.setup.with_env(env).write({"driver_id": self.setups.id})),
            ("attribute", lambda: c.setup.with_env(env).write({"cmc_attribute_value_ids": [Command.link(self._a_value("COQ", "prevention").id)]})),
            ("resource", lambda: c.res_press.with_env(env).write({"cost_element_ids": [Command.set(self.salaries.ids)]})),
            ("macro", lambda: c.macro.with_env(env).unlink()),
            ("assumptions", lambda: self.approved_model.with_env(env).write({"assumptions": "Other"})),
            ("new activity", lambda: self._a_activity(self.approved_model, c.produce, "Clean the press", "A-ATT-09", driver=self.setup_hours, env=env)),
            ("delete", lambda: self.approved_model.with_env(env).unlink()),
        ):
            with self.subTest(edit=label), self._a_refused(MSG_USED):
                edit()
        self.assertEqual(c.setup.driver_id, self.setup_hours)

    def test_ac07_approved_but_unused_model_is_editable(self):
        # FS-0412 par. 7.4: the lock comes from the confirmed runs: a computed one can still be reset
        self._a_run()
        self.content.setup.with_user(self.controller).driver_id = self.setups
        self.assertEqual(self.content.setup.driver_id, self.setups)

    def test_ac07_new_version_is_free(self):
        # FS-0412 AC-07: the way out the message points to: the copy of a used model is editable
        self._a_run(confirm=True)
        copy = self._a_copy_content(self.content, self._a_new_version(self.approved_model))
        copy.setup.with_user(self.controller).driver_id = self.setups
        self.assertEqual(copy.setup.driver_id, self.setups)

    # ---- a run holds one version ------------------------------------------

    def test_run_refuses_content_of_another_version(self):
        # plan contract: activities and resources of a run come from the version it declares
        other = self._a_content(self.draft_model)
        run = self.env["cmc.abc.run"].create(self._a_run_vals(self.content))
        free = self.env["cmc.abc.activity"].create({"name": "Free work", "code": "F204FREE", "company_id": self.company_a.id})
        for label, fname, vals in (
            ("resource driver", "resource_line_ids", {"resource_id": self.content.res_press.id, "activity_id": other.setup.id, "percent": 0}),
            ("resource", "resource_line_ids", {"resource_id": other.res_press.id, "activity_id": self.content.setup.id, "percent": 0}),
            ("edge", "line_ids", {"activity_id": other.chase.id, "cost_object_id": self.obj_p1.id, "driver_qty": 1}),
            ("capacity", "capacity_line_ids", {"activity_id": other.setup.id, "practical_capacity": 200}),
            ("no version", "line_ids", {"activity_id": free.id, "cost_object_id": self.obj_p1.id, "driver_qty": 1}),
        ):
            with self.subTest(line=label), self.assertRaises(UserError):
                run.write({fname: [Command.create(vals)]})

    def test_run_version_cannot_change_under_its_lines(self):
        # plan contract: moving a run to another version leaves its lines behind, so it is refused; a computed run is locked anyway
        run = self.env["cmc.abc.run"].create(self._a_run_vals(self.content))
        for model_id in (self.draft_model.id, False):
            with self.subTest(model_id=model_id), self.assertRaises(UserError):
                run.model_id = model_id

    # ---- change log and side by side --------------------------------------

    def test_ac06_driver_change_is_logged(self):
        # FS-0412 AC-06: the log of the new version says what changed, who and when
        new = self._a_new_version(self.approved_model)
        setup = self._a_copy_content(self.content, new).setup.with_user(self.controller)
        setup.driver_id = self.setups
        entry = new.log_ids.filtered(lambda log: log.kind == "driver")
        self.assertEqual(len(entry), 1)
        self.assertIn("driver changed: duration → transaction", entry.description)
        self.assertEqual(entry.user_id, self.controller)
        self.assertFalse(self.approved_model.log_ids.filtered(lambda log: log.kind == "driver"))

    def _two_runs(self):
        new = self._a_new_version(self.approved_model)
        copy = self._a_copy_content(self.content, new)
        copy.setup.driver_id = self.setups
        return self._a_run(), self._a_run(copy, setup_qty=(5, 1)), new

    def test_ac06_versions_side_by_side(self):
        # FS-0412 AC-06: same period, same spending: the products move, the total does not
        base, new_run, new = self._two_runs()
        compare = self.env(user=self.analyst)["cmc.abc.version.compare"].create({"base_run_id": base.id, "new_run_id": new_run.id})
        compare.action_compute()
        # P1: 57,000 x 30/174 + 5,000 -> 57,000 x 5/6 + 5,000
        for obj, before, after, percent in ((self.obj_p1, 14827.59, 52500.0, 254.07), (self.obj_p2, 52172.41, 14500.0, -72.21)):
            line = compare.line_ids.filtered(lambda row, obj=obj: row.cost_object_id == obj)
            self.assertAlmostEqual(line.base_amount, before, places=2)
            self.assertAlmostEqual(line.new_amount, after, places=2)
            self.assertAlmostEqual(line.difference, after - before, places=2)
            self.assertAlmostEqual(line.difference_percent, percent, places=2)
        self.assertAlmostEqual(compare.base_total, 67000.0, places=2)
        self.assertAlmostEqual(compare.new_total, 67000.0, places=2)
        self.assertEqual(compare.log_ids, new.log_ids)

    def test_ac06_compare_needs_the_same_period(self):
        # FS-0412 par. 8.6: two versions are compared on one period only
        base, new_run, _new = self._two_runs()
        new_run.action_reset_to_draft()
        new_run.write({"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)})
        new_run.action_compute()
        with self._a_refused("Compare two runs of the same period."):
            self.env(user=self.analyst)["cmc.abc.version.compare"].create({"base_run_id": base.id, "new_run_id": new_run.id}).action_compute()
