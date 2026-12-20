from odoo import models


class CmcRateHolderMixin(models.AbstractModel):
    _inherit = "cmc.rate.holder.mixin"

    def _cmc_rate_holder_models(self):
        return super()._cmc_rate_holder_models() + [
            ("cmc.abc.activity", self.env._("Activity")),
            ("cmc.abc.resource", self.env._("Resource")),
        ]
