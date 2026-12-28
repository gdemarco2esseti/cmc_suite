from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # DL-220: the revenue lines distributed before the routing get their dimensions; a line that has them is left alone
    api.Environment(cr, SUPERUSER_ID, {})["account.move.line"]._cmc_fill_revenue_dims()
