from odoo import fields, models


class CmcCostingPool(models.Model):
    _name = "cmc.costing.pool"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Cost pool split of a final center"
    _order = "run_id, center_id, driver_id"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.costing.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    center_id = fields.Many2one(
        "account.analytic.account",
        string="Final Center",
        required=True,
        ondelete="restrict",
        check_company=True,
        domain="[('cmc_center_type', '=', 'final')]",
    )
    driver_id = fields.Many2one("cmc.cost.driver", required=True, ondelete="restrict", check_company=True)
    share = fields.Float(
        help="Relative weight of the pool inside its center, normalised over the pools of the center "
        "(percentages work, any positive weights do). Applies alike to fixed and variable cost. "
        "Zero: the driver is tracked and gets no cost.",
    )

    _uniq = models.Constraint("UNIQUE(run_id, center_id, driver_id)", "One cost pool per center and driver in a run.")
    _share_positive = models.Constraint("CHECK(share >= 0)", "The share of a cost pool cannot be negative.")
