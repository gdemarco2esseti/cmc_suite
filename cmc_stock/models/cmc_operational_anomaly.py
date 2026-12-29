from odoo import fields, models
from odoo.exceptions import UserError


class CmcOperationalAnomaly(models.Model):
    _inherit = "cmc.operational.anomaly"

    kind = fields.Selection(selection_add=[("not_valued", "Not valued")], ondelete={"not_valued": "cascade"})
    stock_move_id = fields.Many2one("stock.move", string="Stock Move", index="btree_not_null", ondelete="cascade")

    def action_book_again(self):
        """Book the consumption again once its cause is corrected: the anomaly is solved if a line now exists."""
        anomalies = self.filtered("stock_move_id")
        anomalies.stock_move_id._cmc_create_consumption_lines()
        # why sudo: the CdG user reads the lines of the bridge only through their reports
        booked = self.env["account.analytic.line"].sudo().search([
            ("cmc_stock_move_id", "in", anomalies.stock_move_id.ids), ("cmc_stock_source", "!=", False),
        ]).cmc_stock_move_id
        pending = anomalies.filtered(lambda anomaly: anomaly.stock_move_id not in booked)
        if pending:
            raise UserError(self.env._("Still not bookable, correct first: %s", "; ".join(pending.mapped("name"))))
        anomalies.write({"active": False})
