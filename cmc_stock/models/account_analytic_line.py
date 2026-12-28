from odoo import api, fields, models
from odoo.fields import Domain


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

    # why the inverse of the core relation: a correction of a line core booked stays linked to its move
    cmc_core_move_ids = fields.Many2many(
        "stock.move", "account_analytic_line_stock_move_rel", "account_analytic_line_id", "stock_move_id",
        string="Core Stock Moves", copy=False, readonly=True, bypass_search_access=True,
    )

    def _cmc_difference_vals(self, amount, unit_amount):
        vals = super()._cmc_difference_vals(amount, unit_amount)
        # why: not copied by the ORM; without it row H of the statement misses the difference
        if self.cmc_stock_source:
            vals["cmc_stock_source"] = self.cmc_stock_source
        return vals

    @api.model
    def _cmc_perimeter_neutral_domain(self):
        # why: a consumption carries a job (DL-225), even on a job account that has no project
        return super()._cmc_perimeter_neutral_domain() & Domain("cmc_stock_source", "=", False)

    @api.depends("cmc_stock_source")
    def _compute_cmc_perimeter_neutral(self):
        super()._compute_cmc_perimeter_neutral()

    def _cmc_intragroup_lines(self):
        # why: the cost of a consumption was paid to an external supplier, whoever receives the goods (DL-225)
        return super()._cmc_intragroup_lines().filtered(lambda line: not line.cmc_stock_source)

    @api.depends("cmc_stock_source")
    def _compute_cmc_intragroup(self):
        super()._compute_cmc_intragroup()

    @api.model
    def _cmc_operational_link_fields(self):
        return (*super()._cmc_operational_link_fields(), "cmc_stock_move_id", "cmc_core_move_ids")
