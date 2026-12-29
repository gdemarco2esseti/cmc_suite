from odoo import api, fields, models
from odoo.exceptions import ValidationError

LEVEL_FIELDS = ("level_1_type_id", "level_2_type_id", "level_3_type_id")
LEVEL_DOMAIN = "[('company_id', 'parent_of', company_id)]"


class CmcMarginScheme(models.Model):
    _name = "cmc.margin.scheme"
    _description = "Margin Statement Scheme"
    _order = "company_id, scheme_type, id"

    name = fields.Char(required=True, translate=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True, ondelete="cascade")
    active = fields.Boolean(default=True)
    scheme_type = fields.Selection([("simple", "Simple"), ("evolved", "Evolved")], required=True, default="evolved")
    level_1_type_id = fields.Many2one("cmc.cost.object.type", string="Level 1", domain=LEVEL_DOMAIN, ondelete="restrict")
    level_2_type_id = fields.Many2one("cmc.cost.object.type", string="Level 2", domain=LEVEL_DOMAIN, ondelete="restrict")
    level_3_type_id = fields.Many2one("cmc.cost.object.type", string="Level 3", domain=LEVEL_DOMAIN, ondelete="restrict")

    @api.constrains("scheme_type", *LEVEL_FIELDS)
    def _check_levels(self):
        for scheme in self.filtered(lambda scheme: scheme.scheme_type == "evolved"):
            levels = [scheme[fname] for fname in LEVEL_FIELDS]
            filled = [level.id for level in levels if level]
            if not levels[0]:
                raise ValidationError(self.env._("An evolved scheme needs the first level."))
            if not levels[1] and levels[2]:
                raise ValidationError(self.env._("Fill the levels in order: level 3 needs level 2."))
            if len(set(filled)) != len(filled):
                raise ValidationError(self.env._("Each level of a scheme is a different cost object type."))

    def _cmc_level_types(self):
        """The cost object types of the levels, level 1 first; a simple scheme has none."""
        self.ensure_one()
        if self.scheme_type != "evolved":
            return []
        return [self[fname] for fname in LEVEL_FIELDS if self[fname]]
