from odoo import api, models
from odoo.exceptions import ValidationError


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    # why the typology fields too: the two roles are computed from them, a constraint fires on the written fields only
    @api.constrains("cmc_center_type", "cmc_is_period", "cmc_center_typology", "cmc_center_level", "cmc_cost_destination")
    def _check_cmc_center_in_use(self):
        """RN-138: without the role, the lines posted on the account would be visible to every Responsible (DL-225)."""
        generic = self.filtered(lambda account: not (account.cmc_center_type or account.cmc_is_period))
        if not generic:
            return
        # why sudo: the setting may belong to a company the user does not have
        used = self.env["res.company"].sudo().search([("cmc_revenue_center_id", "in", generic.ids)]).cmc_revenue_center_id
        # why archived too: their lines stay on the center, and the setting can be restored (RN-139)
        used |= self.env["cmc.figurative.setting"].sudo().with_context(active_test=False).search([("center_id", "in", generic.ids)]).center_id
        if used:
            raise ValidationError(self.env._(
                "The center %s receives the routed revenues or the figurative costs: it must stay a cost center.", used[0].display_name,
            ))
