from odoo import api, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    cmc_center_id = fields.Many2one(
        "account.analytic.account", string="Destination Cost Center", check_company=True, index="btree_not_null",
        domain="[('cmc_center_type', '!=', False)]", help="Cost center that bears the cost of what is picked.",
    )
    cmc_job_id = fields.Many2one(
        "account.analytic.account", string="Job", check_company=True, index="btree_not_null",
        help="Job (analytic account) that bears the cost of what is picked, instead of a cost center.",
    )

    @api.constrains("company_id", "cmc_center_id", "cmc_job_id")
    def _check_cmc_company(self):
        # why explicit: stock.picking has no _check_company_auto, so check_company alone is inert
        self._check_company(["cmc_center_id", "cmc_job_id"])

    def button_validate(self):
        if self.filtered(lambda picking: picking.picking_type_id.cmc_center_pick and not (picking.cmc_center_id or picking.cmc_job_id)):
            raise UserError(self.env._("Indicate the destination cost center of the internal pick"))
        return super().button_validate()
