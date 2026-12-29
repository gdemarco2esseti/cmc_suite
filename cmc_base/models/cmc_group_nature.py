from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .cmc_cost_analysis import ECONOMIC_CLASSES


class CmcGroupNature(models.Model):
    _name = "cmc.group.nature"
    _description = "Group Nature"
    _order = "code"

    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True, translate=True)
    cmc_economic_class = fields.Selection(selection=ECONOMIC_CLASSES, string="Economic Class", required=True)

    _code_uniq = models.Constraint("UNIQUE(code)", "The group nature code must be unique")

    @api.constrains("cmc_economic_class")
    def _check_cmc_economic_class(self):
        # sudo: natures of every company, not only those the user may read
        linked = self.env["cmc.cost.element"].sudo().search_fetch(
            [("cmc_group_nature_id", "in", self.ids)], ["cmc_group_nature_id", "cmc_economic_class"]
        )
        if any(n.cmc_economic_class and n.cmc_economic_class != n.cmc_group_nature_id.cmc_economic_class for n in linked):
            raise ValidationError(self.env._("The group nature must have the same economic class as the nature"))
