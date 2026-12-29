from odoo import fields, models

from .res_users import PROFIT_PERIMETER


class CmcResponsibilityCenter(models.Model):
    _inherit = "cmc.responsibility.center"

    profit_channel_ids = fields.Many2many(
        "cmc.attribute.value", "cmc_responsibility_profit_channel_rel", "responsibility_id", "value_id",
        string="Channels Followed", domain="[('attribute_id.code', '=', 'CHANNEL')]",
    )
    profit_country_ids = fields.Many2many(
        "res.country", "cmc_responsibility_profit_country_rel", "responsibility_id", "country_id", string="Countries Followed",
    )
    profit_state_ids = fields.Many2many(
        "res.country.state", "cmc_responsibility_profit_state_rel", "responsibility_id", "state_id", string="States Followed",
    )
    profit_salesperson_ids = fields.Many2many(
        "res.users", "cmc_responsibility_profit_agent_rel", "responsibility_id", "user_id", string="Agents Followed",
    )

    def write(self, vals):
        res = super().write(vals)
        if set(PROFIT_PERIMETER.values()) & vals.keys():
            self.env["res.users"]._cmc_perimeter_reset()
        return res
