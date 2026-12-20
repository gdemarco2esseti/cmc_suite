"""CONSOLIDA: the center of a cost line becomes a stored column (`cmc_center_id`), filled here in one UPDATE.

With the columns already there the ORM does not recompute the two fields on update (400k lines: ~8 s in SQL,
measured on cmc_rn007 on 20/12/2026). The plan order is the one of `account.analytic.line._get_plan_fnames()`,
read from the tables: the project plan first, then the root plans by sequence and id."""

import logging

from odoo.tools import SQL

from odoo.addons.cmc_base.models.account_analytic_line import center_update_sql

_logger = logging.getLogger(__name__)


def _column_exists(cr, table, column):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", [table, column]
    )
    return bool(cr.fetchone())


def _plan_fnames(cr):
    cr.execute("SELECT value FROM ir_config_parameter WHERE key = 'analytic.project_plan'")
    row = cr.fetchone()
    project_plan = int(row[0]) if row and row[0] and row[0].isdigit() else 0
    cr.execute("SELECT id FROM account_analytic_plan WHERE parent_id IS NULL ORDER BY sequence, id")
    others = [plan_id for (plan_id,) in cr.fetchall() if plan_id != project_plan]
    fnames = ["account_id"] + [f"x_plan{plan_id}_id" for plan_id in others]
    return [fname for fname in fnames if _column_exists(cr, "account_analytic_line", fname)]


def migrate(cr, version):
    if not version:
        return
    if not _column_exists(cr, "account_analytic_account", "cmc_is_center"):
        cr.execute("ALTER TABLE account_analytic_account ADD COLUMN cmc_is_center boolean")
    cr.execute(
        "UPDATE account_analytic_account SET cmc_is_center = (cmc_center_type IS NOT NULL OR cmc_is_period IS TRUE)"
    )
    if not _column_exists(cr, "account_analytic_line", "cmc_center_id"):
        cr.execute("ALTER TABLE account_analytic_line ADD COLUMN cmc_center_id integer")
    cr.execute(center_update_sql(_plan_fnames(cr), SQL("TRUE")))
    _logger.info("CONSOLIDA: cost center stored on %s analytic lines", cr.rowcount)
