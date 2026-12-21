from odoo import SUPERUSER_ID, Command, api

# why: a reloaded data file ADDS groups, never replaces them: the rules moved from the Analyst to Direction (lot D1)
RULES = (
    "cmc_kpi.cmc_kpi_user_rule",
    "cmc_kpi.cmc_kpi_value_user_rule",
)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    user = env.ref("cmc_base.group_cmc_user")
    for xmlid in RULES:
        env.ref(xmlid).write({"groups": [Command.unlink(user.id)]})
