from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # FS-0307: number and «Current situation» for the decisions older than the document; first approvers
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["cmc.decision"]._cmc_migrate_documents()
    env["cmc.decision"]._cmc_assign_approvers()
