import logging

from odoo import SUPERUSER_ID, Command, api

_logger = logging.getLogger(__name__)

# groups are ADDED by a data file that is reloaded, never replaced: these records moved from the Analyst to Direction
RULES = (
    "cmc_base.cmc_responsibility_center_user_rule",
    "cmc_base.cmc_controllability_exception_user_rule",
    "cmc_base.cmc_responsibility_capital_user_rule",
    "cmc_base.cmc_center_cost_report_user_rule",
)
MENUS = (
    "cmc_base.menu_cmc_tab_recording",
    "cmc_base.menu_cmc_operations",
    "cmc_base.menu_cmc_tab_decision",
    "cmc_base.menu_cmc_tab_fin",
)


def migrate(cr, version):
    # DL-112/DL-119: the groups live in a noupdate block, so the new chain (user -> direction -> responsible) never
    # reaches the databases that already have them
    env = api.Environment(cr, SUPERUSER_ID, {})
    user = env.ref("cmc_base.group_cmc_user")
    direction = env.ref("cmc_base.group_cmc_direction")
    responsible = env.ref("cmc_base.group_cmc_responsible")
    user.write({"implied_ids": [Command.link(direction.id), Command.unlink(responsible.id)]})
    for xmlid in RULES:
        env.ref(xmlid).write({"groups": [Command.unlink(user.id)]})
    for xmlid in MENUS:
        env.ref(xmlid).write({"group_ids": [Command.unlink(user.id)]})
    _logger.info("Controlling User now implies Direction (and through it Responsible): %s", direction in user.implied_ids)
