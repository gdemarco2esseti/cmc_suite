from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_closed_period_count = fields.Integer(
        readonly=True, copy=False, help="Closed control periods of the company: lets the period guards skip the lookup when it is 0.",
    )
    cmc_measure_carry_forward = fields.Boolean(
        string="Carry Measures Forward", help="Propose the manual measures of the previous month when nobody typed them.",
    )
    cmc_measure_due_workday = fields.Integer(
        string="Measures Due Working Day", default=5, help="Working day (Mon-Fri) of the following month by which the manual measures are confirmed.",
    )
    cmc_practical_capacity_percent = fields.Float(
        string="Practical Capacity %", default=80.0, help="Share of the theoretical capacity proposed as practical (Turney uses 75).",
    )
    cmc_peak_months = fields.Integer(string="Peak Months", default=12, help="Months before the period read to find the peak month.")
    cmc_figurative_in_responsibility = fields.Boolean(
        string="Figurative Costs in Responsibility Reports", help="Show the figurative costs in the responsibility reports.",
    )
    cmc_model_review_date = fields.Date(string="Last Model Review")
    cmc_model_review_threshold = fields.Float(
        string="Review Threshold %", default=10.0, help="Change of the headcount of a center, since the last review, that asks for a review of the model.",
    )
    cmc_cost_function_min_months = fields.Integer(
        string="Cost Function Minimum Months", default=6, help="Months with cost and measure needed to estimate a cost function.",
    )
    cmc_cost_function_r2_threshold = fields.Float(
        string="Cost Function R2 Threshold", default=0.70, help="Below it an estimated cost function is proposed with a warning.",
    )

    cmc_perimeter_subcenters = fields.Boolean(
        string="Managers See Sub-centers", default=True,
        help="The manager of a cost center also sees its sub-centers.",
    )

    cmc_closing_method = fields.Selection(
        selection=[("direct", "Direct"), ("step_down", "Step-down"), ("reciprocal", "Reciprocal")], string="Closing Method",
        required=True, default="step_down", help="Method proposed on a new closing run.",
    )
    cmc_closing_tolerance = fields.Float(
        string="Closing Tolerance", default=0.01, digits=(16, 2), help="Difference between the input cost and the allocated cost a closing accepts.",
    )
    cmc_group_natures = fields.Boolean(
        string="Group Natures", help="Every nature of the company must be linked to a group nature shared by the companies.",
    )

    def write(self, vals):
        res = super().write(vals)
        if "cmc_perimeter_subcenters" in vals:
            self.env["res.users"]._cmc_perimeter_reset()
        return res
