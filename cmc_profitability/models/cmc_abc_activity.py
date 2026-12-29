from odoo import api, fields, models
from odoo.exceptions import ValidationError

# the layers of the customer statement; the activity may also sit on the product or on the channel
PROFIT_LAYERS = [("distribution", "Distribution"), ("service", "Customer service")]
ACTIVITY_LAYERS = [("product", "Product"), PROFIT_LAYERS[0], ("channel", "Channel"), PROFIT_LAYERS[1]]


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    cmc_profit_layer = fields.Selection(
        ACTIVITY_LAYERS, string="Profitability Layer",
        help="Layer of the customer statement this activity feeds; empty = customer service, and its cost is not checked.",
    )

    def _cmc_is_structure(self):
        self.ensure_one()
        return self.cost_level == "facility" or self.is_sustaining

    def _cmc_company_level_message(self):
        return self.env._("Structure and unused capacity stay at company level.")

    # outside a model version the save goes through and Compute of the ABC statement refuses it (DL-366)
    @api.constrains("cmc_profit_layer", "cost_level", "is_sustaining", "model_id")
    def _check_profit_layer(self):
        for activity in self.filtered(lambda a: a.model_id and a.cmc_profit_layer):
            if activity._cmc_is_structure():
                raise ValidationError(activity._cmc_company_level_message())
