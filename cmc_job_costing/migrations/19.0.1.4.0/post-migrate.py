from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    # why: only draft baselines are re-planned, so the contingency of their work packages enters BAC and PV;
    # an approved baseline (and the status reports measured on it) keeps the numbers it was approved with
    drafts = env["cmc.plan.version"].search([("version_type", "=", "baseline"), ("state", "=", "draft"), ("risk_ids", "!=", False)])
    for baseline in drafts:
        if baseline.estimate_line_ids:
            baseline._cmc_evm_plan()
