"""CONSOLIDA — the center of a cost line is STORED on the line (`cmc_center_id`) and every reader uses it.

RN-003 (20/12/2026) gives a line with centers in two plan columns to its FIRST center in plan order. The rule
was copied in 26 places; now it lives in the compute of `cmc_center_id` only, and the stored value follows:
- the plan columns of the line (ORM dependency);
- an account becoming, or no longer being, a center (`cmc_is_center`);
- the order of the root plans (RN-006: the core caches it in an ormcache that `write()` does not clear);
- an account moved to another plan (the core moves the column values with a raw SQL UPDATE).

Fixture: two non-project root plans A (sequence 1) and B (sequence 2), a final center on each (CA, CB) and a
project-plan account P that is no center. Line `both` carries P, CA and CB: its center is CA.
"""

import pathlib
import re
from datetime import date

from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.modules.module import get_module_path
from odoo.tests.common import tagged

from .test_ts009_coherence import CoherenceCase


def _stored_center(env, line):
    env.flush_all()
    env.cr.execute("SELECT cmc_center_id FROM account_analytic_line WHERE id = %s", [line.id])
    return env.cr.fetchone()[0]


@tagged("post_install", "-at_install")
class TestConsolidaStoredCenter(CoherenceCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # why: the tests reorder the shared root plans; the rollback restores the rows, not the ormcache
        cls.addClassCleanup(cls.registry.clear_cache, "stable")
        Plan = cls.env["account.analytic.plan"]
        cls.plan_a = Plan.create({"name": "CONS plan A", "sequence": 1})
        cls.plan_b = Plan.create({"name": "CONS plan B", "sequence": 2})
        cls.col_a, cls.col_b = cls.plan_a._column_name(), cls.plan_b._column_name()
        Account = cls.env["account.analytic.account"]
        cls.ca = Account.create({"name": "CONS CA", "plan_id": cls.plan_a.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.cb = Account.create({"name": "CONS CB", "plan_id": cls.plan_b.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.p = Account.create({"name": "CONS project P", "plan_id": cls.plan.id, "company_id": cls.company.id})
        cls.element = cls._element("CONS materials", "CONSMAT")
        cls.both = cls.AL.create({
            "name": "cons both", "account_id": cls.p.id, cls.col_a: cls.ca.id, cls.col_b: cls.cb.id,
            "amount": -400.0, "date": date(2026, 6, 15), "company_id": cls.company.id,
            "cmc_behavior": "fixed", "cmc_cost_element_id": cls.element.id,
        })
        cls.only_b = cls.AL.create({
            "name": "cons only B", "account_id": cls.p.id, cls.col_b: cls.cb.id,
            "amount": -100.0, "date": date(2026, 6, 15), "company_id": cls.company.id,
            "cmc_behavior": "fixed", "cmc_cost_element_id": cls.element.id,
        })

    def test_field_is_stored_and_indexed(self):
        field = self.AL._fields["cmc_center_id"]
        self.assertTrue(field.store)
        self.assertTrue(field.index)
        self.assertTrue(self.env["account.analytic.account"]._fields["cmc_is_center"].store)

    def test_stored_value_is_the_first_center_in_plan_order(self):
        self.assertEqual(_stored_center(self.env, self.both), self.ca.id)
        self.assertEqual(_stored_center(self.env, self.only_b), self.cb.id)

    def test_project_account_is_no_center(self):
        self.assertFalse(self.p.cmc_is_center)
        self.assertTrue(self.ca.cmc_is_center)
        period = self.env["account.analytic.account"].create(
            {"name": "CONS period", "plan_id": self.plan_a.id, "cmc_is_period": True, "company_id": self.company.id}
        )
        self.assertTrue(period.cmc_is_center)

    def test_reorder_plans_moves_the_lines_with_two_centers(self):
        # RN-006: B before A -> the line with CA and CB belongs to CB, at once and for every worker
        self.plan_b.sequence = 0
        self.assertEqual(self.AL._get_plan_fnames().index(self.col_b), self.AL._get_plan_fnames().index(self.col_a) - 1)
        self.assertEqual(_stored_center(self.env, self.both), self.cb.id)
        self.assertEqual(self.both.cmc_center_id, self.cb)
        self.assertEqual(_stored_center(self.env, self.only_b), self.cb.id)

    def test_reorder_after_a_closing_warns_on_the_drilled_cell(self):
        closing = self.env["cmc.closing.run"].create({
            "name": "CONS June", "method": "direct", "company_id": self.company.id,
            "date_from": date(2026, 6, 1), "date_to": date(2026, 6, 30),
        })
        closing.action_compute()
        cell = closing.cost_analysis_ids.filtered(
            lambda line: line.state == "pre" and line.center_id == self.ca and line.element_id == self.element
        )
        self.assertEqual(cell.amount, 400.0)
        self.assertEqual(cell.action_open_cost_lines()["type"], "ir.actions.act_window", "no drift before the reorder")
        self.plan_b.sequence = 0
        action = cell.action_open_cost_lines()
        self.assertEqual(action["type"], "ir.actions.client", "the frozen cell no longer matches its lines")
        self.assertIn("400", action["params"]["message"])
        self.assertFalse(self.AL.search(action["params"]["next"]["domain"]))

    def test_account_that_stops_being_a_center(self):
        self.ca.cmc_center_type = False
        self.assertEqual(_stored_center(self.env, self.both), self.cb.id)
        self.ca.cmc_center_type = "auxiliary"
        self.assertEqual(_stored_center(self.env, self.both), self.ca.id)

    def test_center_type_change_keeps_the_center(self):
        self.ca.cmc_center_type = "auxiliary"
        self.assertEqual(_stored_center(self.env, self.both), self.ca.id)

    def test_account_moved_to_another_plan(self):
        # the core moves the column values with a raw UPDATE (analytic_account._update_accounts_in_analytic_lines)
        cc = self.env["account.analytic.account"].create(
            {"name": "CONS CC", "plan_id": self.plan_b.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        line = self.AL.create({
            "name": "cons moved", "account_id": False, self.col_a: self.ca.id, self.col_b: cc.id,
            "amount": -50.0, "date": date(2026, 6, 15), "company_id": self.company.id, "cmc_behavior": "fixed",
        })
        self.assertEqual(_stored_center(self.env, line), self.ca.id)
        cc.plan_id = self.plan  # the project plan: its column comes first
        self.env.invalidate_all()
        self.assertEqual(line.account_id, cc)
        self.assertEqual(_stored_center(self.env, line), cc.id)

    def test_inverse_from_the_cost_entry(self):
        line = self.AL.with_context(cmc_manual_entry=True).create({
            "name": "cons manual", "cmc_center_id": self.cb.id, "amount": -10.0, "date": date(2026, 6, 15),
            "company_id": self.company.id, "cmc_behavior": "fixed",
        })
        self.assertEqual(line[self.col_b], self.cb)
        self.assertEqual(_stored_center(self.env, line), self.cb.id)

    def test_inverse_refuses_a_non_center(self):
        # security review W1: the field is stored, a non-center written over RPC would stay as the center
        with self.assertRaises(ValidationError):
            self.only_b.cmc_center_id = self.p

    def test_resequence_without_order_change_rewrites_nothing(self):
        # security review W3: drag-and-drop writes every plan; only a real change rewrites the lines
        Line = type(self.env["account.analytic.line"])
        with patch.object(Line, "_cmc_recompute_center", autospec=True) as recompute:
            self.plan_a.sequence = self.plan_a.sequence
            self.plan_b.write({"sequence": self.plan_b.sequence})
        recompute.assert_not_called()
        with patch.object(Line, "_cmc_recompute_center", autospec=True, return_value=0) as recompute:
            self.plan_b.sequence = 0
        recompute.assert_called_once()

    def test_controller_filters_and_groups_by_center(self):
        AL = self.AL.with_user(self.cmc_user)
        lines = self.both | self.only_b
        self.assertEqual(AL.search([("cmc_center_id", "=", self.cb.id), ("id", "in", lines.ids)]), self.only_b)
        self.assertEqual(AL.search([("cmc_center_id", "!=", self.cb.id), ("id", "in", lines.ids)]), self.both)
        self.assertEqual(AL.search([("cmc_center_id", "not in", [self.ca.id]), ("id", "in", lines.ids)]), self.only_b)
        groups = dict(AL._read_group([("id", "in", lines.ids)], ["cmc_center_id"], ["amount:sum"]))
        self.assertEqual(groups, {self.ca: -400.0, self.cb: -100.0})

    def test_cost_groups_read_the_stored_center(self):
        costs = (self.ca | self.cb)._cmc_cost_groups(date(2026, 6, 1), date(2026, 6, 30), company=self.company)
        self.assertEqual((costs.get(self.ca.id), costs.get(self.cb.id)), (400.0, 100.0))


@tagged("post_install", "-at_install")
class TestConsolidaGuard(CoherenceCase):
    """The rule «first center in plan order» lives in ONE place: no reader may copy it again."""

    # the boolean rule, its SQL spelling, the deleted helper, and a read by plan column (ronin RN-002: the 26
    # copies grouped by `plan._column_name()`; a new one would count a line with two centers twice)
    COPY = re.compile(
        r"cmc_center_type\s+or\b[^\n]*cmc_is_period|cmc_center_type IS NOT NULL OR|_cmc_first_center_domain"
        r"|_column_name\(\)|_get_plan_fnames\(\)"
    )
    # the files that WRITE a center into its plan column, or own the rule: not readers
    WRITERS = (
        "cmc_base/models/account_analytic_account.py", "cmc_base/models/account_analytic_line.py",
        "cmc_base/models/account_analytic_plan.py", "cmc_base/models/cmc_allocation.py",
        "cmc_account/models/account_analytic_line.py", "cmc_mrp/models/mrp_production.py",
        "cmc_hr_timesheet/models/cmc_labour_transfer.py", "cmc_profitability/models/cmc_transfer_charge.py",
    )

    def test_no_reader_copies_the_first_center_rule(self):
        offenders = []
        modules = self.env["ir.module.module"].search([("name", "=like", "cmc\\_%"), ("state", "=", "installed")])
        for module in modules:
            root = pathlib.Path(get_module_path(module.name))
            for path in root.rglob("*.py"):
                if {"tests", "migrations"} & set(path.relative_to(root).parts):
                    continue
                for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if self.COPY.search(text):
                        offenders.append("%s/%s:%s" % (module.name, path.relative_to(root), number))
        allowed = {o for o in offenders if o.startswith(self.WRITERS)}
        self.assertEqual(sorted(set(offenders) - allowed), [], "read `cmc_center_id` / `cmc_is_center` instead")
