from odoo import api, models

# what the core valuation of a move reacts to (stock_account/models/stock_move_line.py)
VALUATION_FIELDS = {"quantity", "location_id", "location_dest_id", "owner_id", "quant_id", "lot_id", "move_id"}


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.move_id._cmc_realign_materials()
        return lines

    def write(self, vals):
        # why after super(): the core valuation has already changed the value of the move
        res = super().write(vals)
        if VALUATION_FIELDS & vals.keys():
            self.move_id._cmc_realign_materials()
        return res

    def unlink(self):
        moves = self.move_id
        res = super().unlink()
        moves._cmc_realign_materials()
        return res
