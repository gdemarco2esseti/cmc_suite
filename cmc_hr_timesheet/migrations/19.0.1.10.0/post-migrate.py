from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # why: a transfer now records the hours it reads; without the reads the ones already computed would look unread
    api.Environment(cr, SUPERUSER_ID, {})["cmc.labour.transfer"]._cmc_rebuild_reads()
