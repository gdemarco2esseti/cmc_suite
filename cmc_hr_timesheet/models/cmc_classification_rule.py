from odoo import fields, models


class CmcClassificationRule(models.Model):
    _inherit = "cmc.classification.rule"

    rule_type = fields.Selection(selection_add=[("employee", "By employee center")], ondelete={"employee": "set default"})
