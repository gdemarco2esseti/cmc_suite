import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # an installed function keeps feeding every month (FS-0102 AD-208): approved since ever, with its number; of several on one
    # (company, center, nature) the first by (name, id) stays approved, the one today's split already picks. Only rows
    # without number, so a second run changes nothing
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute(
        "SELECT id, company_id, center_id, element_id FROM cmc_cost_function WHERE number IS NULL ORDER BY name, id"
    )
    seen = set()
    for function_id, company_id, center_id, element_id in cr.fetchall():
        key = (company_id, center_id, element_id)
        number = env["ir.sequence"].with_company(company_id).next_by_code("cmc.cost.function")
        state = "draft" if key in seen else "approved"
        seen.add(key)
        if state == "draft":
            _logger.warning("Cost function %s: another one is approved for the same center and nature; left Proposed.", number)
        cr.execute(
            "UPDATE cmc_cost_function SET number = %s, state = %s, valid_from = DATE '1900-01-01' WHERE id = %s",
            (number, state, function_id),
        )
