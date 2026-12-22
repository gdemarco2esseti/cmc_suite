from odoo import api, fields, models


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_stock_move_id = fields.Many2one(
        "stock.move", string="Stock Move", index="btree_not_null", ondelete="set null", copy=False,
        help="Stock move this consumption was booked from (or adopted for); the link prevents double imputation.",
    )
    cmc_stock_source = fields.Selection(
        selection=[("pick", "Pick"), ("delivery", "Delivery"), ("scrap", "Scrap"), ("inventory", "Inventory adjustment")],
        string="Stock Source", copy=False,
    )

    @api.model
    def _cmc_operational_link_fields(self):
        return (*super()._cmc_operational_link_fields(), "cmc_stock_move_id")
