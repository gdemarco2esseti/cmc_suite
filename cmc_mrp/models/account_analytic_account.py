from odoo import models

from odoo.addons.cmc_base.models.cmc_control_period import CmcOperational


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    def _perform_analytic_distribution(self, distribution, amount, unit_amount, lines, obj, additive=False):
        # why also in cmc_stock: either bridge may be installed alone
        core = super()._perform_analytic_distribution
        if not CmcOperational.of(lines):
            return core(distribution, amount, unit_amount, lines, obj, additive=additive)
        return lines._cmc_settle_distribution(core, distribution, amount, unit_amount, obj, additive=additive)
