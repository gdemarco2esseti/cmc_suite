from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_labour_rate_mode = fields.Selection(
        [("employee", "Employee cost"), ("center", "Center labour rate")],
        string="Labour Transfer Rate", required=True, default="employee",
        help="Employee cost: the hours are valued at the cost the timesheet froze when it was logged. "
        "Center labour rate: at the approved hourly rate of the employee's center in the month of the hours.",
    )
