from odoo import api, models
from odoo.fields import Domain

from odoo.addons.cmc_account.models.account_analytic_line import CMC_GATE


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    def _check_can_write(self, vals):
        # why: timesheet_grid asks env.user, which under the CMC gate's sudo is
        # still the controller, so a validated timesheet would refuse a write
        # that only touches classification fields. Only the gate sets the sentinel.
        if self.env.context.get("cmc_classification_gate") is CMC_GATE:
            return
        # why: the system marks validated hours of a closed month whoever triggers it (reset of a transfer, task move)
        if self.env.su and vals.keys() == {"cmc_after_close_month"}:
            return
        return super()._check_can_write(vals)

    @api.model
    def _cmc_late_triggers(self):
        # why: validating or resetting hours of a closed month changes what its transfer would read
        return super()._cmc_late_triggers() | {"validated"}

    @api.model
    def _cmc_labour_timesheet_domain(self, company):
        domain = super()._cmc_labour_timesheet_domain(company)
        return domain & Domain("validated", "=", True) if company.cmc_labour_validated_only else domain
