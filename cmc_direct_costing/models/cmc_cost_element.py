from odoo import fields, models

SPECIFICITY = [("object", "Object (level 1)"), ("level_2", "Level 2"), ("level_3", "Level 3"), ("common", "Common")]
SPECIFICITY_LEVEL = {"object": 1, "level_2": 2, "level_3": 3}


class CmcCostElement(models.Model):
    _inherit = "cmc.cost.element"

    cmc_variable_destination = fields.Selection(
        [("industrial", "Industrial"), ("commercial", "Commercial"), ("indirect", "Indirect")],
        string="Variable Destination", help="Row of the margin statement the variable cost goes to; empty reads as industrial.",
    )
    cmc_specificity = fields.Selection(
        SPECIFICITY, string="Fixed Cost Specificity", help="Lowest level of the object hierarchy a fixed cost can be traced to.",
    )
    cmc_indirect_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Indirect Variable Driver", check_company=True,
        help="Base that attributes an indirect variable cost to the products (e.g. machine hours).",
    )
