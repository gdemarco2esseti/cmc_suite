from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """DL-062/067: fill `cmc_month` of the posted cost and revenue lines with the one rule of the module."""
    api.Environment(cr, SUPERUSER_ID, {})["account.move.line"]._cmc_fill_home_months()
