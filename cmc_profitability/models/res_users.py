from collections import defaultdict

from odoo import api, fields, models

# {field of res.users: field of cmc.responsibility.center}
PROFIT_PERIMETER = {
    "cmc_perimeter_channel_ids": "profit_channel_ids",
    "cmc_perimeter_country_ids": "profit_country_ids",
    "cmc_perimeter_state_ids": "profit_state_ids",
    "cmc_perimeter_salesperson_ids": "profit_salesperson_ids",
}


class ResUsers(models.Model):
    _inherit = "res.users"

    cmc_perimeter_channel_ids = fields.Many2many(
        "cmc.attribute.value", string="Channel Perimeter", compute="_compute_cmc_profit_perimeter", compute_sudo=True,
    )
    cmc_perimeter_country_ids = fields.Many2many(
        "res.country", string="Country Perimeter", compute="_compute_cmc_profit_perimeter", compute_sudo=True,
    )
    cmc_perimeter_state_ids = fields.Many2many(
        "res.country.state", string="State Perimeter", compute="_compute_cmc_profit_perimeter", compute_sudo=True,
    )
    cmc_perimeter_salesperson_ids = fields.Many2many(
        "res.users", "cmc_user_perimeter_agent_rel", "user_id", "agent_id", string="Agent Perimeter",
        compute="_compute_cmc_profit_perimeter", compute_sudo=True,
    )

    # why no depends: as cmc_perimeter_center_ids, the writers call _cmc_perimeter_reset()
    @api.depends()
    def _compute_cmc_profit_perimeter(self):
        responsibilities = self.env["cmc.responsibility.center"].search([("owner_id", "in", self.ids), ("active", "=", True)])
        own = defaultdict(lambda: self.env["cmc.responsibility.center"])
        for responsibility in responsibilities:
            own[responsibility.owner_id.id] |= responsibility
        for user in self:
            for fname, source in PROFIT_PERIMETER.items():
                user[fname] = own[user.id][source]
