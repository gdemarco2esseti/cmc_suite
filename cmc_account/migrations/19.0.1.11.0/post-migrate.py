from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """DL-077/090: photograph every component of the closed Actual months, from the live reading: new rows where a month has
    none, the missing components where it holds the ledger only (a database that went through the GL-only build)."""
    api.Environment(cr, SUPERUSER_ID, {})["cmc.gl.month.balance"]._cmc_photograph_closed_months(refill=True)
