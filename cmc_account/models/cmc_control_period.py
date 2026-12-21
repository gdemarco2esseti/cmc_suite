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
        Item = self.env["cmc.unclassified.item"].sudo()
        domain = (
            Domain("company_id", "=", self.company_id.id)
            & Domain("date", ">=", self.date)
            & Domain("date", "<=", month_end(self.date))
        )
        # DL-063: line by line the positive part of the net of its items: a negative item (a difference on a closed
        # month) corrects, it neither blocks the close nor offsets the items of other lines
        amount = sum(max(0.0, total) for _line, total in Item._read_group(domain, ["move_line_id"], ["amount:sum"]))
        if self.company_id.currency_id.compare_amounts(amount, self.company_id.cmc_unclassified_threshold) > 0:
            checks.append({"name": self.env._("Unclassified"), "amount": amount})
        return checks
