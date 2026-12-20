from odoo import api, models


class CmcMeasureQuantity(models.Model):
    _inherit = "cmc.measure.quantity"

    @api.model
    def _cmc_feeder_profiles(self):
        # hours of every timesheet (job and internal) per center of the employee and project (RF-INT-012)
        return super()._cmc_feeder_profiles() + [{
            "key": "timesheet_hours",
            "model": "account.analytic.line",
            "domain": [("project_id", "!=", False), ("employee_id", "!=", False)],
            "date_field": "date",
            "quantity": "unit_amount",
            "driver": "cmc_hr_timesheet.cmc_measure_timesheet_hours",
            "center_field": "employee_id.cmc_center_id",
            "object_field": "project_id",
            "object_type": "project",
        }]
