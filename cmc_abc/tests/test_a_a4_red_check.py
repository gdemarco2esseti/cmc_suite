"""Lot A4: a red conservation check keeps the run in draft without figures (DL-391), and the odd cent of a loop with a member
that serves only the loop."""

from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.tests.common import tagged

from .a_engine_common import AbcRunCase

ENGINE = "odoo.addons.cmc_abc.models.cmc_abc_engine"


@tagged("post_install", "-at_install")
class TestA4RedCheck(AbcRunCase):
    @classmethod
    def _e_build(cls):
        cls.model = cls._a_model("Red check", year=2028)
        cls.desk = cls._e_desk(cost=280000, model=cls.model)

    def _run(self, percent):
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_desk_run_vals(self.desk, (3000, 1000)))
        run.resource_line_ids.percent = percent
        return run

    def test_red_check_keeps_the_draft_without_figures(self):
        run = self._run(95)
        # why: stage 1 stops on a row that is not 100% until lot A2 lets it record the gap; the tolerance patch lets it through
        with patch("%s.PERCENT_TOLERANCE" % ENGINE, 1000.0):
            run.action_compute()
        self.assertEqual(run.state, "draft")
        self.assertRecordValues(self._e_check(run), [{"expected": 280000.0, "actual": 266000.0, "difference": 14000.0, "status": "error"}])
        self.assertFalse(run.result_ids or run.activity_cost_ids or run.flow_ids or run.bill_line_ids)
        self.assertFalse(run.total_resource_cost)
        self.assertFalse(self.env["cmc.run.register"].sudo().search([("res_model", "=", run._name), ("res_id", "=", run.id)]))
        run.resource_line_ids.percent = 100
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertEqual(set(run.check_ids.mapped("status")), {"ok"})

    def test_red_check_of_another_lot_refuses_too(self):
        run = self._run(100)
        red = [{"code": "other", "label": "Other", "status": "error"}]
        with patch.object(self.env.registry["cmc.abc.run"], "_cmc_checks", lambda run: red):
            run.action_compute()
        self.assertEqual((run.state, run.check_ids.mapped("code")), ("draft", ["other"]))
        self.assertFalse(run.result_ids)

    def test_loop_member_that_serves_only_the_loop(self):
        process = self._e_process("A4P", self.model)
        activities, lines = [], []
        for index, (amount, kind) in enumerate(((100.01, "secondary"), (33.35, "secondary"), (0.0, "primary"))):
            center = self._e_center("A4 centre %s" % index)
            vals = {"activity_type": kind, **({"reassign_driver_id": self.headcount.id} if kind == "secondary" else {})}
            activity = self._e_activity(
                "Serve the plant %s" % index, "A4-%s" % index, process, center, "customer" if kind == "primary" else "batch",
                self.desk.driver if kind == "primary" else None, self.model, **vals)
            resource = self._e_resource("A4 people %s" % index, "A4R%s" % index, center, model=self.model)
            if amount:
                self._e_cost(center, amount, self.salaries, date(2028, 1, 15))
            lines.append(Command.create({"resource_id": resource.id, "activity_id": activity.id, "percent": 100}))
            activities.append(activity)
        first, second, press = activities
        run = self._e_compute({
            **self._e_desk_run_vals(self.desk, (0, 0)), "resource_line_ids": lines,
            "line_ids": [self._e_edge(first, second, 1), self._e_edge(second, first, 3), self._e_edge(second, press, 4),
                         self._e_edge(press, self.desk.first, 1)],
        })
        self.assertAlmostEqual(self._e_result(run, self.desk.first).amount, 133.36, places=2)
        for activity in activities:
            given = sum(run.flow_ids.filtered(lambda f, a=activity: f.source_activity_id == a).mapped("amount"))
            self.assertAlmostEqual(given, self._e_row(run, activity).total_cost, places=2, msg=activity.name)
        self._e_assert_conserved(run)
