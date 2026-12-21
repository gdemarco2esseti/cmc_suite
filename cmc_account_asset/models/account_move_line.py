from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _cmc_queue_before_rules(self):
        # DL-098/RN-035: decided on the line as it was posted, never on the asset of today (that would decide the past again)
        if self.move_id.asset_id:
            return "asset_without_center", self.move_id.asset_id.name
        return super()._cmc_queue_before_rules()
