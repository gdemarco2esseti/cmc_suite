import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.cmc_base.models.account_analytic_line import CAPACITY_DERIVED_FIELDS

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # E6: coefficients per level, unused cost and the two new stored figures change formula; the capacity
    # analysis has no confirmation state, so every row is refreshed
    env = api.Environment(cr, SUPERUSER_ID, {})
    rows = env["cmc.capacity.analysis"].search([])
    # RN-001: propose the closing run before the recompute, which reads the cost received from it
    linked, ambiguous = rows._cmc_link_closing_runs()
    _logger.info("capacity analyses linked to a closing run: %s; ambiguous (2+ candidates): %s", linked, ambiguous)
    for fname in CAPACITY_DERIVED_FIELDS:
        env.add_to_compute(rows._fields[fname], rows)
    env.flush_all()
