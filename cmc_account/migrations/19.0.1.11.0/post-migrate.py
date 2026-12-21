from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """DL-077 / RN-018: photograph the closed Actual months that have no rows yet, from the live reading."""
    api.Environment(cr, SUPERUSER_ID, {})["cmc.gl.month.balance"]._cmc_photograph_closed_months()
