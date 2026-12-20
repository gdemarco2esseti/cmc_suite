from odoo import fields, models


class CmcDataCheckWizard(models.TransientModel):
    _inherit = "cmc.data.check.wizard"

    def _cmc_check_lines(self):
        return super()._cmc_check_lines() + self._cmc_zero_cost_hours_lines()

    def _cmc_zero_cost_hours_lines(self):
        Line = self.env["account.analytic.line"]
        # why sudo: the controller audits hours of every employee, whatever the timesheet rules show
        groups = Line.sudo()._read_group(
            [
                ("company_id", "=", self.company_id.id),
                ("date", ">=", self.date_from), ("date", "<=", self.date_to),
                ("project_id", "!=", False), ("employee_id", "!=", False),
                ("unit_amount", ">", 0), ("amount", "=", 0),
                ("cmc_center_id", "!=", False),  # RN-003: the stored center of the line
            ],
            ["cmc_center_id"],
            ["unit_amount:sum"],
        )
        hours_by_center = dict(groups)
        return [
            {
                "check_type": "zero_cost_hours", "center_id": center.id, "value_current": hours, "warning": True,
                "message": self.env._("Timesheet hours with a zero cost: set the hourly cost of the employee."),
            }
            for center, hours in hours_by_center.items()
        ]


class CmcDataCheckWizardLine(models.TransientModel):
    _inherit = "cmc.data.check.wizard.line"

    check_type = fields.Selection(selection_add=[("zero_cost_hours", "Zero-cost hours")], ondelete={"zero_cost_hours": "cascade"})
