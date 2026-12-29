from odoo import api, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_quality_check import money, month_label
from odoo.addons.cmc_base.models.cmc_utils import month_end

from .account_move_line import REVENUE_TYPES


class CmcQualityCheck(models.Model):
    _inherit = "cmc.quality.check"

    @api.model
    def _cmc_qc_definitions(self):
        _ = self.env._
        return {
            **super()._cmc_qc_definitions(),
            "QC-01": {"name": _("Classification matches the general ledger"), "severity": "blocking", "locked": True, "sequence": 10},
            "QC-02": {"name": _("Unclassified queue within the threshold"), "severity": "blocking", "locked": False, "sequence": 20},
            "QC-03": {"name": _("Exclusions to approve"), "severity": "blocking", "locked": False, "sequence": 30},
            "QC-04": {
                "name": _("Difference between purchases + inventory change and consumptions"), "severity": "warning",
                "locked": False, "sequence": 40, "tolerance": 1.0, "tolerance_type": "percent",
            },
            "QC-05": {"name": _("Labour and processing transfers sum to zero"), "severity": "blocking", "locked": True, "sequence": 50},
            "QC-06": {"name": _("Analytic revenues match the general ledger"), "severity": "blocking", "locked": False, "sequence": 60},
            "QC-07": {"name": _("Forced lines without nature"), "severity": "warning", "locked": False, "sequence": 70},
            "QC-10": {"name": _("Anomalies of the operational sources"), "severity": "warning", "locked": False, "sequence": 100},
            "QC-14": {"name": _("Figurative costs active but not computed"), "severity": "warning", "locked": False, "sequence": 140},
            "QC-15": {"name": _("Draft documents in the period"), "severity": "warning", "locked": False, "sequence": 150},
            "QC-16": {"name": _("Revenue without product"), "severity": "warning", "locked": False, "sequence": 160},
        }

    @api.model
    def _cmc_qc_14(self, period):
        month = month_label(self.env, period.date)
        settings = self.env["cmc.figurative.setting"].sudo()._cmc_valid_settings(period.company_id, period.date)
        if not settings:
            return {"applicable": False, "message": self.env._("No figurative cost is active in %(month)s", month=month)}
        computed = self.env["account.analytic.line"].sudo()._read_group(
            Domain("cmc_figurative_setting_id", "in", settings.ids) & Domain("company_id", "=", period.company_id.id)
            & Domain("date", ">=", period.date) & Domain("date", "<=", month_end(period.date)),
            ["cmc_figurative_setting_id"],
        )
        missing = set(settings.ids) - {setting.id for setting, in computed}
        message = self.env._(
            "%(count)s active figurative cost(s) not computed for %(month)s", count=len(missing), month=month,
        ) if missing else False
        return {
            "failed": bool(missing), "count": len(missing), "message": message,
            "res_model": "cmc.figurative.setting", "domain": Domain("id", "in", sorted(missing)),
        }

    @api.model
    def _cmc_qc_01(self, period):
        company, last = period.company_id, month_end(period.date)
        Line = self.env["account.move.line"]
        difference = Line._cmc_classification_totals(company, period.date, last)["difference"]
        if company.currency_id.is_zero(difference):
            return {"amount": 0.0}
        gaps = Line._cmc_classification_gaps(company, period.date, last)
        message = self.env._(
            "The classification of %(month)s does not match the general ledger: difference %(amount)s (%(accounts)s)",
            month=month_label(self.env, period.date), amount=money(self.env, company, difference),
            accounts=", ".join(account.code for account in gaps),
        )
        domain = Line._cmc_posted_domain(company, period.date, last) & Domain("account_id", "in", [account.id for account in gaps])
        return {"amount": difference, "message": message, "res_model": "account.move.line", "domain": domain}

    @api.model
    def _cmc_qc_02(self, period):
        # DL-063: line by line the positive part of the net of its items: a negative item (a difference on a closed
        # month) corrects, it neither blocks the close nor offsets the items of other lines
        company = period.company_id
        domain = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", period.date) & Domain("date", "<=", month_end(period.date))
            & Domain("active", "=", True)
        )
        rows = self.env["cmc.unclassified.item"]._read_group(domain, ["move_line_id"], ["amount:sum"])
        amount = sum(max(0.0, total) for _line, total in rows)
        # DL-105: the threshold is the one of the company, the tolerance of the check is not used
        failed = company.currency_id.compare_amounts(amount, company.cmc_unclassified_threshold) > 0
        message = self.env._(
            "Unclassified costs of %(month)s: %(amount)s in the queue, over the threshold of %(threshold)s",
            month=month_label(self.env, period.date), amount=money(self.env, company, amount),
            threshold=money(self.env, company, company.cmc_unclassified_threshold),
        ) if failed else False
        return {
            "failed": failed, "amount": amount, "count": len(rows), "message": message,
            "res_model": "cmc.unclassified.item", "domain": domain,
        }

    @api.model
    def _cmc_qc_03(self, period):
        company = period.company_id
        pending = [row for row in self.env["account.move.line"]._cmc_completeness(company, period.date, month_end(period.date)) if row["status"] == "to_approve"]
        amount = sum(row["amount"] for row in pending)
        domain = (
            Domain("company_id", "=", company.id) & Domain("outcome", "=", "excluded") & Domain("approved", "=", False)
            & Domain("state", "=", "confirmed") & Domain("account_id", "in", [row["account_id"] for row in pending])
        )
        message = self.env._(
            "%(count)s excluded account(s) not approved with %(amount)s in %(month)s",
            count=len(pending), amount=money(self.env, company, amount), month=month_label(self.env, period.date),
        ) if pending else False
        return {"amount": amount, "count": len(pending), "message": message, "res_model": "cmc.account.mapping", "domain": domain}

    @api.model
    def _cmc_qc_04(self, period):
        company = period.company_id
        gap = self.env["cmc.coge.statement"]._cmc_consumption_gap(company, period.date, month_end(period.date))
        difference = gap["I"]
        if company.currency_id.is_zero(difference):
            return {"amount": 0.0}
        amount = money(self.env, company, abs(difference))
        if difference < 0:
            message = self.env._("Stock consumptions higher than purchases + inventory change by %(amount)s", amount=amount)
        else:
            message = self.env._(
                "Difference of %(amount)s between purchases + inventory change and consumptions: is the inventory change of the month posted?",
                amount=amount,
            )
        # the tolerance is a percent of the consumptions (row H); the message stays also when it passes
        return {"amount": difference, "base": gap["H"], "message": message}

    @api.model
    def _cmc_qc_05(self, period):
        # AD-203: the legs of every bridge, through the one transfer predicate
        company = period.company_id
        domain = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", period.date) & Domain("date", "<=", month_end(period.date))
            & Domain(self.env["account.analytic.line"]._cmc_transfer_leg_domain())
        )
        ((total,),) = self.env["account.analytic.line"]._read_group(domain, [], ["amount:sum"])
        amount = company.currency_id.round(-(total or 0.0))
        month = month_label(self.env, period.date)
        if company.currency_id.is_zero(amount):
            message = self.env._("The internal transfers of %(month)s sum to zero", month=month)
        else:
            message = self.env._(
                "The internal transfers of %(month)s do not sum to zero: %(amount)s", month=month, amount=money(self.env, company, amount),
            )
        return {"amount": amount, "message": message, "res_model": "account.analytic.line", "domain": domain}

    @api.model
    def _cmc_qc_06(self, period):
        company, last = period.company_id, month_end(period.date)
        if not company.cmc_revenue_routing:
            message = self.env._("Revenue routing is off: the analytic revenues are not compared with the general ledger")
            return {"applicable": False, "amount": 0.0, "message": message}
        # DL-220: the check answers for the items of the month; what closed months bring is reported, never blocking
        Line = self.env["account.move.line"]
        gaps = Line._cmc_revenue_gaps(company, period.date, last)
        net = sum(gaps.values())
        rest = company.currency_id.round(Line._cmc_revenue_totals(company, period.date, last)["difference"] - net)
        # a missing and a doubled revenue must not cancel out
        gross = sum(abs(gap) for gap in gaps.values())
        amount = company.currency_id.round(net if company.currency_id.is_zero(gross - abs(net)) else gross)
        messages = []
        if not company.currency_id.is_zero(amount):
            messages.append(self.env._(
                "The analytic revenues of %(month)s differ from the general ledger by %(amount)s",
                month=month_label(self.env, period.date), amount=money(self.env, company, amount),
            ))
        if not company.currency_id.is_zero(rest):
            messages.append(self.env._(
                "%(amount)s do not come from the entries of this month (closed months, or lines without a journal item) and are not compared",
                amount=money(self.env, company, rest),
            ))
        outcome = {"amount": amount, "message": ". ".join(messages)}
        if gaps:
            outcome.update(res_model="account.move.line", domain=Domain("id", "in", [item.id for item in gaps]))
        return outcome

    @api.model
    def _cmc_qc_07(self, period):
        domain = (
            Domain("company_id", "=", period.company_id.id) & Domain("date", ">=", period.date)
            & Domain("date", "<=", month_end(period.date)) & Domain("cmc_forcing_id", "!=", False)
            & Domain("cmc_cost_element_id", "=", False)
        )
        ((count, total),) = self.env["account.analytic.line"]._read_group(domain, [], ["__count", "amount:sum"])
        amount = -(total or 0.0)
        message = self.env._(
            "%(count)s forced line(s) without nature for %(amount)s", count=count, amount=money(self.env, period.company_id, amount)
        )
        return {"amount": amount, "count": count, "message": message, "res_model": "account.analytic.line", "domain": domain}

    @api.model
    def _cmc_qc_10(self, period):
        company = period.company_id
        domain = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", period.date) & Domain("date", "<=", month_end(period.date))
            & Domain("active", "=", True)
        )
        ((count, total),) = self.env["cmc.operational.anomaly"]._read_group(domain, [], ["__count", "amount:sum"])
        message = self.env._(
            "%(count)s anomaly(ies) of the operational sources in %(month)s for %(amount)s",
            count=count, month=month_label(self.env, period.date), amount=money(self.env, company, total or 0.0),
        )
        return {
            "failed": bool(count), "amount": total or 0.0, "count": count, "message": message,
            "res_model": "cmc.operational.anomaly", "domain": domain,
        }

    @api.model
    def _cmc_qc_15(self, period):
        company, last = period.company_id, month_end(period.date)
        domain = (
            Domain("company_id", "=", company.id) & Domain("state", "=", "draft") & Domain("date", ">=", period.date)
            & Domain("date", "<=", last)
        )
        # the sign of a document depends on its type: bills and invoices are added by their size
        rows = self.env["account.move"]._read_group(domain, ["move_type"], ["__count", "amount_total_signed:sum"])
        count = sum(row[1] for row in rows)
        amount = sum(abs(row[2] or 0.0) for row in rows)
        message = self.env._(
            "%(count)s draft document(s) dated in %(month)s for %(amount)s",
            count=count, month=month_label(self.env, period.date), amount=money(self.env, company, amount),
        )
        return {"failed": bool(count), "amount": amount, "count": count, "message": message, "res_model": "account.move", "domain": domain}

    @api.model
    def _cmc_qc_16(self, period):
        company = period.company_id
        Line = self.env["account.move.line"]
        domain = (
            Line._cmc_posted_domain(company, period.date, month_end(period.date))
            & Domain("account_id.account_type", "in", REVENUE_TYPES) & Domain("product_id", "=", False)
        )
        ((count, balance),) = Line._read_group(domain, [], ["__count", "balance:sum"])
        amount = -(balance or 0.0)
        message = self.env._(
            "%(count)s revenue line(s) without product for %(amount)s", count=count, amount=money(self.env, company, amount)
        )
        return {"amount": amount, "count": count, "message": message, "res_model": "account.move.line", "domain": domain}

