"""TS-008 T3, ronin RN-001: a controller who also has "Timesheet: own lines only" opens a cell of the cost analysis
matrix. The cell was computed for the whole company; the list shows only what the profile can read, and the title
says how many lines it leaves out instead of opening an unexplained empty or partial list."""

from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.tests.test_ts008_drilldown import split_warning
from odoo.addons.cmc_base.tests.test_ts009_coherence import CoherenceCase


@tagged("post_install", "-at_install")
class TestTs008DrilldownHiddenLines(CoherenceCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_mat = cls._element("TS8R materials", "TS8RMAT")
        cls.z = cls._center("TS8R Assembly Z", "final")
        cls.lines = cls._cost(cls.z, 1000.0, cls.el_mat) | cls._cost(cls.z, 400.0, cls.el_mat)
        cls.closing = cls._close_june()
        cls.ts_controller = new_test_user(
            cls.env,
            login="cmc_ts8_ts_own",
            groups="base.group_user,cmc_base.group_cmc_user,hr_timesheet.group_hr_timesheet_user",
            company_id=cls.company.id,
            company_ids=[(6, 0, cls.company.ids)],
        )

    def test_t3_title_counts_lines_hidden_to_the_profile(self):
        cell = self._matrix("pre").filtered(lambda line: line.center_id == self.z)
        self.assertAlmostEqual(cell.amount, 1400.0)
        action, warning = split_warning(cell.with_user(self.ts_controller).action_open_cost_lines())
        visible = self.env["account.analytic.line"].with_user(self.ts_controller).search(action["domain"])
        hidden = len(self.lines) - len(visible)
        self.assertTrue(hidden, "fixture: the timesheet rule hides lines without project from this profile")
        self.assertIn("%s lines not visible to your profile" % hidden, warning)
        self.assertNotIn("today", warning, "the lines did not change: only the profile hides them")

    def test_t3_controller_without_timesheet_group_sees_a_plain_title(self):
        cell = self._matrix("pre").filtered(lambda line: line.center_id == self.z)
        action = cell.with_user(self.cmc_user).action_open_cost_lines()
        self.assertEqual(action["type"], "ir.actions.act_window", "no warning when the lines match the cell")
