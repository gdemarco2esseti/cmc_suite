"""M40 (C4): the rolling forecast, profit gap and center budget engines get an interface."""

from odoo import Command
from odoo.tests.common import new_test_user, tagged

from .common import CmcBudgetCase, d


@tagged("post_install", "-at_install")
class TestFixCourseC4M40(CmcBudgetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="bud_m40_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        cls.center = cls._center("BUD M40 center")
        cls.version = cls._version(name="BUD M40", target_profit=500.0)
        cls._line(cls.version, cls.center, 1, 100.0)
        cls._line(cls.version, cls.center, 6, 100.0)
        cls._line(cls.version, None, 6, 300.0, kind="revenue", behavior="variable")

    def test_wizard_creates_forecast_from_cutoff(self):
        version = self._approve(self.version)
        action = version.with_user(self.user).action_cmc_rolling_forecast()
        wizard = self.env[action["res_model"]].with_user(self.user).with_context(**action["context"]).create({"cutoff": d(3, 31)})
        result = wizard.action_apply()
        forecast = self.env["cmc.plan.version"].browse(result["res_id"])
        self.assertEqual((forecast.version_type, forecast.parent_id), ("forecast", version))
        self.assertIn(d(6), forecast.budget_line_ids.mapped("date"))
        self.assertFalse(forecast.budget_line_ids.filtered(lambda line: line.date == d(1) and line.kind == "cost"))

    def test_profit_gap_field(self):
        gap = self.version._cmc_profit_gap()
        self.assertEqual(self.version.profit_gap, gap["gap"])
        self.assertEqual(self.version.planned_profit, gap["profit"])
        self.assertEqual((gap["profit"], gap["gap"]), (100.0, 400.0))

    def test_center_budget_action(self):
        action = self.version.with_user(self.user).action_cmc_center_budget()
        self.assertEqual(action["res_model"], "cmc.budget.line")
        lines = self.env["cmc.budget.line"].search(action["domain"])
        self.assertEqual(set(lines.mapped("kind")), {"cost"})
        self.assertEqual(self.version._cmc_center_budget()[self.center.id]["total"], 200.0)
