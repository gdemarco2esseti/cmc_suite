from datetime import datetime, time

from dateutil.relativedelta import relativedelta
from pytz import timezone

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_utils import month_start


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # not on hr.employee.public: the center of an employee is payroll-adjacent information
    cmc_center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center (labour)", check_company=True, index="btree_not_null",
        groups="cmc_base.group_cmc_user", tracking=True,
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
        help="The center relieved when the hours of this employee are transferred to the jobs.",
    )
    cmc_monthly_hours = fields.Float(
        string="Monthly available hours", groups="cmc_base.group_cmc_user", tracking=True,
        help="Leave empty to read the working calendar of the employee, public holidays deducted.",
    )

    def _cmc_available_hours(self, month):
        """{employee id: available hours of the month}; employees with neither an override nor a calendar are absent."""
        start = month_start(month)
        end = start + relativedelta(months=1)
        # why sudo: calendars are HR data and the figure must not depend on who runs the check; only hours leave
        employees = self.sudo()
        result = {employee.id: employee.cmc_monthly_hours for employee in employees if employee.cmc_monthly_hours > 0}
        rest = employees.filtered(lambda employee: employee.id not in result and employee.resource_calendar_id)
        for calendar, group in rest.grouped("resource_calendar_id").items():
            tz = timezone(calendar.tz or "UTC")
            # why the False key: public holidays only; personal time off is logged as timesheet hours and would count twice
            intervals = calendar._work_intervals_batch(
                tz.localize(datetime.combine(start, time.min)), tz.localize(datetime.combine(end, time.min))
            )[False]
            hours = sum((stop - begin).total_seconds() for begin, stop, _meta in intervals) / 3600.0
            result.update(dict.fromkeys(group.ids, hours))
        return result

    @api.model
    def _cmc_excess_hours(self, company, date_from, date_to):
        """[(employee, month, logged, available, excess)] of the employees beyond the available hours plus the tolerance."""
        Line = self.env["account.analytic.line"]
        # why sudo + active_test: the check must not depend on the timesheets the user sees nor on archived records
        rows = Line.sudo().with_context(active_test=False)._read_group(
            Line._cmc_read_timesheet_domain(company) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to),
            ["employee_id", "date:month"], ["unit_amount:sum"],
        )
        employees = self.sudo().browse({employee.id for employee, _month, _hours in rows})
        rows = [(employees.browse(employee.id).with_prefetch(employees._prefetch_ids), fields.Date.to_date(month), hours)
                for employee, month, hours in rows]
        available = {month: employees._cmc_available_hours(month) for month in {month for _employee, month, _hours in rows}}
        limit = 1 + company.cmc_hours_tolerance / 100.0
        return [
            (employee, month, hours, available[month][employee.id], hours - available[month][employee.id])
            for employee, month, hours in rows
            if employee.id in available[month] and float_compare(hours, available[month][employee.id] * limit, precision_digits=2) > 0
        ]
