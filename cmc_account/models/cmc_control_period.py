from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_quality_check import money
from odoo.addons.cmc_base.models.cmc_utils import month_end

from .account_move_line import REVENUE_TYPES
from .cmc_coge_statement import XLSX_MIMETYPE


class CmcControlPeriod(models.Model):
    _inherit = "cmc.control.period"

    cmc_statement_attachment_ids = fields.Many2many(
        "ir.attachment", compute="_compute_cmc_statement_attachment_ids", string="Statements Kept at the Close",
    )

    @api.depends("state")
    def _compute_cmc_statement_attachment_ids(self):
        # no sudo: whoever reads the period reads its attachments
        files = self.env["ir.attachment"].search(
            [("res_model", "=", self._name), ("res_id", "in", self.ids), ("mimetype", "=", XLSX_MIMETYPE)], order="id desc",
        ).grouped("res_id")
        for period in self:
            period.cmc_statement_attachment_ids = files.get(period.id, False)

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

    def _cmc_review_model(self):
        """AC-12: also ask for a review when the products first sold after the last one weigh beyond the threshold."""
        super()._cmc_review_model()
        company = self.company_id
        headcount = self.env.ref("cmc_base.cmc_driver_headcount", raise_if_not_found=False)
        review = company.cmc_model_review_date
        if not (review and headcount):
            return
        Line = self.env["account.move.line"]
        Items = Line._cmc_reader_scope(company)
        revenue = Domain("account_id.account_type", "in", REVENUE_TYPES)
        sold = {
            product: -balance for product, balance in Items._read_group(
                Line._cmc_posted_domain(company, self.date, month_end(self.date)) & revenue & Domain("product_id", "!=", False),
                ["product_id"], ["balance:sum"],
            )
        }
        total = sum(sold.values())
        if company.currency_id.compare_amounts(total, 0.0) <= 0:
            return
        old = {
            product for product, in Items._read_group(
                Line._cmc_posted_domain(company, False, review) & revenue
                & Domain("product_id", "in", [product.id for product in sold]), ["product_id"],
            )
        }
        share = sum(amount for product, amount in sold.items() if product not in old) / total * 100
        if float_compare(share, company.cmc_new_product_threshold, precision_digits=2) <= 0:
            return
        headcount._cmc_schedule_reminders([(headcount, self.env.user, self.env._(
            "Review the model: new products are %s%% of the revenues since the last review", round(share),
        ), fields.Date.context_today(self))])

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

    def action_close(self):
        closing = self.filtered(lambda p: p.state == "open" and not p.version_id)
        result = super().action_close()
        # after the state is closed: the statement reads the photograph of the month
        closing._cmc_keep_statement()
        return result

    def _cmc_keep_statement(self):
        """FS-0110 §8.3: the statement of the month stays on the period as it was at the close."""
        for period in self:
            statement = self.env["cmc.coge.statement"].create({
                "company_id": period.company_id.id, "date_from": period.date, "date_to": month_end(period.date),
            })
            statement._cmc_compute_lines()
            # why the time of the close: a month closed twice keeps two files with two names
            closed_on = fields.Datetime.context_timestamp(period, period.closed_on)
            statement._cmc_attach_xlsx("%s (%s).xlsx" % (statement._cmc_file_stem(), closed_on.strftime("%Y-%m-%d %H.%M")), period)
        # why: the new file is not a dependency the ORM sees
        self.invalidate_recordset(["cmc_statement_attachment_ids"])

    def action_reopen(self, reason):
        self._cmc_check_manager()
        actual = self.filtered(lambda p: p.state == "closed" and not p.version_id).sorted("date", reverse=True)
        for period in actual:
            self.env["cmc.gl.month.balance"]._cmc_release(period)
            super(CmcControlPeriod, period).action_reopen(reason)
        return super(CmcControlPeriod, self - actual).action_reopen(reason) if self - actual else True
