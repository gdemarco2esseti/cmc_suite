import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.cmc_base.models.account_analytic_line import CAPACITY_DERIVED_FIELDS

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # AD-129: the closings computed so far keep their figures; no split was stored, the analyses warn about it
    cr.execute("UPDATE cmc_closing_run SET fv_split_computed = FALSE WHERE state = 'done'")
    _logger.info("closing runs flagged as computed without the fixed/variable split: %s", cr.rowcount)
    env = api.Environment(cr, SUPERUSER_ID, {})
    rows = env["cmc.capacity.analysis"].search([])
    # AD-130: before any recompute, an analysis reads only the closing of its same period
    _logger.info("capacity analyses unlinked from a closing run of another period: %s", rows._cmc_unlink_period_mismatch())
    linked, ambiguous = rows._cmc_link_closing_runs()
    _logger.info("capacity analyses linked to a closing run of the same period: %s; ambiguous (2+ candidates): %s", linked, ambiguous)
    for fname in CAPACITY_DERIVED_FIELDS:
        env.add_to_compute(rows._fields[fname], rows)
    env.flush_all()
