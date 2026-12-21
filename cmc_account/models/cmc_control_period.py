from dateutil.relativedelta import relativedelta

from odoo import api, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import formatLang

from odoo.addons.cmc_base.models.cmc_utils import month_end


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

    def action_close(self):
        # the photograph of each Actual month is taken one at a time, before its state changes: the next sees it closed
        self._cmc_check_manager()
        actual = self.filtered(lambda p: p.state == "open" and not p.version_id).sorted("date")
        for period in actual:
            # before the photograph: its own new rows would read as differences
            period._cmc_check_balanced()
            self.env["cmc.gl.month.balance"]._cmc_take_photo(period)
            super(CmcControlPeriod, period).action_close()
        return super(CmcControlPeriod, self - actual).action_close() if self - actual else True

    def _cmc_check_balanced(self):
        """RN-033 (DL-093): a difference of AC-15 never becomes history without somebody seeing it."""
        self.ensure_one()
        Line = self.env["account.move.line"]
        # why sudo: a certified figure must not depend on who presses Close
        company, last = self.company_id.sudo(), month_end(self.date)
        if company.currency_id.is_zero(Line.sudo()._cmc_classification_totals(company, self.date, last)["difference"]):
            return
        currency = company.currency_id
        listing = "; ".join(
            "%s: %s" % (account.code, formatLang(self.env, gap, currency_obj=currency))
            for account, gap in Line.sudo()._cmc_classification_gaps(company, self.date, last).items()
        )
        raise UserError(self.env._(
            "The period cannot be closed: the general ledger and its classification do not match (%(accounts)s). "
            "Reclassify the month or correct the analytic line.", accounts=listing,
        ))

    def action_reopen(self, reason):
        self._cmc_check_manager()
        actual = self.filtered(lambda p: p.state == "closed" and not p.version_id).sorted("date", reverse=True)
        for period in actual:
            self.env["cmc.gl.month.balance"]._cmc_release(period)
            super(CmcControlPeriod, period).action_reopen(reason)
        return super(CmcControlPeriod, self - actual).action_reopen(reason) if self - actual else True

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
