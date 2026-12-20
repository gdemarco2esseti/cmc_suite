"""TS-008 T3 — a cell of the cost analysis matrix opens the elementary costs that make it up.

Before (audit 20/12/2026): clicking a pivot cell listed the matrix rows themselves, one per center x element x
state, so the user saw the same total again and not the cost lines behind it. Now every matrix row has the action
`action_open_cost_lines`: the cost-base lines of its center (first center, RN-003), element and closing period.
A post-closing "reallocation" cell has no line of its own: it opens the closing line of its center, whose
received cost is the cell.

Also here: the Center filter of the Cost Entry screen (`cmc_center_id`) finds a line only under its first center,
like every reader since RN-003.

Fixture: the June network of the RN-003 tests (matrix 5.800: maintenance 3.600 labour served to Z and Y 60 h each,
Z 1.000 + 400 materials, the 400 also on V of another plan, V 50 materials, Y 600 materials) + an unclassified 150 on Y (cost
base: negative), an income line on Y (out of the cost base), a July line on Z (out of the period), an excluded
line on Z.
"""

from datetime import date

from odoo.tests.common import new_test_user, tagged
from odoo.tools.misc import format_amount

from .test_ts009_coherence import CoherenceCase


def split_warning(action):
    """(list action, warning text): a cell whose lines differ opens a sticky warning first, then the list."""
    if action["type"] == "ir.actions.client":
        return action["params"]["next"], action["params"]["message"]
    return action, ""


@tagged("post_install", "-at_install")
class TestTs008CellDrilldown(CoherenceCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_lab = cls._element("TS8 labour", "TS8LAB")
        cls.el_mat = cls._element("TS8 materials", "TS8MAT")
        cls.el_misc = cls._element("TS8 sundry", "TS8MISC")
        cls.maint = cls._center("TS8 Maintenance", "auxiliary")
        cls.z = cls._center("TS8 Assembly Z", "final")
        cls.y = cls._center("TS8 Assembly Y", "final")
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "TS8 alt plan"}
        )
        cls.v = cls.env["account.analytic.account"].create(
            {"name": "TS8 Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.labour = cls._cost(cls.maint, 3600.0, cls.el_lab)
        cls.z_mat = cls._cost(cls.z, 1000.0, cls.el_mat)
        cls.twice = cls._cost(cls.z, 400.0, cls.el_mat)
        cls.twice[cls.plan_alt._column_name()] = cls.v
        cls.v_mat = cls.AL.create({
            "name": "ts8 cost on v", cls.plan_alt._column_name(): cls.v.id, "amount": -50.0, "date": date(2026, 6, 15),
            "company_id": cls.company.id, "cmc_behavior": "fixed", "cmc_cost_element_id": cls.el_mat.id,
        })
        cls.y_mat = cls._cost(cls.y, 600.0, cls.el_mat)
        cls.y_unclassified = cls._cost(cls.y, 150.0, cls.el_misc, behavior=False)
        # out of the cell: income (positive, unclassified), another month, excluded from controlling
        cls.y_income = cls._cost(cls.y, -90.0, cls.el_misc, behavior=False)
        cls.z_july = cls._cost(cls.z, 70.0, cls.el_mat)
        cls.z_july.date = date(2026, 7, 10)
        cls.z_excluded = cls._cost(cls.z, 30.0, cls.el_mat)
        cls.z_excluded.cmc_excluded = True
        cls._service(cls.maint, cls.z, 60)
        cls._service(cls.maint, cls.y, 60)
        cls.closing = cls._close_june()
        cls.ribalt = cls.env.ref("cmc_base.cost_element_ribaltamento")

    def _cell(self, state, center, element):
        cell = self._matrix(state).filtered(lambda line: line.center_id == center and line.element_id == element)
        self.assertEqual(len(cell), 1, "one matrix row for %s x %s (%s)" % (center.name, element.name, state))
        return cell

    def _open(self, cell):
        """The action as the controlling user presses it, and the records it lists."""
        action, self.warning = split_warning(cell.with_user(self.cmc_user).action_open_cost_lines())
        records = self.env[action["res_model"]].with_user(self.cmc_user).search(action["domain"])
        return action, records

    def test_t3_fixture_matrix(self):
        self.assertAlmostEqual(sum(self._matrix("pre").mapped("amount")), 5800.0)
        self.assertAlmostEqual(self._cell("pre", self.z, self.el_mat).amount, 1400.0)

    def test_t3_cell_lists_its_cost_lines_and_they_sum_to_the_cell(self):
        cell = self._cell("pre", self.z, self.el_mat)
        action, lines = self._open(cell)
        self.assertEqual(action["res_model"], "account.analytic.line")
        list_view = self.env["ir.ui.view"].browse(action["views"][0][0])
        self.assertIn('name="amount"', self.env["account.analytic.line"].get_view(list_view.id, "list")["arch"])
        self.assertEqual(lines, self.z_mat | self.twice, "June materials of Z: not July, not the excluded line")
        self.assertAlmostEqual(-sum(lines.mapped("amount")), cell.amount)

    def test_t3_every_pre_cell_ties_out(self):
        for cell in self._matrix("pre"):
            with self.subTest(center=cell.center_id.name, element=cell.element_id.name):
                _action, lines = self._open(cell)
                self.assertAlmostEqual(-sum(lines.mapped("amount")), cell.amount)

    def test_t3_title_is_plain_when_lines_match_the_cell(self):
        action, _lines = self._open(self._cell("pre", self.z, self.el_mat))
        self.assertFalse(self.warning)
        self.assertEqual(action["type"], "ir.actions.act_window")

    def test_t3_title_warns_when_lines_changed_after_the_closing(self):
        # ronin RN-002: an invoice of 50 dated in June, booked after the closing: the list sums 1.450, the cell 1.400
        self._cost(self.z, 50.0, self.el_mat)
        action, lines = self._open(self._cell("pre", self.z, self.el_mat))
        self.assertAlmostEqual(-sum(lines.mapped("amount")), 1450.0)
        self.assertIn("today", self.warning)
        self.assertNotIn("recompute", self.warning, "the code sees that the sums differ, not why: no cause, no order")
        user_env, currency = self.env(user=self.cmc_user), self.company.currency_id
        self.assertIn(format_amount(user_env, 1450.0, currency), self.warning)
        self.assertIn(format_amount(user_env, 1400.0, currency), self.warning)

    def test_t3_title_names_the_company_to_activate(self):
        # ronin round 2 RN-002: the matrix of the parent is readable from a branch, its lines are not
        branch = self.env["res.company"].create({"name": "TS8 branch", "parent_id": self.company.id})
        self.cmc_user.company_ids |= branch
        cell = self._cell("pre", self.z, self.el_mat)
        _action, warning = split_warning(
            cell.with_user(self.cmc_user).with_context(allowed_company_ids=[branch.id]).action_open_cost_lines()
        )
        self.assertIn("activate that company", warning)
        self.assertIn(self.company.name, warning)
        self.assertNotIn("profile", warning)

    def test_t3_title_does_not_advise_a_company_the_user_cannot_activate(self):
        # ronin round 3 RN-001: allowed only the branch, the user still reads the parent's matrix (parent_of)
        branch = self.env["res.company"].create({"name": "TS8 branch only", "parent_id": self.company.id})
        branch_user = new_test_user(
            self.env, login="cmc_ts8_branch_only", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=branch.id, company_ids=[(6, 0, branch.ids)],
        )
        cell = self._cell("pre", self.z, self.el_mat)
        _action, warning = split_warning(
            cell.with_user(branch_user).with_context(allowed_company_ids=[branch.id]).action_open_cost_lines()
        )
        self.assertNotIn("activate", warning)
        self.assertIn("not visible to your profile", warning)

    def test_t3_cell_keeps_unclassified_cost_and_leaves_income_out(self):
        _action, lines = self._open(self._cell("pre", self.y, self.el_misc))
        self.assertEqual(lines, self.y_unclassified, "a negative unclassified line is a cost, a positive one is income")

    def test_t3_line_with_two_centers_only_under_its_first_center(self):
        _action, lines = self._open(self._cell("pre", self.z, self.el_mat))
        self.assertIn(self.twice, lines)
        cell = self._cell("pre", self.v, self.el_mat)
        self.assertAlmostEqual(cell.amount, 50.0)
        _action, lines = self._open(cell)
        self.assertEqual(lines, self.v_mat, "the line of Z that also carries V is not listed under V")

    def test_t3_post_cell_of_a_final_center_lists_the_same_lines(self):
        _action, lines = self._open(self._cell("post", self.z, self.el_mat))
        self.assertEqual(lines, self.z_mat | self.twice)

    def test_t3_reallocation_cell_opens_the_closing_line(self):
        cell = self._cell("post", self.z, self.ribalt)
        action, records = self._open(cell)
        self.assertEqual(action["res_model"], "cmc.closing.line")
        self.assertEqual(records.run_id, self.closing)
        self.assertEqual(records.center_id, self.z)
        self.assertAlmostEqual(records.cost_received, cell.amount)

    def test_t3_pre_cell_with_reallocation_element_lists_its_lines(self):
        # ronin RN-003: a line booked by hand on the reallocation element is a real cost; its "pre" cell lists it
        manual = self._cost(self.y, 25.0, self.ribalt)
        closing = self._close_june()
        cell = closing.cost_analysis_ids.filtered(lambda l: l.state == "pre" and l.center_id == self.y and l.element_id == self.ribalt)
        action, lines = self._open(cell)
        self.assertEqual(action["res_model"], "account.analytic.line")
        self.assertEqual(lines, manual)


@tagged("post_install", "-at_install")
class TestCostEntryCenterFilter(CoherenceCase):
    """`cmc_center_id` filter: a line is found under the center the screen shows, its first center (RN-003)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_mat = cls._element("CF materials", "CFMAT")
        cls.z = cls._center("CF Assembly Z", "final")
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "CF alt plan"}
        )
        cls.v = cls.env["account.analytic.account"].create(
            {"name": "CF Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.project = cls.env["account.analytic.account"].create(
            {"name": "CF Assembly V job", "plan_id": cls.plan.id, "company_id": cls.company.id}
        )
        cls.on_z = cls._cost(cls.z, 100.0, cls.el_mat)
        cls.twice = cls._cost(cls.z, 400.0, cls.el_mat)
        cls.twice[cls.plan_alt._column_name()] = cls.v
        cls.on_v = cls.AL.create({
            "name": "cf on v", cls.plan_alt._column_name(): cls.v.id, "amount": -50.0, "date": date(2026, 6, 15),
            "company_id": cls.company.id, "cmc_behavior": "fixed", "cmc_cost_element_id": cls.el_mat.id,
        })
        # a job (not a center) in the first column, V in the second: V is its center
        cls.job_on_v = cls._cost(cls.project, 20.0, cls.el_mat)
        cls.job_on_v[cls.plan_alt._column_name()] = cls.v
        cls.lines = cls.on_z | cls.twice | cls.on_v | cls.job_on_v

    def _find(self, operator, value):
        return self.AL.with_user(self.cmc_user).search([("id", "in", self.lines.ids), ("cmc_center_id", operator, value)])

    def test_fixture_shown_centers(self):
        self.assertEqual(self.twice.cmc_center_id, self.z)
        self.assertEqual(self.job_on_v.cmc_center_id, self.v)

    def test_filter_equal(self):
        self.assertEqual(self._find("=", self.z.id), self.on_z | self.twice)
        self.assertEqual(self._find("=", self.v.id), self.on_v | self.job_on_v, "the line with two centers stays under Z")

    def test_filter_in(self):
        self.assertEqual(self._find("in", [self.v.id]), self.on_v | self.job_on_v)
        self.assertEqual(self._find("in", (self.z | self.v).ids), self.lines)

    def test_filter_by_name(self):
        # the job's name contains "Assembly V" but a job is not a center
        self.assertEqual(self._find("ilike", "CF Assembly V"), self.on_v | self.job_on_v)

    def test_filter_no_center_and_negation(self):
        job_only = self._cost(self.project, 5.0, self.el_mat)
        self.lines |= job_only
        self.assertEqual(self._find("=", False), job_only, "only the line with no center in any column")
        self.assertEqual(self._find("!=", False), self.lines - job_only)
        self.assertEqual(self._find("!=", self.z.id), self.lines - self.on_z - self.twice)

    def test_every_line_found_under_the_center_it_shows(self):
        for line in self.lines:
            with self.subTest(line=line.amount):
                self.assertIn(line, self._find("=", line.cmc_center_id.id))
