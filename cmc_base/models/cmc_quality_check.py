from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import OrderedSet, float_compare, format_date, formatLang
from odoo.tools.safe_eval import safe_eval

from .cmc_utils import month_end, month_start

# why: the engine rewrites the results of an open period; nobody else may touch them. An object() cannot travel over
# RPC, so a client cannot forge it (same pattern as CMC_PERIOD_ACTION).
CMC_QC_ACTION = object()
SEVERITIES = [("blocking", "Blocking"), ("warning", "Warning")]


def month_label(env, day):
    return format_date(env, month_start(day), date_format="MMMM y")


def money(env, company, amount):
    return formatLang(env, amount, currency_obj=company.currency_id)


def _literal(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple, set, frozenset, OrderedSet)):
        return [_literal(item) for item in value]
    return value


def domain_literal(domain):
    """Text of a domain that `safe_eval` reads back: dates as ISO strings, which every date field accepts."""
    return repr([(term[0], term[1], _literal(term[2])) if isinstance(term, tuple) else term for term in Domain(domain)])


def open_rows_action(env, name, res_model, domain, context=None):
    """"Open lines" of a figure: the records it is made of, read as the user (no sudo)."""
    if not env[res_model].has_access("read"):
        raise UserError(env._("The journal items behind this row need the accounting rights: ask whoever keeps the accounts."))
    if res_model == "account.analytic.line":
        action = env[res_model]._cmc_open_lines_action(name, domain)
    else:
        action = {"type": "ir.actions.act_window", "name": name, "res_model": res_model, "view_mode": "list,form", "domain": domain}
    if context:
        action["context"] = {**action.get("context", {}), **context}
    return action


class CmcQualityCheck(models.Model):
    """DL-103: a check of the period; severity and tolerance belong to the company. The code of the check is its registry key."""

    _name = "cmc.quality.check"
    _description = "Quality Check"
    _order = "sequence, code"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    code = fields.Char(required=True)
    name = fields.Char(required=True)
    severity = fields.Selection(selection=SEVERITIES, required=True, default="warning")
    locked = fields.Boolean(compute="_compute_locked", help="A locked check is always blocking.")
    tolerance = fields.Float(help="The check fails above this amount (or percent of its base).")
    tolerance_type = fields.Selection(selection=[("amount", "Amount"), ("percent", "Percent")], required=True, default="amount")
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)

    _code_uniq = models.UniqueIndex("(company_id, code)")

    @api.model
    def _cmc_qc_definitions(self):
        """{code: {name, severity, locked, sequence}}: the registry, extended by the module that owns the data."""
        _ = self.env._
        return {
            "QC-08": {"name": _("Manual measures missing or carried forward"), "severity": "warning", "locked": False, "sequence": 80},
            "QC-11": {"name": _("Actual capacity above practical capacity"), "severity": "warning", "locked": False, "sequence": 110},
            "QC-12": {"name": _("Cost centers without capacity of the period"), "severity": "warning", "locked": False, "sequence": 120},
            "QC-13": {"name": _("Lines on closed or grouping centers"), "severity": "blocking", "locked": True, "sequence": 130},
        }

    @api.depends("code")
    def _compute_locked(self):
        definitions = self._cmc_qc_definitions()
        for check in self:
            check.locked = definitions.get(check.code, {}).get("locked", False)

    @api.model_create_multi
    def create(self, vals_list):
        locked = {code for code, definition in self._cmc_qc_definitions().items() if definition["locked"]}
        for vals in vals_list:
            if vals.get("code") in locked and vals.get("severity", "warning") != "blocking":
                raise ValidationError(self.env._("The check %s is always blocking", vals["code"]))
        return super().create(vals_list)

    def write(self, vals):
        # before the write, not as a constraint: a refused value must not stay in the cache of the record
        if vals.get("severity", "blocking") != "blocking":
            for check in self.filtered("locked"):
                raise ValidationError(self.env._("The check %s is always blocking", check.code))
        # RN-037: a locked check cannot be archived nor given a tolerance, or its difference would become history unseen
        if vals.get("active") is False or vals.get("tolerance"):
            for check in self.filtered("locked"):
                raise ValidationError(self.env._("The check %s is always evaluated and without tolerance", check.code))
        return super().write(vals)

    @api.model
    def _cmc_ensure_catalog(self, company):
        """The missing checks of `company`, from the registry: one search, one batch create."""
        definitions = self._cmc_qc_definitions()
        existing = set(self.with_context(active_test=False).search([("company_id", "=", company.id)]).mapped("code"))
        self.create([
            {"company_id": company.id, "code": code, **definition}
            for code, definition in definitions.items() if code not in existing
        ])

    @api.model
    def _cmc_evaluate(self, period):
        """[result values] of the active checks of the period's company that have a definition."""
        definitions = self._cmc_qc_definitions()
        locked = [code for code, definition in definitions.items() if definition["locked"]]
        # RN-037: a locked check counts even when archived (a bypass of the ORM); one search either way
        checks = self.with_context(active_test=False).search([
            ("company_id", "=", period.company_id.id), ("code", "in", list(definitions)), "|", ("active", "=", True), ("code", "in", locked),
        ])
        now = fields.Datetime.now()
        vals_list = []
        for check in checks:
            method = getattr(self, "_cmc_qc_%s" % check.code.removeprefix("QC-"), None)
            if not method:
                continue
            outcome = method(period)
            applicable = outcome.get("applicable", True)
            failed = outcome.get("failed") if applicable else False
            if failed is None:
                tolerance = 0.0 if check.locked else check.tolerance
                limit = tolerance * (outcome.get("base", 0.0) / 100.0 if check.tolerance_type == "percent" else 1.0)
                failed = float_compare(abs(outcome["amount"]), limit, precision_digits=2) > 0
            vals_list.append({
                "period_id": period.id, "check_id": check.id, "code": check.code, "severity": check.severity,
                "state": (check.severity if failed else "passed") if applicable else "not_applicable", "amount": outcome.get("amount", 0.0),
                "count": outcome.get("count", 0), "message": outcome.get("message") or False,
                "res_model": outcome.get("res_model") or False,
                "domain": domain_literal(outcome["domain"]) if outcome.get("domain") is not None else False,
                "evaluated_on": now,
            })
        return vals_list

    # ---- the checks of cmc_base ---------------------------------------------------------------------

    @api.model
    def _cmc_qc_08(self, period):
        Measure = self.env["cmc.measure.quantity"]
        carried = Measure.search([
            ("company_id", "=", period.company_id.id), ("version_id", "=", False), ("date", "=", period.date), ("origin", "=", "carried_forward"),
        ])
        missing = Measure._cmc_missing_measures(period.company_id, period.date)
        domain = Domain("id", "in", (carried | missing).ids)
        count = len(carried) + len(missing)
        message = self.env._(
            "%(count)s manual measure(s) of %(month)s missing or carried forward", count=count, month=month_label(self.env, period.date),
        )
        return {"failed": bool(count), "count": count, "message": message, "res_model": "cmc.measure.quantity", "domain": domain}

    @api.model
    def _cmc_qc_11(self, period):
        domain = (
            Domain("company_id", "=", period.company_id.id) & Domain("date_from", "<=", month_end(period.date))
            & Domain("date_to", ">=", period.date) & Domain("is_over_practical", "=", True)
        )
        count = self.env["cmc.capacity.analysis"].search_count(domain)
        message = self.env._("%(count)s capacity analysis(es) with actual capacity above the practical one", count=count)
        return {"failed": bool(count), "count": count, "message": message, "res_model": "cmc.capacity.analysis", "domain": domain}

    @api.model
    def _cmc_qc_12(self, period):
        covered = self.env["cmc.capacity.analysis"]._read_group(
            Domain("company_id", "=", period.company_id.id) & Domain("date_from", "<=", period.date)
            & Domain("date_to", ">=", month_end(period.date)),
            ["center_id"],
        )
        domain = (
            Domain("company_id", "=", period.company_id.id) & Domain("cmc_center_type", "!=", False)
            & Domain("id", "not in", [center.id for (center,) in covered])
        )
        count = self.env["account.analytic.account"].search_count(domain)
        message = self.env._("%(count)s cost center(s) without capacity analysis covering the month", count=count)
        return {"failed": bool(count), "count": count, "message": message, "res_model": "account.analytic.account", "domain": domain}

    @api.model
    def _cmc_qc_13(self, period):
        Line = self.env["account.analytic.line"].with_context(active_test=False)
        fnames = Line._get_plan_fnames()
        grouping = Domain.OR(
            Domain(f"{fname}.active", "=", False)
            | (Domain(f"{fname}.cmc_child_ids", "!=", False) & Domain(f"{fname}.cmc_keeps_common_cost", "=", False)) | Domain(f"{fname}.cmc_is_grouping", "=", True)
            for fname in fnames
        )
        # a line dated after the end date of its center: the centers that end up to this month, grouped by end date (one read)
        ended = self.env["account.analytic.account"].with_context(active_test=False)._read_group(
            Domain("company_id", "in", [False, period.company_id.id]) & Domain("cmc_date_to", "!=", False)
            & Domain("cmc_date_to", "<", month_end(period.date)),
            ["cmc_date_to:day"], ["id:array_agg"],
        )
        grouping |= Domain.OR(
            Domain(fname, "in", ids) & Domain("date", ">", day) for day, ids in ended for fname in fnames
        )
        domain = (
            Domain("company_id", "=", period.company_id.id) & Domain("date", ">=", period.date)
            & Domain("date", "<=", month_end(period.date)) & grouping
        )
        ((count, amount),) = Line._read_group(domain, [], ["__count", "amount:sum"])
        cost = -(amount or 0.0)
        message = self.env._(
            "%(count)s analytic line(s) of %(month)s on closed centers or centers with sub-centers: %(amount)s",
            count=count, month=month_label(self.env, period.date), amount=money(self.env, period.company_id, cost),
        )
        return {"amount": cost, "count": count, "message": message, "res_model": "account.analytic.line", "domain": domain}


class CmcQualityCheckResult(models.Model):
    """DL-105: the outcome of a check for a period; recomputed while the period is open, frozen when it closes."""

    _name = "cmc.quality.check.result"
    _description = "Quality Check Result"
    _order = "code"

    period_id = fields.Many2one("cmc.control.period", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="period_id.company_id", store=True, index=True)
    check_id = fields.Many2one("cmc.quality.check", ondelete="cascade", index=True)
    code = fields.Char(required=True)
    severity = fields.Selection(selection=SEVERITIES, help="The severity the check had when it was evaluated.")
    state = fields.Selection(
        selection=[("passed", "Passed"), ("warning", "Warning"), ("blocking", "Blocking"), ("not_applicable", "Not applicable")],
        required=True,
    )
    amount = fields.Float(digits=(16, 2))
    count = fields.Integer()
    message = fields.Char()
    res_model = fields.Char()
    domain = fields.Char(help="The lines the result is made of, as a list literal.")
    evaluated_on = fields.Datetime()

    def _cmc_check_open(self):
        if self.env.context.get("cmc_qc_action") is not CMC_QC_ACTION and self.period_id.filtered(lambda p: p.state == "closed"):
            raise UserError(self.env._("The results of a closed period are frozen: reopen it to evaluate the checks again."))

    def write(self, vals):
        self._cmc_check_open()
        return super().write(vals)

    def unlink(self):
        self._cmc_check_open()
        return super().unlink()

    def action_open_lines(self):
        self.ensure_one()
        return open_rows_action(
            self.env, self.check_id.name or self.code, self.res_model, safe_eval(self.domain or "[]"), {"active_test": False},
        )
