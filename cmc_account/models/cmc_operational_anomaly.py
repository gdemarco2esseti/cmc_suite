from odoo import fields, models


class CmcOperationalAnomaly(models.Model):
    """FS-0108 US-05: what the bridges of the operational sources could not book; archiving it means solved."""

    _name = "cmc.operational.anomaly"
    _description = "Operational Source Anomaly"
    _order = "date desc, id desc"

    company_id = fields.Many2one("res.company", required=True, index=True, default=lambda self: self.env.company)
    date = fields.Date(required=True, index=True)
    kind = fields.Selection(
        selection=[("zero_cost", "Zero cost"), ("missing_center", "Missing cost center")], required=True,
        help="The bridges that produce anomalies add their kind.",
    )
    name = fields.Char(string="Message", required=True)
    product_id = fields.Many2one("product.product")
    quantity = fields.Float()
    amount = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    res_model = fields.Char()
    res_id = fields.Many2oneReference(model_field="res_model")
    active = fields.Boolean(default=True)

    def action_open_source(self):
        """Open the document the anomaly comes from, so whoever is told about it can correct it."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self.res_model,
            "res_id": self.res_id,
            "view_mode": "form",
            "target": "current",
        }
