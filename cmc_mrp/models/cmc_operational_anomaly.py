from odoo import fields, models


class CmcOperationalAnomaly(models.Model):
    _inherit = "cmc.operational.anomaly"

    kind = fields.Selection(
        selection_add=[("missing_workcenter_center", "Work center without cost center")],
        ondelete={"missing_workcenter_center": "cascade"},
    )
