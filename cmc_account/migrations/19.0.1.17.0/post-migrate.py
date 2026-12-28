import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# bridge: its other dependency
BRIDGES = {"cmc_sale": "sale", "cmc_account_asset": "account_asset"}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # DL-220: the revenue lines distributed before the routing get their dimensions; a line that has them is left alone
    env["account.move.line"]._cmc_fill_revenue_dims()
    # RN-138: the constraint does not run on what is already saved
    for company in env["res.company"].search([("cmc_revenue_routing", "=", True)]):
        center = company.cmc_revenue_center_id
        if not (center.cmc_center_type or center.cmc_is_period):
            _logger.warning("Company %s routes the revenues to %s, which is not a cost center: every Responsible reads them.",
                            company.name, center.display_name)
    for setting in env["cmc.figurative.setting"].with_context(active_test=False).search([]):
        if not (setting.center_id.cmc_center_type or setting.center_id.cmc_is_period):
            _logger.warning("The figurative cost %s is on %s, which is not a cost center: every Responsible reads it.",
                            setting.display_name, setting.center_id.display_name)
    _install_bridges(env)


def _install_bridges(env):
    """RN-144: auto_install acts only while a dependency is being installed; an update of CMC marks the bridges left out."""
    Module = env["ir.module.module"]
    modules = {module.name: module for module in Module.search([("name", "in", [*BRIDGES, *BRIDGES.values()])])}
    missing = Module.browse()
    for bridge, dependency in BRIDGES.items():
        if (bridge in modules and dependency in modules and modules[bridge].state == "uninstalled"
                and modules[dependency].state in ("installed", "to upgrade")):
            missing |= modules[bridge]
    if missing:
        _logger.info("Installing the CMC bridges left out: %s", ", ".join(missing.mapped("name")))
        # the loop of load_modules installs them in this same run
        missing.button_install()
