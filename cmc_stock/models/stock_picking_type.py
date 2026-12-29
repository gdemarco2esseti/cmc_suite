from odoo import api, fields, models
from odoo.exceptions import ValidationError


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    cmc_center_pick = fields.Boolean(
        string="Internal Pick for Center", help="The validation asks for the destination cost center (or the job).",
    )

    @api.constrains("cmc_center_pick", "default_location_dest_id")
    def _check_cmc_center_pick(self):
        for picking_type in self.filtered("cmc_center_pick"):
            destination = picking_type.default_location_dest_id
            # why: the bridge books only what the stock valuation sees leaving; a valued destination books nothing
            if not destination or destination._should_be_valued():
                raise ValidationError(self.env._(
                    "The type %s picks for a cost center: its default destination must be a location that is not valued "
                    "(not internal), or the consumption would not be booked.", picking_type.display_name,
                ))
