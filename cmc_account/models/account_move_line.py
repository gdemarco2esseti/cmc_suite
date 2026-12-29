from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL, float_compare, float_round, format_date, formatLang

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO
from odoo.addons.cmc_base.models.cmc_utils import month_range, month_start, spread

REVENUE_TYPES = ("income", "income_other")
EXPENSE_TYPES = ("expense", "expense_depreciation", "expense_direct_cost")
# engine contexts (DL-057 W2): module objects, like CMC_GATE/CMC_AUTO in cmc_base, so a value coming from the client
# (always plain JSON) never opens a guard
CMC_POSTING = object()
CMC_HOME_MONTH = object()
# DL-221: the analytic lines a person decided (distributed, also when flagged out by an exclusion, or written by hand)
HUMAN_ORIGINS = (False, "distribution", "excluded")


class GlOutcomes(dict):
    """{line id: [outcome]} that travels in the context while the engine writes."""

    dims = {}  # {line id: dimensions of the revenue items}, replaced (never mutated) by the engine


class GlMemo(dict):
    """Per-run memo of the engine (employee weights), never taken from the client."""


def _reference_date(day, month):
    """The date a line counts at: its own when it lives in its month, else the first day of the month it lives in."""
    return day if month_start(day) == month else month


def _in_window(day, month, date_from, date_to):
    reference = _reference_date(day, month)
    return (not date_from or reference >= date_from) and reference <= date_to


def _ref_in_window(day, date_from, date_to):
    return (not date_from or day >= date_from) and day <= date_to


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    cmc_month = fields.Date(
        string="Control Month", index=True, copy=False, readonly=True,
        help="The month the cost or revenue line lives in for the Actual (DL-062): the first open month from the month of its date, "
        "fixed at posting. Written by the engine only; it does not change while its month is closed.",
    )

    cmc_accrual_date_from = fields.Date(
        string="Accrual From", copy=False,
        help="First day of the period the cost belongs to (DL-095): the analytic lines are split in equal monthly quotas over the months "
        "of the interval. The general ledger does not change.",
    )
    cmc_accrual_date_to = fields.Date(string="Accrual To", copy=False, help="Last day of the period the cost belongs to.")

    @api.constrains(lambda self: ("cmc_accrual_date_from", "cmc_accrual_date_to", *(
        fname for fname in ("deferred_start_date", "deferred_end_date") if fname in self._fields
    )))
    def _check_cmc_accrual(self):
        for ml in self:
            if bool(ml.cmc_accrual_date_from) != bool(ml.cmc_accrual_date_to):
                raise ValidationError(self.env._("Fill in both accrual dates, or none."))
            if ml.cmc_accrual_date_to and ml.cmc_accrual_date_to < ml.cmc_accrual_date_from:
                raise ValidationError(self.env._("The accrual end date cannot precede its start date."))
            # DL-096: the Enterprise deferral already spreads the ledger, spreading the analytic lines too would double the effect
            if ml.cmc_accrual_date_from and "deferred_start_date" in ml._fields and (ml.deferred_start_date or ml.deferred_end_date):
                raise ValidationError(self.env._("Use either the accrual dates of the Management Control or the deferral dates, not both."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_month_guard(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_check_month_guard([vals])
        accrual = "cmc_accrual_date_from" in vals or "cmc_accrual_date_to" in vals
        if accrual:
            self._cmc_check_accrual_month()
        res = super().write(vals)
        if accrual:
            self._cmc_resync_analytic_lines()
        return res

    def _cmc_check_accrual_month(self):
        """RN-034 bis: the quotas of a posted line whose reference month is closed cannot be rebuilt (DL-028): refuse instead of saving without effect."""
        posted = self.filtered(lambda ml: ml.parent_state == "posted")
        if posted:
            months = posted._cmc_reference_months()
            self.env["cmc.control.period"]._cmc_check_open_many([(ml.company_id.id, False, months[ml.id][0]) for ml in posted])

    def _cmc_resync_analytic_lines(self):
        """The quotas follow the accrual dates of a posted line, like the core does when its distribution changes; a closed month stays."""
        lines = self.filtered(lambda ml: ml.parent_state == "posted")._cmc_open_lines().with_context(skip_analytic_sync=True)
        if lines:
            lines.analytic_line_ids.unlink()
            lines._create_analytic_lines()

    def _cmc_check_month_guard(self, vals_list):
        # a sentinel object, like the other engine contexts: a value coming from the client never opens the guard
        if self.env.context.get("cmc_home_month") is not CMC_HOME_MONTH and any(vals.keys() & {"cmc_month", "cmc_route_center_id", "cmc_route_frozen"} for vals in vals_list):
            raise AccessError(self.env._("The control month of a journal item is written by the posting only."))

    @api.model
    def _cmc_reader_scope(self, company):
        """Sudo env on the posted journal items of `company`, after the CMC gate."""
        # Direction reads the figures too (DL-121: the reconciliation statement); the CdG group implies it
        if not self.env.su and not (
            self.env.user.has_group("cmc_base.group_cmc_direction") and company in self.env.companies
        ):
            raise AccessError(self.env._("You are not allowed to read the general ledger of %s.", company.display_name))
        # why sudo: CMC users aggregate the GL without accounting rights, inside the gate above
        return self.sudo()

    @api.model
    def _cmc_posted_domain(self, company, date_from, date_to):
        domain = Domain([("parent_state", "=", "posted"), ("company_id", "=", company.id), ("date", "<=", date_to)])
        # no lower bound = from the beginning (job-to-date readers)
        return domain & Domain("date", ">=", date_from) if date_from else domain

    @api.model
    def _cmc_revenue_read_group(self, company, date_from, date_to, groupby=()):
        domain = self._cmc_posted_domain(company, date_from, date_to) & Domain(
            "account_id.account_type", "in", REVENUE_TYPES
        )
        rows = self._cmc_reader_scope(company)._read_group(domain, list(groupby), ["balance:sum"])
        return [(*row[:-1], -(row[-1] or 0.0)) for row in rows]

    @api.model
    def _cmc_revenue_by_analytic(self, company, date_from, date_to, analytic_accounts):
        """{analytic account id: revenue} of the posted income items, each weighted by the percentage
        its analytic distribution gives to the account (credit notes net, AD-111)."""
        scope = self._cmc_reader_scope(company)
        if not analytic_accounts:
            return {}
        domain = (
            self._cmc_posted_domain(company, date_from, date_to)
            & Domain("account_id.account_type", "in", REVENUE_TYPES)
            & Domain("analytic_distribution", "in", analytic_accounts.ids)
        )
        query = scope._search(domain)
        scope.env.flush_all()
        # why SQL: a JSON distribution cannot be grouped with its percentage by the ORM; keys can be "id1,id2"
        scope.env.cr.execute(SQL(
            "SELECT acc::int, -SUM(%(balance)s * kv.value::numeric / 100) FROM %(from)s,"
            " jsonb_each_text(%(dist)s) kv, unnest(string_to_array(kv.key, ',')) acc"
            " WHERE %(where)s AND acc = ANY(%(ids)s) GROUP BY acc",
            balance=scope._field_to_sql(scope._table, "balance", query),
            dist=scope._field_to_sql(scope._table, "analytic_distribution", query),
            **{"from": query.from_clause},
            where=query.where_clause,
            ids=[str(i) for i in analytic_accounts.ids],
        ))
        return {account_id: float(amount or 0.0) for account_id, amount in scope.env.cr.fetchall()}

    @api.model
    def _cmc_gl_balance_read_group(self, company, date_from, date_to, groupby=("account_id", "date:month")):
        domain = self._cmc_posted_domain(company, date_from, date_to)
        return self._cmc_reader_scope(company)._read_group(domain, list(groupby), ["balance:sum"])

    @api.model
    def _cmc_gl_balances_at(self, company, date_to, exclude_journals=None):
        scope = self._cmc_reader_scope(company)
        # why sudo: account_accountant reads account.fiscal.year here, which CMC users cannot read
        year_start = company.sudo().compute_fiscalyear_dates(date_to)["date_from"]
        base = [("parent_state", "=", "posted"), ("company_id", "=", company.id), ("date", "<=", date_to)]
        if exclude_journals:
            base.append(("journal_id", "not in", exclude_journals.ids))
        balances = {}
        for initial, domain in (
            (True, Domain(base)),
            (False, Domain(base) & Domain("date", ">=", year_start)),
        ):
            domain &= Domain("account_id.include_initial_balance", "=", initial)
            for account, balance in scope._read_group(domain, ["account_id"], ["balance:sum"]):
                balances[account] = balance or 0.0
        return balances

    # ------------------------------------------------------------------
    # classification of the general ledger (FS-0106, DL-031..DL-038)
    # ------------------------------------------------------------------

    def _cmc_engine_lines(self):
        """The posted cost lines of the companies where the engine runs: those with a mapping (DL-035)."""
        # why sudo: the engine runs inside the posting of an accountant who has no right on the CdG configuration
        companies = self.company_id.sudo().filtered(lambda company: company.cmc_mapping_count and company.cmc_classify_on_post)
        if not companies:
            return self.browse()
        # the core creates the analytic lines just before it writes the state: the lines being posted count as posted
        posting = self.env.context.get("cmc_gl_posting") is CMC_POSTING
        return self.filtered(
            lambda ml: ml.company_id in companies and (posting or ml.parent_state == "posted")
            # why sudo: the account type is read for an accountant with no right on the chart
            and ml.account_id.sudo().account_type in EXPENSE_TYPES
        )

    def _cmc_release_open_home_months(self):
        """DL-074 / RN-019: at the reset, a line whose month is still open forgets it, so the posting stamps the first
        open month again; if that month closes while the entry is a draft, the line does not land in the photograph.
        A line of a closed month keeps it until the posting stamps it again (DL-080): the photograph (DL-076) absorbs the difference. One read of the closed months per reset."""
        # why sudo: the closed periods are CdG data, read and cleared for the accountant who resets the entry
        tracked = self.sudo().filtered("cmc_month")
        if not tracked:
            return
        closed = self.env["cmc.control.period"]._cmc_closed_keys([(ml.company_id.id, False, ml.cmc_month) for ml in tracked])
        released = tracked.filtered(lambda ml: (ml.company_id.id, False, ml.cmc_month) not in closed)
        if released:
            released.with_context(cmc_home_month=CMC_HOME_MONTH).write({"cmc_month": False})
        # AD-205 / I1: a revenue of a closed month posted again keeps the routing it had
        if frozen := (tracked - released)._cmc_revenue_items().filtered(lambda ml: not ml.cmc_route_frozen):
            frozen.with_context(cmc_home_month=CMC_HOME_MONTH).write({"cmc_route_frozen": True})

    def _cmc_stamp_home_months(self):
        """Write `cmc_month` on the cost and revenue lines being posted (DL-062/065), in one write per month: the first open month
        from the month of the date, also for a line that lived in a closed month (DL-080): its difference lands there (DL-076)."""
        # why sudo: the account type and the closed periods are read for an accountant with no right on them
        lines = self.sudo().filtered(lambda ml: ml.account_id.account_type in (*EXPENSE_TYPES, *REVENUE_TYPES))
        months = lines._cmc_reference_months(restamp=True)
        for month, group in lines.filtered(lambda ml: ml.cmc_month != months[ml.id][0]).grouped(lambda ml: months[ml.id][0]).items():
            group.with_context(cmc_home_month=CMC_HOME_MONTH).write({"cmc_month": month})

    @api.model
    def _cmc_fill_home_months(self):
        """Fill `cmc_month` of the posted cost and revenue lines that have none (DL-067), set-based: install and upgrade.

        The month of the date; a company with closed periods: the month of the first trace of the line (analytic lines or
        queue items) when it is later (a late line). A closed month is a photograph: a line without traces never moves."""
        self.env.flush_all()
        self.env.cr.execute(SQL(
            """
            WITH base AS (
                SELECT aml.id, date_trunc('month', aml.date)::date AS month,
                       EXISTS (SELECT 1 FROM cmc_control_period p
                                WHERE p.company_id = aml.company_id AND p.state = 'closed' AND p.version_id IS NULL) AS has_closed
                  FROM account_move_line aml
                  JOIN account_account acc ON acc.id = aml.account_id
                 WHERE aml.parent_state = 'posted' AND aml.cmc_month IS NULL AND acc.account_type IN %s),
            trace AS (
                SELECT t.move_line_id, date_trunc('month', MIN(t.date))::date AS month
                  FROM (SELECT move_line_id, date FROM account_analytic_line WHERE move_line_id IN (SELECT id FROM base)
                        UNION ALL
                        SELECT move_line_id, date FROM cmc_unclassified_item WHERE move_line_id IN (SELECT id FROM base)) t
                 GROUP BY t.move_line_id)
            UPDATE account_move_line aml
               SET cmc_month = CASE WHEN base.has_closed THEN GREATEST(base.month, trace.month) ELSE base.month END
              FROM base LEFT JOIN trace ON trace.move_line_id = base.id
             WHERE aml.id = base.id
            """,
            (*EXPENSE_TYPES, *REVENUE_TYPES),
        ))
        self.env.invalidate_all()

    def _cmc_reference_months(self, restamp=False):
        """{line id: (reference month, reference date)} of the Actual (DL-086): THE one place that says which month a journal item
        counts in. Everyone that writes (the stamp of `cmc_month`, the engine lines, the queue, the reclassification and the
        approval) asks it; nobody computes a month of a line on its own.

        Invariant (DL-062/076/080): a closed month reads its photograph (`cmc.gl.month.balance`). A line lives in its stored `cmc_month`,
        written at every posting; a late line whose month closed since goes on to the first open month: the difference lives there, with
        its sign. A line never reset, in its own closed month, stays there (forcing and reclassification refused, DL-052 case 5).
        `restamp`: start from the month of the date, always settled to the first open month (the posting writes `cmc_month`, DL-080).
        The reference date is the date of the line when it counts in its own month, else the first day of the month.
        One query per company that has closed months, none otherwise."""
        # why sudo: the stored month and the closed periods are read for every user, the guard protects the data of all
        lines = self.sudo()
        months = {ml.id: month_start(ml.date) if restamp else ml.cmc_month or month_start(ml.date) for ml in lines}
        Period = lines.env["cmc.control.period"]
        # nothing closed (the usual case): no query
        for company, company_lines in lines.filtered(lambda ml: ml.company_id.cmc_closed_period_count).grouped("company_id").items():
            first_open = Period._cmc_first_open_months(company)
            for ml in company_lines:
                if restamp or months[ml.id] > month_start(ml.date):
                    months[ml.id] = first_open.get(months[ml.id], months[ml.id])
        return {ml.id: (months[ml.id], _reference_date(ml.date, months[ml.id])) for ml in lines}

    def _cmc_open_lines(self):
        """The lines whose effective month is open in the Actual: a closed month is not classified again (FS-0106 §11)."""
        months = self._cmc_reference_months()
        closed = self.env["cmc.control.period"]._cmc_closed_keys([(ml.company_id.id, False, months[ml.id][0]) for ml in self])
        return self.filtered(lambda ml: (ml.company_id.id, False, months[ml.id][0]) not in closed)

    @api.model
    def _cmc_window_domain(self, company, date_from, date_to):
        """Posted lines of `company` whose stored month can fall in the window (the reference date refines it)."""
        domain = Domain([("parent_state", "=", "posted"), ("company_id", "=", company.id), ("cmc_month", "<=", date_to)])
        return domain & Domain("cmc_month", ">=", month_start(date_from)) if date_from else domain

    @api.model
    def _cmc_window_lines(self, company, date_from, date_to, domain):
        """The posted lines of `domain` that live in the window: the month of a late line is the one it was posted in,
        not the closed one of its date (DL-062). One search on `cmc_month`."""
        lines = self._cmc_reader_scope(company).search(self._cmc_window_domain(company, date_from, date_to) & domain)
        return lines.filtered(lambda ml: _in_window(ml.date, ml.cmc_month, date_from, date_to))

    @api.model
    def _cmc_live_by_month(self, company, domain, month_from, month_to, day_from=None):
        """{(cmc_month, account, reference date): balance} of the posted lines of `domain`, live: one `_read_group`.
        The months before `day_from` are read without the day (DL-081): their key is (month, account, None)."""
        base = Domain([("parent_state", "=", "posted"), ("company_id", "=", company.id), ("cmc_month", "<=", month_to)]) & domain
        scope = self._cmc_reader_scope(company)
        sums = defaultdict(float)
        daily_from = day_from or month_from
        if day_from and month_from:
            # always run, even with nothing to read: the number of queries does not depend on the closed months
            rows = scope._read_group(
                base & Domain("cmc_month", ">=", month_from) & Domain("cmc_month", "<", daily_from), ["cmc_month:day", "account_id"], ["balance:sum"]
            )
            for month, account, balance in rows:
                sums[month, account, None] += balance
        rows = scope._read_group(base & Domain("cmc_month", ">=", daily_from) if daily_from else base, ["cmc_month:day", "account_id", "date:day"], ["balance:sum"])
        for month, account, day, balance in rows:
            sums[month, account, _reference_date(day, month)] += balance
        return sums

    @api.model
    def _cmc_window_balances(self, company, date_from, date_to, domain):
        """{(account, reference date): balance} of the posted lines of `domain` that live in the window (DL-062/076): the ledger
        component of `_cmc_window_figures`, where a closed month reads its photograph and an open month the live plus the differences."""
        photo = self.env["cmc.gl.month.balance"]._cmc_window_figures(company, date_from, date_to, domain)["photo"]
        return {(account, day): balance for (account, day, _reason), balance in photo.items()}

    @api.model
    def _cmc_destination_plans(self, plan_ids):
        """The destination plans (DL-032): those of `plan_ids` that hold a center, and the plan of the jobs."""
        # why sudo: the plans are read for an accountant who cannot read the analytic configuration
        centers = self.env["account.analytic.account"].sudo()._read_group(
            Domain("root_plan_id", "in", list(set(plan_ids)))
            & (Domain("cmc_center_type", "!=", False) | Domain("cmc_is_period", "=", True)),
            ["root_plan_id"],
        )
        plans = {plan.id for (plan,) in centers}
        projects = self.env.ref("analytic.analytic_plan_projects", raise_if_not_found=False)
        if projects:
            plans.add(projects.id)
        return plans

    @api.model
    def _cmc_destination_shares(self):
        """{line id: % already distributed on a plan that holds destinations} (DL-032): one batch for all the lines."""
        distributed = self.filtered("analytic_distribution")
        if not distributed:
            return {}
        # why sudo: the plans of the distribution are read for an accountant who cannot read the analytic configuration
        Analytic = self.env["account.analytic.account"].sudo()
        account_ids = {int(acc) for ml in distributed for key in ml.analytic_distribution for acc in key.split(",")}
        plan_of = {account.id: account.root_plan_id.id for account in Analytic.browse(account_ids).exists()}
        destination_plans = self._cmc_destination_plans(plan_of.values())
        shares = {}
        for ml in distributed:
            per_plan = defaultdict(float)
            for key, percentage in ml.analytic_distribution.items():
                for acc in key.split(","):
                    per_plan[plan_of.get(int(acc))] += percentage
            shares[ml.id] = max((total for plan, total in per_plan.items() if plan in destination_plans), default=0.0)
        # DL-221: after a hand edit the analytic lines, not the rounded percentages, say what a person distributed
        Plan = self.env["account.analytic.plan"].sudo()
        for ml, lines in self._cmc_human_lines().items():
            columns = {
                Plan.browse(plan_id)._column_name(): {
                    key for key in ml.analytic_distribution or {} if plan_id in {plan_of.get(int(acc)) for acc in key.split(",")}
                }
                for plan_id in destination_plans
            }
            shares[ml.id] = ml._cmc_human_share(lines, shares.get(ml.id, 0.0), columns)
        return shares

    def _cmc_human_lines(self):
        """{journal item: its analytic lines decided by a person (DL-221)}, one search for the set."""
        # why sudo: the lines of other users are part of the distribution of the item
        return self.env["account.analytic.line"].sudo().search(
            [("move_line_id", "in", self.ids), ("cmc_origin", "in", HUMAN_ORIGINS)], order="id",
        ).grouped("move_line_id")

    def _cmc_human_share(self, human, share, columns=None):
        """`share` (% of this item its stored distribution distributes), or the one its human analytic lines hold when the two
        disagree to the cent. `columns`: {plan column: keys of the distribution on that plan}; None: every line and key."""
        self.ensure_one()
        currency = self.company_currency_id
        if not self.balance:
            return share
        # what the core books for the stored percentages, its rounding included: an item nobody edited matches it
        booked = [
            {"key": key, "amount": -self.balance * percentage / 100.0}
            for key, percentage in (self.analytic_distribution or {}).items()
            if not currency.is_zero(-self.balance * percentage / 100.0)
        ]
        self._round_analytic_distribution_line(booked)
        if columns is None:
            columns = {None: {vals["key"] for vals in booked}}
        actual = max((sum(line.amount for line in human if not column or line[column]) for column in columns), key=abs, default=0.0)
        expected = max((sum(vals["amount"] for vals in booked if vals["key"] in keys) for keys in columns.values()), key=abs, default=0.0)
        # the second test: the order of the keys decides which line of the core takes the rounding cent
        if currency.is_zero(actual - expected) or abs(actual + self.balance * share / 100.0) <= currency.rounding / 2 + 1e-9:
            return share
        return -actual / self.balance * 100.0

    def _cmc_rule_shares(self, rule):
        """[(destination, share %, reason, detail)] of the undistributed amount of this line under `rule`; a share
        without destination goes to the queue with that reason (the bridges add their rule types)."""
        self.ensure_one()
        if rule.rule_type == "split":
            return [(split.destination_id, split.percentage, False, False) for split in rule.split_line_ids]
        return [(rule.destination_id, 100.0, False, False)]

    def _cmc_queue_before_rules(self):
        """(reason, detail) when the residual of this line must wait in the queue without going through the rules, else None (hook of the bridges)."""
        return None

    def _cmc_line_outcomes(self, mapping, residual, forcing, rules, day):
        self.ensure_one()
        if mapping.outcome == "excluded" and mapping.approved:
            return [{"kind": "excluded", "share": 100.0, "amount": self.balance, "reason": mapping.exclusion_reason}]
        if float_compare(residual, 0.0, precision_digits=4) <= 0:
            return []
        element = mapping.element_id.id if mapping.outcome == "mapped" else False
        if forcing:
            parts = [{"kind": "forced", "share": residual, "destination_id": forcing.center_id.id, "forcing_id": forcing.id}]
        elif not mapping or mapping.outcome == "excluded":
            # an exclusion nobody approved yet is an account nobody mapped (DL-036)
            parts = [{"kind": "queue", "reason": "unmapped", "share": residual}]
        elif queue_reason := self._cmc_queue_before_rules():
            parts = [{"kind": "queue", "reason": queue_reason[0], "reason_detail": queue_reason[1], "share": residual}]
        else:
            rule = next((candidate for candidate in rules if candidate._matches_move_line(self, day)), None)
            if not rule:
                parts = [{"kind": "queue", "reason": "no_rule", "share": residual}]
            else:
                parts = []
                for destination, share, reason, detail in self._cmc_rule_shares(rule):
                    piece = residual * share / 100.0
                    if destination and destination.cmc_date_to and destination.cmc_date_to < day:
                        # FS-0103 AC-07: only the engine sees the reference date, so only open months get here (I1)
                        parts.append({
                            "kind": "queue", "reason": "closed_center", "share": piece,
                            "reason_detail": self.env._(
                                "Center %(code)s closed since %(date)s", code=destination.code or destination.name,
                                date=format_date(self.env, destination.cmc_date_to + timedelta(days=1)),
                            ),
                        })
                    elif destination:
                        parts.append({"kind": "rule", "share": piece, "destination_id": destination.id, "rule_id": rule.id})
                    else:
                        parts.append({"kind": "queue", "reason": reason, "reason_detail": detail, "share": piece})
        rounding = self.company_currency_id.rounding
        total = float_round(self.balance * sum(part["share"] for part in parts) / 100.0, precision_rounding=rounding)
        if not total:
            return []
        amounts = spread(total, dict(enumerate(part["share"] for part in parts)), rounding)
        return [{**part, "element_id": element, "amount": amounts[index]} for index, part in enumerate(parts)]

    @api.model
    def _cmc_classify_gl(self, move_lines):
        """{line id: [outcome]} for the journal items: what the engine does with the share nobody distributed.

        Pure: nothing is written. An outcome is a dict with `kind` (rule / forced / excluded / queue), `share` (% of
        the line), `amount` (positive cost), and `destination_id`, `rule_id`, `forcing_id`, `element_id`, `reason`,
        `reason_detail` where they apply. Spec order: approved exclusion, forcing, unmapped account, rule, no rule."""
        # why sudo: the engine reads the CdG configuration for an accountant who has no right on it
        # active_test: the caller may read archived records (a cancelled forcing), the engine never does
        lines = move_lines.sudo().with_context(cmc_gl_memo=GlMemo(), active_test=True)
        outcomes = GlOutcomes({ml.id: [] for ml in lines})
        lines = lines._cmc_engine_lines()
        if not lines:
            return outcomes
        shares = lines._cmc_destination_shares()
        months = lines._cmc_reference_months()
        forcings = {
            forcing.move_line_id.id: forcing for forcing in lines.env["cmc.manual.classification"].search(
                [("move_line_id", "in", lines.ids), ("forced_destination", "=", True)], order="id"
            )
        }
        Mapping = lines.env["cmc.account.mapping"]
        Rule = lines.env["cmc.classification.rule"]
        for company, company_lines in lines.grouped("company_id").items():
            mappings = Mapping._cmc_mappings_for(company, company_lines.account_id)
            rules = Rule._rules_for_company(company).filtered(lambda rule: rule._cmc_routes())
            for ml in company_lines:
                day = months[ml.id][1]
                mapping = Mapping._cmc_pick(mappings.get(ml.account_id.id, ()), day)
                # DL-083: the reference date travels with the outcomes; `_cmc_suite_line_vals` is the one that writes it
                outcomes[ml.id] = [
                    {**outcome, "date": day}
                    for outcome in ml._cmc_line_outcomes(mapping, 100.0 - shares.get(ml.id, 0.0), forcings.get(ml.id), rules, day)
                ]
        return outcomes

    def _cmc_suite_line_vals(self, outcomes, dims=None):
        """Values of the analytic lines of the engine for the `rule`, `forced` and `revenue` outcomes of this line."""
        self.ensure_one()
        vals_list = []
        for outcome in outcomes:
            if outcome["kind"] not in ("rule", "forced", "revenue") or self.company_currency_id.is_zero(outcome["amount"]):
                continue
            destination = self.env["account.analytic.account"].browse(outcome["destination_id"])
            vals = (
                self._cmc_routed_vals(destination) if outcome["kind"] == "revenue"
                else self._prepare_analytic_distribution_line(100.0, str(destination.id), {})
            )
            vals.update({
                "amount": -outcome["amount"], "cmc_origin": outcome["kind"], "cmc_rule_id": outcome.get("rule_id", False),
                "cmc_forcing_id": outcome.get("forcing_id", False), "cmc_cost_element_id": outcome["element_id"],
            })
            if dims:
                self._cmc_dimension_vals(vals, dims)
            # DL-083: born in the reference month of the line, the date of the line as competence (the shift of DL-008)
            if outcome["date"] != self.date:
                vals.update({"date": outcome["date"], "cmc_competence_date": self.date})
            vals_list.extend(self._cmc_spread(vals, outcome["date"]))
        return vals_list

    def _cmc_spread(self, vals, day):
        """DL-095: the analytic values `vals` of a line with accrual dates as equal monthly quotas, the rounding remainder on the last month.
        The quota of the reference month (`day`) keeps `day`, the others are dated on the 1st of their month; the months up to the
        reference month collapse into it. Every quota carries the reference date (DL-097)."""
        self.ensure_one()
        if not self.cmc_accrual_date_from:
            return [vals]
        months = month_range(self.cmc_accrual_date_from, self.cmc_accrual_date_to)
        currency = self.company_currency_id
        total = vals["amount"]
        equal = float_round(total / len(months), precision_rounding=currency.rounding)
        amounts = [equal] * (len(months) - 1) + [float_round(total - equal * (len(months) - 1), precision_rounding=currency.rounding)]
        reference_month = month_start(day)
        head = sum(amount for month, amount in zip(months, amounts, strict=True) if month <= reference_month)
        quotas = [(month, amount) for month, amount in zip(months, amounts, strict=True) if month > reference_month]
        if months[0] <= reference_month:
            quotas.insert(0, (day, head))
        return [
            {
                **{key: value for key, value in vals.items() if key != "cmc_competence_date" or quota_day == day},
                "date": quota_day, "amount": amount, "cmc_reference_date": day,
                "unit_amount": vals.get("unit_amount", 0.0) * amount / total if total else 0.0,
            }
            for quota_day, amount in quotas if not currency.is_zero(amount)
        ]

    def _prepare_analytic_lines(self):
        vals_list = super()._prepare_analytic_lines()
        # RN-032 (DL-083): born at the reference date like the engine lines, the date of the line as competence
        day = self._cmc_reference_months()[self.id][1] if vals_list else self.date
        for vals in vals_list:
            vals["cmc_origin"] = "distribution"
            if day != self.date:
                vals.update({"date": day, "cmc_competence_date": self.date})
        outcomes = self.env.context.get("cmc_gl_outcomes")
        if not isinstance(outcomes, GlOutcomes):
            outcomes = self._cmc_classify_gl(self)
        mine = outcomes.get(self.id, ())
        dims = outcomes.dims.get(self.id)
        if dims:
            for vals in vals_list:
                self._cmc_dimension_vals(vals, dims)
        # an exclusion keeps the line whole (DL-095): only what has a destination is spread
        if not any(outcome["kind"] == "excluded" for outcome in mine):
            vals_list = [quota for vals in vals_list for quota in self._cmc_spread(vals, day)]
        return vals_list + self._cmc_suite_line_vals(mine, dims)

    def _create_analytic_lines(self):
        # the lines of an entry being posted (still draft here) get their month before the engine reads it (DL-062)
        self.filtered(lambda ml: ml.parent_state != "posted")._cmc_stamp_home_months()
        engine = self.with_context(cmc_gl_posting=CMC_POSTING)._cmc_engine_lines()
        outcomes = self._cmc_classify_gl(engine) if engine else GlOutcomes()
        revenue = self._cmc_revenue_items()
        if revenue:
            targets = revenue._cmc_route_targets()
            revenue._cmc_store_route(targets)
            outcomes.update(revenue._cmc_revenue_routes(targets))
            outcomes.dims = revenue.filtered(lambda ml: ml.analytic_distribution or ml.id in outcomes)._cmc_revenue_dims()
        # the core loops over the lines: the batch result travels in the context, never recomputed per line (and it
        # tells the analytic line guard that the engine is writing; CMC_AUTO: its lines are no manual classification, DL-066)
        res = super(AccountMoveLine, self.with_context(cmc_gl_outcomes=outcomes, cmc_auto_classify=CMC_AUTO))._create_analytic_lines()
        self.with_context(cmc_gl_posting=CMC_POSTING)._cmc_mark_excluded_revenue()
        if not engine:
            return res
        engine._cmc_mark_excluded(outcomes)
        engine._cmc_sync_queue(outcomes)
        return res

    def _cmc_revenue_outcomes(self, reclassify=False):
        """(open revenue lines, {line id: [excluded outcome] or []}) under the mapping of their reference date. `reclassify`: also where
        no mapping is left, so that the flag of an exclusion that is gone can be taken away."""
        # why sudo: the engine runs inside the posting of an accountant who has no right on the CdG configuration
        companies = self.company_id.sudo().filtered(
            lambda company: (reclassify or company.cmc_mapping_count) and company.cmc_classify_on_post
        )
        posting = self.env.context.get("cmc_gl_posting") is CMC_POSTING
        lines = self.sudo().filtered(
            lambda ml: ml.company_id in companies and (posting or ml.parent_state == "posted") and ml.account_id.account_type in REVENUE_TYPES
        )._cmc_open_lines()
        if not lines:
            return lines, {}
        days = lines._cmc_reference_months()
        Mapping = lines.env["cmc.account.mapping"]
        outcomes = {}
        for company, company_lines in lines.grouped("company_id").items():
            mappings = Mapping._cmc_mappings_for(company, company_lines.account_id)
            for ml in company_lines:
                mapping = Mapping._cmc_pick(mappings.get(ml.account_id.id, ()), days[ml.id][1])
                outcomes[ml.id] = [{"kind": "excluded", "reason": mapping.exclusion_reason}] if mapping.outcome == "excluded" and mapping.approved else []
        return lines, outcomes

    def _cmc_mark_excluded_revenue(self, reclassify=False):
        """DL-107: the distribution lines of a revenue under an approved exclusion are flagged out too, or the revenue would count in the
        classified figure and in the excluded one. A revenue has no queue and no rules: the exclusion is all the engine does with it."""
        lines, outcomes = self._cmc_revenue_outcomes(reclassify)
        if lines:
            lines._cmc_mark_excluded(outcomes)

    def _cmc_mark_excluded(self, outcomes):
        """The lines the accountant distributed on an excluded account stay, flagged out of the cost base (DL-036)."""
        # why sudo: the exclusion flag is set by the system only (cmc_base refuses it to users)
        core = self.env["account.analytic.line"].sudo().search([
            ("move_line_id", "in", self.ids), ("cmc_origin", "in", ["distribution", "excluded"]),
        ])
        reason_of = {
            ml.id: next((outcome["reason"] for outcome in outcomes.get(ml.id, ()) if outcome["kind"] == "excluded"), False)
            for ml in self
        }
        wanted = defaultdict(lambda: core.browse())
        for line in core:
            reason = reason_of[line.move_line_id.id]
            if bool(reason) != bool(line.cmc_excluded) or (reason and reason != line.cmc_exclusion_reason):
                wanted[reason] |= line
        for reason, lines in wanted.items():
            lines.write(
                {"cmc_excluded": True, "cmc_exclusion_reason": reason, "cmc_origin": "excluded"} if reason
                else {"cmc_excluded": False, "cmc_exclusion_reason": False, "cmc_origin": "distribution"}
            )

    def _cmc_sync_queue(self, outcomes):
        """Make the queue of these lines what `outcomes` say (DL-090): one item per (line, reason, detail) in the reference month of the
        line, the assignee kept. An item that is not needed any more goes: deleted in an open month, archived in a closed one."""
        # why sudo: the queue is written by the engine only; the poster has no right on it
        Item = self.env["cmc.unclassified.item"].sudo()
        existing = defaultdict(list)
        for item in Item.search([("move_line_id", "in", self.ids)]):
            existing[item.move_line_id.id, item.reason, item.reason_detail or False].append(item)
        closed_items = Item.concat(*(item for olds in existing.values() for item in olds))._cmc_in_closed_month()
        months = self._cmc_reference_months()
        wanted = defaultdict(lambda: defaultdict(float))
        for ml in self:
            for outcome in outcomes.get(ml.id, ()):
                if outcome["kind"] == "queue":
                    wanted[ml.id, outcome["reason"], outcome.get("reason_detail") or False][months[ml.id][1]] += outcome["amount"]
        stale = Item
        to_create = []
        for key in existing.keys() | wanted.keys():
            olds = list(existing.get(key, ()))
            for day, amount in wanted.get(key, {}).items():
                # an item of a closed month is never moved to another date: it stays what its month was (DL-090)
                item = next((old for old in olds if old.date == day), next((old for old in olds if old not in closed_items), None))
                if item:
                    olds.remove(item)
                    changes = {fname: value for fname, value in (("amount", amount), ("date", day)) if item[fname] != value}
                    if changes:
                        item.write(changes)
                else:
                    move_line_id, reason, detail = key
                    to_create.append({
                        "move_line_id": move_line_id, "reason": reason, "reason_detail": detail, "amount": amount,
                        "date": day, "user_id": Item._cmc_default_user(self.browse(move_line_id).company_id, reason),
                    })
            stale |= Item.concat(*olds)
        stale._cmc_retire()
        Item.create(to_create)

    def _cmc_rebuild_suite_lines(self):
        """Delete and create again the engine lines of these journal items, with the queue (forcing, approval,
        reclassification). The lines of a closed month stay as they are."""
        # why sudo: whoever forces, cancels or applies acts on analytic lines of other users
        self.sudo()._cmc_mark_excluded_revenue(reclassify=True)
        self.sudo()._cmc_rebuild_revenue_lines()
        lines = self.sudo()._cmc_engine_lines()._cmc_open_lines()
        if not lines:
            return
        outcomes = self._cmc_classify_gl(lines)
        # why sudo: whoever forces or approves acts on analytic lines of other users
        Analytic = self.env["account.analytic.line"].sudo().with_context(skip_analytic_sync=True, cmc_auto_classify=CMC_AUTO)
        Analytic.search([("move_line_id", "in", lines.ids), ("cmc_origin", "in", ["rule", "forced"])]).unlink()
        Analytic.create([vals for ml in lines for vals in ml._cmc_suite_line_vals(outcomes[ml.id])])
        lines._cmc_mark_excluded(outcomes)
        # the nature follows the mapping of the date on the lines the accountant distributed too
        Analytic.search([("move_line_id", "in", lines.ids), ("cmc_origin", "in", ["distribution"])])._cmc_auto_classify()
        lines._cmc_sync_queue(outcomes)

    # ------------------------------------------------------------------
    # readers: completeness, totals, reclassification (FS-0101 AC-03, FS-0106 AC-13/AC-15)
    # ------------------------------------------------------------------

    @api.model
    def _cmc_completeness(self, company, date_from, date_to):
        """[{"account_id", "amount", "status"}]: the profit and loss accounts moved in the period that have no valid
        mapping at the date of the movement; status unmapped / to_approve (exclusion) / proposed."""
        domain = Domain("account_id.account_type", "in", (*EXPENSE_TYPES, *REVENUE_TYPES))
        # DL-052/059/062: one path; a line counts in its stored month, at its reference date
        rows = [(account, day, balance) for (account, day), balance in self._cmc_window_balances(company, date_from, date_to, domain).items()]
        # why sudo: readers aggregate the CdG configuration inside the gate of _cmc_reader_scope
        Mapping = self.env["cmc.account.mapping"].sudo()
        accounts = self.env["account.account"].sudo().browse(list({account.id for account, _day, _balance in rows}))
        confirmed = Mapping._cmc_mappings_for(company, accounts)
        proposed = Mapping.search(
            Domain("company_id", "=", company.id) & Domain("account_id", "in", accounts.ids) & Domain("state", "=", "proposed")
        ).grouped("account_id")
        amounts = defaultdict(float)
        for account, day, balance in rows:
            mapping = Mapping._cmc_pick(confirmed.get(account.id, ()), day)
            if mapping and (mapping.outcome == "mapped" or mapping.approved):
                continue
            if mapping:
                status = "to_approve"
            elif Mapping._cmc_pick(proposed.get(account, ()), day):
                status = "proposed"
            else:
                status = "unmapped"
            sign = -1 if account.account_type in REVENUE_TYPES else 1
            amounts[account.id, status] += sign * balance
        return [{"account_id": account_id, "amount": amount, "status": status} for (account_id, status), amount in amounts.items()]

    @api.model
    def _cmc_classification_totals(self, company, date_from, date_to):
        """FS-0106 AC-15: the cost of the general ledger = classified + replaced + excluded + queue + deferred.

        One path (DL-059/062/090): every figure is read by the month its rows live in, a closed month from its photograph and the open
        month from the live plus the differences of the closed months that feed it (`_cmc_window_figures`)."""
        figures = self.env["cmc.gl.month.balance"]._cmc_window_figures(company, date_from, date_to, Domain("account_id.account_type", "in", EXPENSE_TYPES))
        excluded = defaultdict(float)
        for (_account, _day, reason), balance in figures["excluded"].items():
            excluded[reason] += balance
        replaced = excluded.pop("replaced", 0.0)
        gl_total, classified, queue, deferred = (sum(figures[comp].values()) for comp in ("photo", "classified", "queue", "deferred"))
        return {
            "gl_total": gl_total, "classified": classified, "replaced": replaced, "excluded": dict(excluded), "queue": queue,
            "deferred": deferred, "difference": gl_total - classified - replaced - sum(excluded.values()) - queue - deferred,
        }

    @api.model
    def _cmc_classification_gaps(self, company, date_from, date_to):
        """{account: AC-15 difference} of the accounts whose difference is not nil (what `_cmc_classification_totals` adds up)."""
        figures = self.env["cmc.gl.month.balance"]._cmc_window_figures(company, date_from, date_to, Domain("account_id.account_type", "in", EXPENSE_TYPES))
        gaps = defaultdict(float)
        for sign, comp in ((1, "photo"), (-1, "classified"), (-1, "queue"), (-1, "excluded"), (-1, "deferred")):
            for (account, _day, _reason), amount in figures[comp].items():
                gaps[account] += sign * amount
        return {account.with_company(company): gap for account, gap in gaps.items() if not company.currency_id.is_zero(gap)}

    def _update_analytic_distribution(self):
        """DL-221: the distribution rebuilt from the analytic lines holds only what a person decided, one sum per key (the core
        keeps one line per key, so monthly quotas would be lost, and would adopt the lines of the engine)."""
        if self.env.context.get("skip_analytic_sync"):
            return
        human = self._cmc_human_lines()
        for ml in self:
            distribution = defaultdict(float)
            for line in human.get(ml, ()):
                key = line._get_distribution_key()
                distribution[key] = distribution[key] - line.amount / ml.balance * 100 if ml.balance else 100
            ml.with_context(skip_analytic_sync=True).analytic_distribution = dict(distribution)

    def _cmc_stored_signature(self, suite, items, core):
        """What is stored for this journal item: engine lines, queue items, exclusion."""
        self.ensure_one()
        # the quotas of an accrued line add up to what the engine decides for the whole line (DL-095)
        parts = defaultdict(float)
        for line in suite:
            parts[next((line[fname].id for fname in line._get_plan_fnames() if line[fname]), False), line.cmc_rule_id.id, line.cmc_forcing_id.id] -= line.amount
        parts = [(*key, round(amount, 2)) for key, amount in parts.items()]
        queue = [(item.reason, item.reason_detail or False, round(item.amount, 2)) for item in items]
        excluded = next((line.cmc_exclusion_reason for line in core if line.cmc_excluded), False)
        return {"parts": sorted(parts, key=str), "queue": sorted(queue, key=str), "excluded": excluded}

    def _cmc_routed_signature(self, routed):
        parts = defaultdict(float)
        for line in routed:
            parts[next((line[fname].id for fname in line._get_plan_fnames() if line[fname]), False)] += line.amount
        return [(center, round(amount, 2)) for center, amount in parts.items()]

    @api.model
    def _cmc_desired_signature(self, outcomes):
        parts = defaultdict(float)
        for o in outcomes:
            if o["kind"] in ("rule", "forced"):
                parts[o["destination_id"], o.get("rule_id", 0), o.get("forcing_id", 0)] += o["amount"]
        parts = [(*key, round(amount, 2)) for key, amount in parts.items()]
        queue = [(o["reason"], o.get("reason_detail") or False, round(o["amount"], 2)) for o in outcomes if o["kind"] == "queue"]
        excluded = next((o["reason"] for o in outcomes if o["kind"] == "excluded"), False)
        return {"parts": sorted(parts, key=str), "queue": sorted(queue, key=str), "excluded": excluded}

    @api.model
    def _cmc_reclassify_diff(self, company, date_from, date_to):
        """[{move_line_id, amount, before, after, rule_id}] for the journal items of the open months whose stored
        classification is not what the engine says today; nothing is written, the reads are batched."""
        lines = self._cmc_window_lines(company, date_from, date_to, Domain("account_id.account_type", "in", EXPENSE_TYPES))
        lines = lines._cmc_engine_lines()._cmc_open_lines()
        # RN-038: the revenue has no queue and no rules: its exclusion (DL-107) and its routing (AD-205)
        window = self._cmc_window_lines(company, date_from, date_to, Domain("account_id.account_type", "in", REVENUE_TYPES))
        revenue, revenue_outcomes = window._cmc_revenue_outcomes(reclassify=True)
        routable = window._cmc_open_lines()
        routes = routable._cmc_revenue_routes(routable._cmc_route_targets(explicit=True))
        if not lines and not revenue and not routable:
            return []
        months = lines._cmc_reference_months()
        outcomes = self._cmc_classify_gl(lines) if lines else {}
        # why sudo: the diff is built for a Controller with no right on the analytic lines of others
        Analytic = self.env["account.analytic.line"].sudo()
        stored = Analytic.search([("move_line_id", "in", (lines | revenue | routable).ids)]).grouped("move_line_id")
        queued = self.env["cmc.unclassified.item"].sudo().search([("move_line_id", "in", lines.ids)]).grouped("move_line_id")
        Mapping = self.env["cmc.account.mapping"].sudo()
        mappings = Mapping._cmc_mappings_for(company, lines.account_id)
        labels = dict(self.env["cmc.unclassified.item"]._fields["reason"]._description_selection(self.env))
        changed = []
        for ml in lines:
            mapping = Mapping._cmc_pick(mappings.get(ml.account_id.id, ()), months[ml.id][1])
            nature = mapping.element_id if mapping.outcome == "mapped" else Mapping.browse().element_id
            ml_lines = stored.get(ml, Analytic.browse())
            suite = ml_lines.filtered(lambda line: line.cmc_origin in ("rule", "forced"))
            core = ml_lines - suite
            current = ml._cmc_stored_signature(suite, queued.get(ml, ()), core)
            wanted = self._cmc_desired_signature(outcomes[ml.id])
            # the nature follows the mapping of the date, also on the lines the accountant distributed
            stale_nature = bool(nature) and any(
                line.cmc_cost_element_id != nature for line in core if not line.cmc_excluded and not line.cmc_classified_manually
            )
            if current == wanted and not stale_nature:
                continue
            changed.append((ml, current, wanted, nature, next((o["rule_id"] for o in outcomes[ml.id] if o.get("rule_id")), False)))
        for ml in revenue | routable:
            ml_lines = stored.get(ml, Analytic.browse())
            core = ml_lines.filtered(lambda line: line.cmc_origin in ("distribution", "excluded"))
            flagged = next((line.cmc_exclusion_reason for line in core if line.cmc_excluded), False)
            routed = ml_lines.filtered(lambda line: line.cmc_origin == "revenue")
            outcome = routes.get(ml.id, ())
            nature = Mapping.browse().element_id.browse(next((o["element_id"] for o in outcome if o["element_id"]), False))
            current = {"parts": [], "queue": [], "excluded": flagged, "routed": ml._cmc_routed_signature(routed)}
            wanted = {
                "parts": [], "queue": [],
                "excluded": next((o["reason"] for o in revenue_outcomes[ml.id]), False) if ml in revenue else flagged,
                "routed": [(o["destination_id"], round(-o["amount"], 2)) for o in outcome],
            }
            stale_nature = bool(nature) and any(
                line.cmc_cost_element_id != nature for line in routed if not line.cmc_classified_manually
            )
            if current != wanted or stale_nature:
                changed.append((ml, current, wanted, nature, False))
        # names are read once for the whole preview, never per row
        states = [state for _ml, current, wanted, _nature, _rule in changed for state in (current, wanted)]
        names = {
            # why sudo: names of centers and rules shown in the preview, inside the gate above
            "dest": {a.id: a.display_name for a in self.env["account.analytic.account"].sudo().browse(
                list({part[0] for state in states for part in (*state["parts"], *state.get("routed", ()))})
            )},
            "rule": {r.id: r.code or r.name for r in self.env["cmc.classification.rule"].sudo().browse(
                list({part[1] for state in states for part in state["parts"] if part[1]})
            )},
        }
        return [
            {
                "move_line_id": ml.id, "amount": ml.balance, "rule_id": rule_id,
                "before": ml._cmc_describe(current, labels, names), "after": ml._cmc_describe(wanted, labels, names, nature=nature),
            }
            for ml, current, wanted, nature, rule_id in changed
        ]

    def _cmc_describe(self, state, labels, names, nature=None):
        """Readable text of a signature: where the cost goes, with the rule, or why it waits in the queue."""
        self.ensure_one()
        currency = self.company_currency_id
        texts = [
            "%s (%s) %s" % (
                names["dest"].get(dest_id, ""), names["rule"].get(rule_id) or self.env._("Forcing"),
                formatLang(self.env, amount, currency_obj=currency),
            )
            for dest_id, rule_id, _forcing, amount in state["parts"]
        ]
        texts += [
            self.env._(
                "%(center)s (Revenue routing) %(amount)s", center=names["dest"].get(dest_id, ""),
                amount=formatLang(self.env, amount, currency_obj=currency),
            )
            for dest_id, amount in state.get("routed", ())
        ]
        texts += [
            "%s %s" % (labels[reason], formatLang(self.env, amount, currency_obj=currency)) for reason, _detail, amount in state["queue"]
        ]
        if state["excluded"]:
            texts.append(self.env._("Excluded: %(reason)s", reason=state["excluded"]))
        if nature:
            texts.append(nature.display_name)
        return " | ".join(texts) or self.env._("Nothing")

    @api.model
    def _cmc_reclassify_apply(self, company, date_from, date_to, move_lines=None):
        """Classify again the journal items of the open months whose classification changed; returns them."""
        # why sudo: the Controller who applies has no accounting right; the readers above are gated
        env_lines = self.sudo()
        if move_lines is None:
            move_lines = env_lines.browse([row["move_line_id"] for row in env_lines._cmc_reclassify_diff(company, date_from, date_to)])
        move_lines._cmc_rebuild_suite_lines()
        return move_lines
