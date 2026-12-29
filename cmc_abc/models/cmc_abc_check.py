from odoo import fields, models


class CmcAbcCheck(models.Model):
    _name = "cmc.abc.check"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Run Check"
    _order = "run_id, id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    code = fields.Char(required=True)
    label = fields.Char(required=True)
    expected = fields.Monetary()
    actual = fields.Monetary()
    difference = fields.Monetary()
    status = fields.Selection([("ok", "OK"), ("warning", "Warning"), ("error", "Error")], required=True, default="ok")
