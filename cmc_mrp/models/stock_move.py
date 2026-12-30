from odoo import api, fields, models

from odoo.addons.cmc_base.models.cmc_control_period import CmcOperational
from odoo.addons.cmc_base.models.cmc_utils import company_day


class StockMove(models.Model):
    _inherit = "stock.move"

    # The relation is 1:N move -> lines, so it is stored as a Many2one on the
    # analytic line (cmc_mrp_move_id) and set inside the create vals: no extra
    # write per move, no reliance on create() returning records in vals order,
    # and the idempotency guard becomes one indexed lookup.
    cmc_mrp_analytic_line_ids = fields.One2many(
        "account.analytic.line",
        "cmc_mrp_move_id",
        string="CMC Material Cost Lines",
        help="Management-control material cost lines posted from this "
        "consumption move; used to avoid double imputation.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        # a component added to a done order is born done
        moves._cmc_realign_materials()
        return moves

    def _inverse_picked(self):
        super()._inverse_picked()
        self._cmc_realign_materials()

    def _create_analytic_move(self):
        # why also in cmc_stock: either bridge may be installed alone
        return super(StockMove, CmcOperational.on(self))._create_analytic_move()

    def _prepare_analytic_line_values(self, account_field_values, amount, unit_amount):
        vals = super()._prepare_analytic_line_values(account_field_values, amount, unit_amount)
        if self.raw_material_production_id or self.unbuild_id:
            # why: as for the lines of the work orders (DL-546)
            vals["date"] = company_day(self.company_id)
        return vals

    def _cmc_realign_materials(self):
        """The material cost of a done order follows the value of its moves."""
        # why sudo: the orders are read for the system lines, whoever corrects the move
        done = self.sudo().browse(self.ids).filtered(lambda move: move.state == "done")
        productions = done.raw_material_production_id | done.unbuild_id.mo_id
        productions.filtered(lambda production: production.state == "done")._cmc_create_material_lines()
