from odoo import SUPERUSER_ID, api

from odoo.addons.cmc_kpi_mrp.models.cmc_kpi import DESCRIPTIONS


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # M87: the FPY KPIs already loaded get the definition; one a customer described is left alone
    for code, text in DESCRIPTIONS.items():
        env["cmc.kpi"].with_context(active_test=False).search([("code", "=", code), ("description", "=", False)]).description = str(text)
