from odoo import api, fields, models


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    # restrict: a deleted team would empty the channel of the closed months too; a team no longer in use is archived
    cmc_team_id = fields.Many2one("crm.team", string="Sales Channel", index="btree_not_null", readonly=True, ondelete="restrict")

    @api.model
    def _cmc_revenue_read_fields(self):
        return {**super()._cmc_revenue_read_fields(), "sales_team": "cmc_team_id"}
