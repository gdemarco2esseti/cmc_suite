"""Lot F2: the summary of the costs by configuration (FS-0109 US-04, AC-07, §7.1 step 5).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, F2. Fixed here where the contract leaves it open:
- ``cmc.configuration.summary`` (transient): ``company_id``, ``date_from``, ``date_to``, ``line_ids``, ``note``;
- ``cmc.configuration.summary.line`` (transient): ``code`` (full / figurative / economic), ``name``, ``amount``, ``res_model``, ``domain``,
  ``action_open_lines()``, in the shape of the rows of ``cmc.coge.statement``; ``res_model`` is empty on the economic row;
- the rows are there as soon as the summary is created, and in the form before any button; they follow the dates;
- ``note``: "The natures to neutralize are not subtracted: %(natures)s", empty when no setting valid in the span declares one;
- action ``cmc_account.action_cmc_configuration_summary``, menu ``cmc_account.menu_cmc_configuration_summary`` under
  ``cmc_base.menu_cmc_sec_analysis``.
The figurative lines come from the real generator (``e8_common``).
"""

from datetime import date

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tests import Form
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

from .e8_common import FIGURATIVE, OCT_LAST, E8Common
from .f2_01b_common import NOV, NOV_END, OCT, OCT_DAY

FULL = 282000.00  # FS-0109 §8.1
ECONOMIC = 292166.67
ROWS = [("full", "Full cost", FULL), ("figurative", "Figurative costs", FIGURATIVE), ("economic", "Economic-technical cost", ECONOMIC)]
PROJECT_MANAGER = "cmc_hr_timesheet.group_cmc_project_manager"


@tagged("post_install", "-at_install")
class TestF2ConfigurationSummary(E8Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.direction = cls._user("f2_direction", "cmc_base.group_cmc_direction")
        cls.responsible = cls._user("f2_responsible", "cmc_base.group_cmc_responsible")

    @classmethod
    def _user(cls, login, group):
        return new_test_user(
            cls.env, login=login, name=login, groups="base.group_user,%s" % group,
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _october(self):
        """FS-0109 §8.1 + §8.2: 282,000.00 of classified cost, then the three figuratives computed by the Analyst."""
        self._october_costs()
        self._october_settings()
        self._generate_as_analyst()

    def _summary(self, user=None, date_from=OCT, date_to=OCT_LAST, company=None):
        return self.env["cmc.configuration.summary"].with_user(user or self.direction).create({
            "company_id": (company or self.company).id, "date_from": date_from, "date_to": date_to,
        })

    @staticmethod
    def _rows(summary):
        return [(line.code, line.name, round(line.amount, 2)) for line in summary.line_ids]

    def _amounts(self, summary):
        return {code: amount for code, _name, amount in self._rows(summary)}

    # ---- AC-07 --------------------------------------------------------------------------------------------------------

    def test_ac07_direction_reads_the_three_rows(self):
        """FS-0109 AC-07: Direction opens the summary of October: full 282,000.00, figurative 10,166.67, economic-technical
        292,166.67, in this order and without pressing anything."""
        self._october()
        self.assertEqual(self._rows(self._summary()), ROWS)

    def test_ac07_same_figures_for_the_analyst(self):
        """Contract F2: the CdG users read the same company totals."""
        self._october()
        self.assertEqual(self._rows(self._summary(user=self.analyst)), ROWS)

    def test_rows_follow_the_dates(self):
        """FS-0109 §7.1: October moved to November: only the 1,000.00 of November, no figurative computed there."""
        self._october()
        self.env["account.analytic.line"].create({
            "name": "F2 costo di novembre", "account_id": self.amm.id, "amount": -1000.00, "date": NOV,
            "company_id": self.company.id, "cmc_cost_element_id": self.n_con.id, "cmc_behavior": "fixed",
        })
        summary = self._summary()
        self.assertEqual(self._amounts(summary)["full"], FULL)
        summary.write({"date_from": NOV, "date_to": NOV_END})
        self.assertEqual(self._amounts(summary), {"full": 1000.00, "figurative": 0.00, "economic": 1000.00})

    def test_default_span_is_the_current_month(self):
        """Contract F2: opened without dates, the summary is of the current month and of the current company."""
        summary = self.env["cmc.configuration.summary"].with_user(self.direction).create({})
        today = fields.Date.context_today(summary)
        self.assertEqual((summary.date_from, summary.date_to), (month_start(today), month_end(today)))
        self.assertEqual(summary.company_id, self.company)

    def test_dates_in_order(self):
        """As the statement: the span cannot end before it starts."""
        with self.assertRaises(ValidationError):
            self._summary(date_from=OCT_LAST, date_to=OCT)

    # ---- opening from the menu --------------------------------------------------------------------------------------------

    def test_menu_opens_the_computed_summary(self):
        """Contract F2 «computed on opening»: Controlling > Analysis; Direction sees the three rows before any button."""
        menu = self.env.ref("cmc_account.menu_cmc_configuration_summary").sudo()
        self.assertEqual(menu.parent_id, self.env.ref("cmc_base.menu_cmc_sec_analysis"))
        action = menu.action
        self.assertEqual(action, self.env.ref("cmc_account.action_cmc_configuration_summary").sudo())
        Summary = self.env["cmc.configuration.summary"].with_user(self.direction)
        if action._name == "ir.actions.server":
            opened = action.with_user(self.direction).run()
            self.assertEqual(opened["res_model"], Summary._name)
            form = Form(Summary.browse(opened["res_id"]))
        else:
            self.assertEqual(action.res_model, Summary._name)
            form = Form(Summary)
        self.assertEqual(len(form.line_ids), 3)

    def _reaches(self, user, menu):
        return menu.id in self.env["ir.ui.menu"].with_user(user).load_menus(False)

    def test_menu_visible_to_direction_and_cdg_only(self):
        """Contract F2: Direction, Analyst and Controller have the entry; a Responsible and a user outside the CdG do not."""
        menu = self.env.ref("cmc_account.menu_cmc_configuration_summary")
        self.assertEqual(
            [self._reaches(user, menu) for user in (self.direction, self.analyst, self.controller, self.responsible, self.outsider)],
            [True, True, True, False, False],
        )

    # ---- «Open lines» ---------------------------------------------------------------------------------------------------

    def _open(self, line, user):
        action = line.action_open_lines()
        self.assertEqual((action["type"], action["res_model"]), ("ir.actions.act_window", "account.analytic.line"))
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        return self.env["account.analytic.line"].with_user(user).search(Domain(domain))

    def test_open_lines_add_up_to_the_row(self):
        """Contract F2: Direction opens the lines behind the first two rows, read with her own rights: they add up to the row, the
        costs of November and the revenue stay out; the economic-technical row is a sum and opens nothing."""
        self._october()
        AL = self.env["account.analytic.line"]
        common = {"account_id": self.amm.id, "company_id": self.company.id}
        AL.create([
            {**common, "name": "F2 novembre", "amount": -1000.00, "date": NOV, "cmc_behavior": "fixed"},
            {**common, "name": "F2 provento", "amount": 800.00, "date": OCT_DAY},
        ])
        summary = self._summary()
        lines = {line.code: line for line in summary.line_ids}
        self.assertEqual(self._cost(self._open(lines["full"], self.direction)), FULL)
        figurative = self._open(lines["figurative"], self.direction)
        self.assertEqual(self._cost(figurative), FIGURATIVE)
        self.assertEqual(set(figurative.ids), set(self._figurative_lines().ids))
        self.assertFalse(lines["economic"].res_model)

    # ---- natures to neutralize --------------------------------------------------------------------------------------------

    def _owned_rent(self, **vals):
        return self._rent(property_owned=True, neutralized_element_ids=[Command.set(self.n_amm.ids)], **vals)

    def test_neutralized_natures_noted_and_not_subtracted(self):
        """Contract F2 (open question for the accountant): the depreciation declared to neutralize stays in the totals, and the
        summary says so with its name."""
        self._october_costs()
        self._owned_rent()
        self._generate_as_analyst()
        summary = self._summary()
        self.assertEqual(self._amounts(summary), {"full": FULL, "figurative": 2500.00, "economic": 284500.00})
        self.assertRegex(summary.note or "", r"The natures to neutralize are not subtracted: .*Ammortamenti")

    def test_no_note_without_natures_to_neutralize(self):
        """No declaration, or one that ended before the span: no note."""
        self._october()
        self.assertFalse(self._summary().note)
        self._owned_rent(date_from=date(2025, 1, 1), date_to=date(2025, 12, 31))
        self.assertFalse(self._summary().note)

    # ---- profiles and companies -------------------------------------------------------------------------------------------

    def test_responsible_and_plain_user_refused(self):
        """Contract F2: the company total is not for a Responsible, nor for a user outside the CdG."""
        self._october()
        for user in (self.responsible, self.outsider):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self._rows(self._summary(user=user))

    def test_project_manager_refused(self):
        """Contract F2: nor for a Project manager, who does not even see the menu."""
        if not self.env.ref(PROJECT_MANAGER, raise_if_not_found=False):
            self.skipTest("cmc_hr_timesheet not installed: no Project manager")
        manager = self._user("f2_project_manager", PROJECT_MANAGER)
        self.assertFalse(self._reaches(manager, self.env.ref("cmc_account.menu_cmc_configuration_summary")))
        with self.assertRaises(AccessError):
            self._rows(self._summary(user=manager))

    def test_multi_company_isolation(self):
        """FS-0111: the costs of the other company do not enter; its summary is refused to who does not work there."""
        self._october()
        other = self.setup_other_company(name="F2 other")["company"]
        center = self.env["account.analytic.account"].create({
            "name": "F2 altra", "code": "F2X", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": other.id,
        })
        self.env["account.analytic.line"].create({
            "name": "F2 costo altra", "account_id": center.id, "amount": -999.00, "date": OCT_DAY, "company_id": other.id,
            "cmc_behavior": "fixed",
        })
        self.assertEqual(self._rows(self._summary()), ROWS)
        with self.assertRaises(AccessError):
            self._rows(self._summary(company=other))

    # ---- cost of access ---------------------------------------------------------------------------------------------------

    def test_query_count_constant(self):
        """Invariant of Lot F: aggregates only: 6 or 306 cost lines, the same queries."""
        self._october()

        def measure():
            return self._count_queries(lambda: self._rows(self._summary()))

        measure()  # warm the caches
        small = measure()
        self.env["account.analytic.line"].create([
            {"name": f"F2 {index}", "account_id": self.sg.id, "amount": -1.0, "date": OCT_DAY, "company_id": self.company.id,
             "cmc_cost_element_id": self.n_ond.id, "cmc_behavior": "fixed"}
            for index in range(300)
        ])
        self.assertLessEqual(measure(), small + 1)
