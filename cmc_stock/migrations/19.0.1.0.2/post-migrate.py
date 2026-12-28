from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # why: cmc_account fills cmc_intragroup when it is upgraded, before this module adds its exception (RN-136b)
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
    lines = env["account.analytic.line"].search([("cmc_stock_source", "!=", False), ("cmc_intragroup", "=", True)])
    for name in ("cmc_intragroup", "cmc_counterpart_company_id"):
        env.add_to_compute(lines._fields[name], lines)
    lines.flush_recordset(["cmc_intragroup", "cmc_counterpart_company_id"])
