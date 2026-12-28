from dateutil.relativedelta import relativedelta

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.cmc_base.models.cmc_quality_check import money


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

    def _cmc_close_gate(self):
        # before the checks (AD-207): they read the month with its figurative costs; a generator error refuses the close
        # why sudo: the close is gated by its caller, the run reads and writes the whole company
        warnings = self.env["cmc.figurative.setting"].sudo()._cmc_generate(self.company_id, self.date)["warnings"]
        # DL-223: the warnings of the run stay on the period, with the checks not passed
        return "\n".join(filter(None, [super()._cmc_close_gate(), *warnings])) or False

    def action_cmc_generate_figurative(self):
        if not self.env.su and not (self.env.user.has_group("cmc_base.group_cmc_user") and self.company_id <= self.env.companies):
            raise AccessError(self.env._("You are not allowed to compute the figurative costs of this company."))
        if any(period.version_id for period in self):
            raise UserError(self.env._("Figurative costs are computed in the Actual only."))
        messages, warnings = [], []
        for period in self:
            # why sudo: the Analyst computes without write access to the settings, gated above
            result = self.env["cmc.figurative.setting"].sudo()._cmc_generate(period.company_id, period.date)
            total = -sum(result["lines"].mapped("amount"))
            messages.append(self.env._(
                "Figurative costs of %(period)s: %(total)s", period=period.name, total=money(self.env, period.company_id, total),
            ))
            warnings += result["warnings"]
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": " · ".join(messages + warnings), "type": "warning" if warnings else "success", "sticky": bool(warnings),
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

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
