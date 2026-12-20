from odoo import fields, models


class CmcDirectCosting(models.Model):
    _inherit = "cmc.direct.costing"

    profit_run_id = fields.Many2one("cmc.profit.run", string="Profitability Run", ondelete="cascade", index="btree_not_null", copy=False)
