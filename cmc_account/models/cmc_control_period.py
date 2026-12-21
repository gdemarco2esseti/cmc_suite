from dateutil.relativedelta import relativedelta

from odoo import api, models


class CmcControlPeriod(models.Model):
    _inherit = "cmc.control.period"

    @api.model
    def _cmc_first_open_months(self, company):
        """{closed Actual month: its first open month} of `company` (DL-076): one query, the rest in memory."""
        # why sudo: the closed periods are CdG data, read for whoever reads the ledger
        closed = self.sudo().search_fetch(
            [("state", "=", "closed"), ("company_id", "=", company.id), ("version_id", "=", False)], ["date"], order="date desc",
        ).mapped("date")
        first_open = {}
        for month in closed:
            following = month + relativedelta(months=1)
            first_open[month] = first_open.get(following, following)
        return first_open

    def _cmc_before_close(self):
        super()._cmc_before_close()
        # after the gate: its own new rows would read as differences, and a refused close leaves no photograph
        self.env["cmc.gl.month.balance"]._cmc_take_photo(self)

    def action_reopen(self, reason):
        self._cmc_check_manager()
        actual = self.filtered(lambda p: p.state == "closed" and not p.version_id).sorted("date", reverse=True)
        for period in actual:
            self.env["cmc.gl.month.balance"]._cmc_release(period)
            super(CmcControlPeriod, period).action_reopen(reason)
        return super(CmcControlPeriod, self - actual).action_reopen(reason) if self - actual else True
