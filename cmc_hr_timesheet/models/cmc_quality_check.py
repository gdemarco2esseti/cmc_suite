from odoo import api, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_end


class CmcQualityCheck(models.Model):
    _inherit = "cmc.quality.check"

    @api.model
    def _cmc_qc_definitions(self):
        _ = self.env._
        return {
            **super()._cmc_qc_definitions(),
            "QC-09": {"name": _("Timesheet hours at zero cost"), "severity": "warning", "locked": False, "sequence": 90},
        }

    @api.model
    def _cmc_qc_09(self, period):
        domain = (
            Domain("company_id", "=", period.company_id.id) & Domain("date", ">=", period.date) & Domain("date", "<=", month_end(period.date))
            & Domain("project_id", "!=", False) & Domain("employee_id", "!=", False) & Domain("amount", "=", 0.0)
        )
        ((count, hours),) = self.env["account.analytic.line"]._read_group(domain, [], ["__count", "unit_amount:sum"])
        message = self.env._("%(count)s timesheet line(s) at zero cost: %(hours)s hours", count=count, hours=hours or 0.0)
        return {"amount": hours or 0.0, "count": count, "message": message, "res_model": "account.analytic.line", "domain": domain}
