"""FS-0112 / DL-229: migration of cmc_mrp 19.0.1.8.0. The line of the project leaves the relation of the work center lines, and the
cost base of every month and account stays what it was.

CONTRACT: ``cmc_mrp/migrations/19.0.1.8.0/post-migrate.py`` with ``migrate(cr, version)`` and ``MARKER``, the key of the
``ir.config_parameter`` that makes it run once. It writes relation tables only: no analytic line changes.

State of 19.0.1.7.2, seeded here by SQL on orders booked by the real flow:
- A, paired, the line of the project in both relations: out of the cost base;
- B, paired, the line of the project in the relation of the project only (booked before the wrong link existed): IN the base;
- C, no pair, the line of the project in both relations: in the base.
"""

import importlib.util
import os

from freezegun import freeze_time

from odoo.modules.module import get_manifest
from odoo.tests.common import tagged
from odoo.tools.parse_version import parse_version

from .fs0112_common import FROZEN, OCT, Fs0112MrpCommon

MIGRATION_VERSION = "19.0.1.8.0"
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations", MIGRATION_VERSION, "post-migrate.py")
WC_REL, MO_REL = "mrp_workorder_wc_analytic_rel", "mrp_workorder_mo_analytic_rel"


@tagged("post_install", "-at_install")
class TestFs0112Migration(Fs0112MrpCommon):
    def _load(self):
        self.assertTrue(os.path.isfile(SCRIPT), "cmc_mrp/migrations/%s/post-migrate.py is missing" % MIGRATION_VERSION)
        # why: the folder is named after a version, not importable
        spec = importlib.util.spec_from_file_location("cmc_mrp_post_migrate_1_8_0", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _relations(self):
        """{table: (work order column, line column)} of every relation between work orders and analytic lines."""
        tables = {}
        for model, comodel, swap in (("mrp.workorder", "account.analytic.line", False), ("account.analytic.line", "mrp.workorder", True)):
            for field in self.env[model]._fields.values():
                if field.type == "many2many" and field.store and field.comodel_name == comodel:
                    tables[field.relation] = (field.column2, field.column1) if swap else (field.column1, field.column2)
        return tables

    def _links(self, table, lines):
        _workorder, line = self._relations()[table]
        self.env.cr.execute("SELECT * FROM %s WHERE %s = ANY(%%s) ORDER BY 1, 2" % (table, line), (lines.ids,))
        return self.env.cr.fetchall()

    def _order(self, code, workcenter, paired):
        """A done MO of its own project, one hour; returns the line core booked on the project."""
        account = self.env["account.analytic.account"].create(
            {"name": "FS0112 %s" % code, "code": code, "plan_id": self.plan.id, "company_id": self.company.id}
        )
        project = self._project(account)
        mo = self._mo([(workcenter, 60.0)], center=None if paired else False)
        mo.sudo().project_id = project
        self._complete(mo, [60.0])
        self.env.flush_all()
        self.assertEqual(mo.workorder_ids.sudo().cmc_has_pair, paired, "precondition")
        return self._account_lines(account)

    def _seed(self):
        with freeze_time("2026-10-15 12:00:00"):
            both, unpaired = self._order("P-A", self.wc_line, True), self._order("P-C", self.wc_plain, False)
        single = self._order("P-B", self.wc_line, True)
        projects = both | unpaired | single
        self.assertEqual(len(projects), 3, "precondition: one line per project")
        self.env.flush_all()
        cr = self.env.cr
        for table, (_workorder, line) in self._relations().items():
            # why: the other relations did not exist in 19.0.1.7.2, or do not hold the line of a project (employee hours)
            if table != MO_REL:
                cr.execute("DELETE FROM %s WHERE %s = ANY(%%s)" % (table, line), (projects.ids,))
        cr.execute(
            "INSERT INTO %s (mrp_workorder_id, account_analytic_line_id) SELECT mrp_workorder_id, account_analytic_line_id"
            " FROM %s WHERE account_analytic_line_id = ANY(%%s)" % (WC_REL, MO_REL), ((both | unpaired).ids,),
        )
        self.env.invalidate_all()
        self.assertEqual(len(self._links(MO_REL, projects)), 3, "precondition")
        self.assertEqual(len(self._links(WC_REL, projects)), 2, "precondition")
        return projects

    def _check_base(self):
        """The cost base of 19.0.1.7.2 on the seeded state, per month and account."""
        base = {
            month: [(code, amount) for code, amount, _day in self._cost_base(month)] for month in (OCT, self.month)
        }
        self.assertEqual(base, {
            OCT: [("MAN", -100.00), ("MON", 45.00), ("P-C", -100.00), ("PRD", -45.00)],
            self.month: [("MON", 45.00), ("P-B", -45.00), ("PRD", -45.00)],
        })

    def test_manifest_version(self):
        # DL-229: the migration only runs if the installed version moves to 19.0.1.8.0
        self.assertGreaterEqual(parse_version(get_manifest("cmc_mrp")["version"]), parse_version(MIGRATION_VERSION))

    def test_migration_keeps_the_cost_base(self):
        # DL-229: relation tables only, once; same cost base per month and account
        projects = self._seed()
        module = self._load()
        # why: the real upgrade of this database already set the marker
        self.env["ir.config_parameter"].sudo().search([("key", "=", module.MARKER)]).unlink()
        lines = self._month_lines(OCT) | self._month_lines(self.month)
        fnames = [*FROZEN, "write_date"]
        before, center_links = lines.read(fnames), self._links(WC_REL, lines - projects)
        self.env.flush_all()
        state = None
        for _run in range(2):
            module.migrate(self.env.cr, "19.0.1.7.2")
            self.env.invalidate_all()
            self._check_base()
            self.assertFalse(self._links(WC_REL, projects), "the line of the project is no line of the work center")
            self.assertEqual(len(self._links(MO_REL, projects)), 3)
            self.assertEqual(self._links(WC_REL, lines - projects), center_links, "the lines of the work center keep their link")
            self.assertEqual(lines.exists().read(fnames), before, "no analytic line changes")
            current = {table: self._links(table, lines) for table in self._relations()}
            self.assertEqual(state or current, current, "the second run changes nothing")
            state = current
        self.assertTrue(self.env["ir.config_parameter"].sudo().search_count([("key", "=", module.MARKER)]), "run-once marker")
