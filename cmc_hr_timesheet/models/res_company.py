from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_labour_rate_mode = fields.Selection(
        [("employee", "Employee cost"), ("center", "Center labour rate")],
        string="Labour Transfer Rate", required=True, default="employee",
        help="Employee cost: the hours are valued at the cost the timesheet froze when it was logged. "
        "Center labour rate: at the approved hourly rate of the employee's center in the month of the hours.",
    )
    cmc_labour_rate_base = fields.Selection(
        [("budget", "Budget"), ("actual", "Actual of the month")], string="Center Labour Rate Base", required=True, default="budget",
        help="Where the personnel cost of a proposed center labour rate comes from: the approved Budget version or the actual of the month.",
    )
    cmc_labour_project_scope = fields.Selection(
        [("marked", "Projects marked as jobs"), ("job_plan", "Projects on the jobs plan")], string="Projects Generating Direct Labour",
        required=True, default="marked",
        help="Marked: projects whose timesheet usage is Job. Jobs plan: projects whose analytic account is on the plan of the "
        "cost object type Job. Excluded projects are never read.",
    )
    cmc_hours_tolerance = fields.Float(
        string="Hours Tolerance (%)", default=0.0,
        help="Hours logged above the available ones by more than this percentage are reported as an anomaly.",
    )
