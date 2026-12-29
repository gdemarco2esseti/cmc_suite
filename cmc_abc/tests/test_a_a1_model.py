"""Spec 04 lot A1, rules of the plan no acceptance criterion states: tags across versions (DL-376), clashing attribute codes,
the run checks and the entry point of other cost sources."""

from unittest.mock import patch

from odoo.tests.common import tagged

from .a_common import AbcModelCase


@tagged("post_install", "-at_install")
class TestA1Model(AbcModelCase):
    def _tag(self, activity, amount):
        line = self._a_cost(self.press, amount)
        line.cmc_activity_id = activity
        return line

    def _tagged_cost(self, run):
        return sum(run.flow_ids.filtered(lambda f: f.stage == "tag").mapped("amount"))

    def test_dl376_tags_follow_the_origin_chain_once(self):
        # DL-376: cost tagged on Model 1 reaches its grandchild version through the chain, and counts once
        second = self._a_new_version(self.approved_model)
        third = self._a_new_version(second)
        content = self._a_copy_content(self._a_copy_content(self.content, second), third)
        self.assertEqual(content.setup.origin_id.origin_id, self.content.setup)
        self._tag(self.content.setup, 1000)
        self._tag(content.setup, 500)
        run = self._a_run(content)
        self.assertAlmostEqual(self._tagged_cost(run), 1500.0, places=2)
        self.assertEqual(run.flow_ids.filtered(lambda f: f.stage == "tag").target_activity_id, content.setup)
        # a later tag does not flow backwards: the old version keeps its own
        self.assertAlmostEqual(self._tagged_cost(self._a_run()), 1000.0, places=2)

    def test_dl376_chain_survives_a_deleted_version(self):
        # DL-376: deleting the draft version in the middle keeps the older tags reaching the newer one
        second = self._a_new_version(self.approved_model)
        third = self._a_new_version(second)
        content = self._a_copy_content(self._a_copy_content(self.content, second), third)
        second.with_user(self.controller).unlink()
        self.assertEqual(content.setup.origin_id, self.content.setup)

    def test_dl376_run_without_version_reads_free_tags_only(self):
        # plan invariant 3: a tag of a version never enters a run without one; its cost stays reported
        free = self.env["cmc.abc.activity"].create({"name": "Free work", "code": "F204FREE", "company_id": self.company_a.id})
        self._tag(free, 300)
        self._tag(self.content.setup, 1000)
        resource = self.env["cmc.abc.resource"].create({
            "name": "Press", "code": "F204RF", "center_id": self.press.id, "company_id": self.company_a.id})
        run = self.env["cmc.abc.run"].create({
            "name": "Free", "company_id": self.company_a.id, "date_from": "2027-01-01", "date_to": "2027-01-31",
            "resource_line_ids": [(0, 0, {"resource_id": resource.id, "activity_id": free.id, "percent": 100})],
        })
        run.action_compute()
        self.assertAlmostEqual(self._tagged_cost(run), 300.0, places=2)
        self.assertAlmostEqual(run.unassigned_cost, 1000.0, places=2)
        self.assertAlmostEqual(run.in_scope_cost, run.total_resource_cost + run.unassigned_cost, places=2)

    def test_used_codes_do_not_block_the_shipped_attributes(self):
        # a customer may already use IMPORTANCE: the shipped one is skipped and logged, the upgrade goes on
        Attribute = self.env["cmc.attribute"]
        Attribute.search([("code", "=", "IMPORTANCE")]).unlink()
        own = Attribute.create({"name": "Our importance", "code": "IMPORTANCE", "company_id": self.company_a.id})
        with self.assertLogs("odoo.addons.cmc_abc.models.cmc_abc_campaign", level="WARNING") as logs:
            Attribute._cmc_ship_attributes()
        self.assertIn("IMPORTANCE", logs.output[0])
        self.assertEqual(Attribute.search([("code", "=", "IMPORTANCE")]), own)

    def test_run_checks_conservation(self):
        run = self._a_run()
        check = run.check_ids.filtered(lambda c: c.code == "conservation")
        self.assertRecordValues(check, [{"code": "conservation", "status": "ok", "difference": 0.0}])
        self.assertAlmostEqual(check.expected, 70000.0, places=2)
        self.assertEqual(set(run.check_ids.mapped("status")), {"ok"})
        run.action_reset_to_draft()
        self.assertFalse(run.check_ids)

    def test_run_takes_extra_activity_costs_and_warnings(self):
        # extension points of the plan contract: another source adds activity cost and a warning
        Run = self.env.registry["cmc.abc.run"]
        extra = [{"activity_id": self.content.setup.id, "fixed_amount": 87.0, "variable_amount": 0.0}]
        with patch.object(Run, "_cmc_extra_activity_costs", lambda run: extra), patch.object(Run, "_cmc_warnings", lambda run: ["Note"]):
            run = self._a_run()
        self.assertAlmostEqual(run.total_resource_cost, 70087.0, places=2)
        self.assertAlmostEqual(run.total_object_cost, 67087.0, places=2)
        self.assertEqual(run.compute_warning, "Note")
        self.assertEqual(set(run.check_ids.mapped("status")), {"ok"})

    def test_center_forgotten_by_the_model_is_told(self):
        # a center opened after the copy of the model: its cost reaches nothing, the checks say it without stopping the run
        self._a_cost(self._a_center("Forgotten department"), 500000)
        run = self._a_run()
        check = run.check_ids.filtered(lambda c: c.code == "coverage")
        self.assertRecordValues(check, [{"status": "warning", "difference": 500000.0}])
        self.assertIn("Forgotten department", check.message)
        self.assertEqual(run.state, "done")
