from odoo import models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_end


class CmcControlPeriod(models.Model):
    _inherit = "cmc.control.period"

    def _cmc_period_blocking_checks(self):
        checks = super()._cmc_period_blocking_checks()
        if self.version_id:
            return checks
        # why sudo: a certified figure must not depend on who presses Close
        Line = self.env["account.analytic.line"].sudo()
        domain = (
            Domain(Line._cmc_cost_base_domain())
            & Domain("cmc_behavior", "=", False)
            & Domain("company_id", "=", self.company_id.id)
            & Domain("date", ">=", self.date)
            & Domain("date", "<=", month_end(self.date))
        )
        amount = abs(sum(total for (total,) in Line._read_group(domain, aggregates=["amount:sum"])))
        if self.company_id.currency_id.compare_amounts(amount, self.company_id.cmc_unclassified_threshold) > 0:
            checks.append({"name": self.env._("Unclassified"), "amount": amount})
        return checks
