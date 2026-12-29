from odoo import fields, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_quality_check import month_label
from odoo.addons.cmc_hr_timesheet.models.cmc_hours import format_hours


class CmcLabourTransfer(models.Model):
    _inherit = "cmc.labour.transfer"

    def _cmc_job_costs(self, warnings):
        result = super()._cmc_job_costs(warnings)
        company = self.company_id
        if company.cmc_labour_validated_only:
            # why sudo + active_test: same scope as the transfer itself
            Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
            for month, hours in Line._read_group(
                Line._cmc_job_hours_domain(company) & Domain("validated", "=", False)
                & Line._cmc_transfer_window_domain(self),
                ["date:month"], ["unit_amount:sum"],
            ):
                warnings.append(self.env._(
                    "%(hours)s hours of %(month)s not yet validated",
                    hours=format_hours(self.env, hours), month=month_label(self.env, fields.Date.to_date(month)),
                ))
        return result
