from odoo import fields, models

PROFIT_LAYERS = [("distribution", "Distribution"), ("service", "Customer service")]


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    cmc_profit_layer = fields.Selection(
        PROFIT_LAYERS, string="Profitability Layer",
        help="Layer of the customer statement this activity feeds; empty = customer service, and its cost is not checked.",
    )
