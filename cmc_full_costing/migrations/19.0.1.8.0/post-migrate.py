import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# bridge: its other dependency
BRIDGES = {
    "cmc_full_costing_mrp": "cmc_mrp", "cmc_full_costing_stock": "stock_account", "cmc_full_costing_sale": "sale",
    "cmc_full_costing_decision": "cmc_direct_costing",
}


def migrate(cr, version):
    """RN-144: auto_install acts only while a dependency is being installed; an update of CMC marks the bridges left out."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    modules = {module.name: module for module in env["ir.module.module"].search([("name", "in", [*BRIDGES, *BRIDGES.values()])])}
    missing = env["ir.module.module"].browse()
    for bridge, dependency in BRIDGES.items():
        if (bridge in modules and dependency in modules and modules[bridge].state == "uninstalled"
                and modules[dependency].state in ("installed", "to upgrade")):
            missing |= modules[bridge]
    if missing:
        _logger.info("Installing the CMC bridges left out: %s", ", ".join(missing.mapped("name")))
        # the loop of load_modules installs them in this same run
        missing.button_install()
