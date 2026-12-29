from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.cmc_account.models.account_move_line import EXPENSE_TYPES, REVENUE_TYPES, _ref_in_window
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

PNL_DOMAIN = Domain("account_id.account_type", "in", (*EXPENSE_TYPES, *REVENUE_TYPES))
# the figures FS-0106 AC-15 is made of, that the close photographs: the ledger and what it is split into (DL-090)
COMPONENTS = ("photo", "classified", "queue", "excluded", "deferred")
BASELINE = {comp: "baseline" if comp == "photo" else f"{comp}_baseline" for comp in COMPONENTS}
CARRIED = {comp: "carried" if comp == "photo" else f"{comp}_carried" for comp in COMPONENTS}
COLUMNS = tuple(column for comp in COMPONENTS for column in (comp, BASELINE[comp], CARRIED[comp]))
SUMS = [f"{column}:sum" for column in COLUMNS]
# the analytic lines that still belong to the ledger: accounting detached them from a closed month, or reversed them
GL_ROWS = Domain("move_line_id", "!=", False) | Domain("cmc_reversal_id", "!=", False) | Domain("cmc_competence_date", "!=", False)


def _on_general_account(domain):
    """The domain of a journal item on `account_id`, read on the general account of an analytic line."""
    return domain.map_conditions(lambda cond: Domain("general_" + cond.field_expr, cond.operator, cond.value))


def _is_zero(value):
    return not round(value or 0.0, 4)


class CmcGlMonthBalance(models.Model):
    """DL-076/090: the figures of a closed Actual month, saved at the close. System rows: the engine writes them."""

    _name = "cmc.gl.month.balance"
    _description = "CdG Photograph of the General Ledger"
    _order = "month, account_id, day"

    company_id = fields.Many2one("res.company", required=True, index=True, ondelete="cascade")
    month = fields.Date(required=True, index=True, help="First day of the month the row belongs to.")
    account_id = fields.Many2one("account.account", required=True, ondelete="cascade")
    day = fields.Date(required=True, help="Reference date: the key `_cmc_window_balances` returns; a carried difference keeps the day of its closed month (DL-079).")
    photo = fields.Float(digits=(16, 4), default=0.0, help="What the closed month shows, written at the close.")
    baseline = fields.Float(digits=(16, 4), default=0.0, help="Where the differences of the month are counted from: live + carried when it is absorbed.")
    carried = fields.Float(digits=(16, 4), default=0.0, help="A difference made fixed on this month when a month is reopened.")
    classified = fields.Float(digits=(16, 4), default=0.0)
    classified_baseline = fields.Float(digits=(16, 4), default=0.0)
    classified_carried = fields.Float(digits=(16, 4), default=0.0)
    queue = fields.Float(digits=(16, 4), default=0.0)
    queue_baseline = fields.Float(digits=(16, 4), default=0.0)
    queue_carried = fields.Float(digits=(16, 4), default=0.0)
    excluded = fields.Float(digits=(16, 4), default=0.0)
    excluded_baseline = fields.Float(digits=(16, 4), default=0.0)
    excluded_carried = fields.Float(digits=(16, 4), default=0.0)
    deferred = fields.Float(digits=(16, 4), default=0.0, help="Cost of the month that the accrual moves to other months (negative: the quota that arrives).")
    deferred_baseline = fields.Float(digits=(16, 4), default=0.0)
    deferred_carried = fields.Float(digits=(16, 4), default=0.0)
    exclusion_reason = fields.Char(help="Code of the reason of the exclusion that the excluded figures of the row come from.")

    _month_account_day_uniq = models.UniqueIndex("(company_id, month, account_id, day)")

    # ---- live figures ----------------------------------------------------------------------------

    @api.model
    def _cmc_live(self, company, domain, month_from, month_to, day_from=None):
        """{component: {(month, account, day, reason): amount}} of the live figures, one read per component and range.

        Months before `day_from` are read without the day (DL-081): their day is None. Classified = the analytic lines that belong to
        the ledger, queue = the active items, both by the month of their date; excluded = the ledger of the accounts under an approved
        exclusion by the mapping of the day, the only component with a `reason`. Cost sign: a cost is positive."""
        live = {comp: defaultdict(float) for comp in COMPONENTS}
        for (month, account, day), balance in self.env["account.move.line"]._cmc_live_by_month(company, domain, month_from, month_to, day_from).items():
            live["photo"][month, account, day, False] += balance
        high = month_end(month_to)
        company_domain = Domain("company_id", "=", company.id)
        # why sudo: the figures are aggregates of the CdG lines and queue, read inside the gate of `_cmc_reader_scope`
        classified = company_domain & Domain("cmc_excluded", "=", False) & GL_ROWS & _on_general_account(domain) & Domain("date", "<=", high)
        for month, account, day, amount in self._cmc_read_dated(self.env["account.analytic.line"].sudo(), classified, "general_account_id", month_from, day_from):
            live["classified"][month, account, day, False] -= amount
        queue = company_domain & domain & Domain("date", "<=", high)
        for month, account, day, amount in self._cmc_read_dated(self.env["cmc.unclassified.item"].sudo(), queue, "account_id", month_from, day_from):
            live["queue"][month, account, day, False] += amount
        for month, account, day, amount in self._cmc_read_deferred(company, domain, month_from, month_to, day_from):
            live["deferred"][month, account, day, False] += amount
        if excluding := self._cmc_exclusions(company):
            ledger = self.env["account.move.line"]._cmc_live_by_month(
                company, domain & Domain("account_id", "in", [account.id for account in excluding]), month_from, month_to
            )
            live["excluded"].update(self._cmc_exclude(excluding, ledger))
        return live

    @api.model
    def _cmc_read_dated(self, model, domain, account_field, month_from, day_from):
        """[(month, account, day or None, amount)] by the date, in two reads whatever the data (constant queries, like the ledger)."""
        daily_from = day_from or month_from
        rows = []
        if day_from and month_from:
            for month, account, amount in model._read_group(
                domain & Domain("date", ">=", month_from) & Domain("date", "<", daily_from), ["date:month", account_field], ["amount:sum"]
            ):
                rows.append((month, account, None, amount))
        for day, account, amount in model._read_group(domain & Domain("date", ">=", daily_from) if daily_from else domain, ["date:day", account_field], ["amount:sum"]):
            rows.append((month_start(day), account, day, amount))
        return rows

    @api.model
    def _cmc_read_deferred(self, company, domain, month_from, month_to, day_from):
        """[(month, account, day or None, amount)] of the accrual (DL-097), in ONE read of the quotas whatever their number: +cost at the
        reference date of a quota dated in another month (what the month defers), -cost at the date of the quota (what arrives)."""
        high = month_end(month_to)
        quotas = (
            Domain("company_id", "=", company.id) & Domain("cmc_reference_date", "!=", False) & Domain("cmc_excluded", "=", False) & GL_ROWS & _on_general_account(domain)
            & (Domain("date", "<=", high) | Domain("cmc_reference_date", "<=", high))
        )
        if month_from:
            quotas &= Domain("date", ">=", month_from) | Domain("cmc_reference_date", ">=", month_from)
        rows = []
        # why sudo: aggregates of the CdG lines, read inside the gate of `_cmc_reader_scope`
        for day, reference, account, amount in self.env["account.analytic.line"].sudo()._read_group(
            quotas, ["date:day", "cmc_reference_date:day", "general_account_id"], ["amount:sum"]
        ):
            if month_start(day) != month_start(reference):
                rows += [(month_start(reference), account, reference, -amount), (month_start(day), account, day, amount)]
        # months before `day_from` are read without the day (DL-081)
        return [
            (month, account, None if day_from and month < day_from else day, amount)
            for month, account, day, amount in rows if (not month_from or month >= month_from) and month <= month_to
        ]

    @api.model
    def _cmc_exclusions(self, company):
        """{account: approved exclusions, oldest first} of the company: one search, none without a mapping (DL-035)."""
        # why sudo: the mappings are CdG data, read inside the gate of the readers
        if not company.sudo().cmc_mapping_count:
            return {}
        return self.env["cmc.account.mapping"].sudo().search([
            ("company_id", "=", company.id), ("state", "=", "confirmed"), ("outcome", "=", "excluded"), ("approved", "=", True),
        ], order="date_from").grouped("account_id")

    @api.model
    def _cmc_exclude(self, excluding, ledger):
        """{(month, account, day, reason): balance} of the ledger {(month, account, day): balance} that an approved exclusion covers."""
        excluded = {}
        for (month, account, day), balance in ledger.items():
            for mapping in excluding.get(account, ()):
                if mapping.date_from <= day <= (mapping.date_to or day):
                    excluded[month, account, day, mapping.exclusion_reason] = balance
                    break
        return excluded

    # ---- reading ---------------------------------------------------------------------------------

    @api.model
    def _cmc_window_figures(self, company, date_from, date_to, domain):
        """{component: {(account, day, reason): amount}} of the posted figures that live in the window (DL-062/076/090).

        A closed month reads its photograph; an open month the live plus its carried, plus per component the difference
        (live + carried - baseline) of every closed month whose first open month it is, keyed at the first day of that month. The ledger is
        keyed by the reference day, the other components by the day of their rows. `domain` is on `account_id` (it filters the rows too).
        Constant queries whatever the number of closed months and days."""
        scope = self.env["account.move.line"]._cmc_reader_scope(company)
        Balance = scope.env["cmc.gl.month.balance"]
        first_open = scope.env["cmc.control.period"]._cmc_first_open_months(company)
        from_month = month_start(date_from) if date_from else None
        feeders = {closed: month for closed, month in first_open.items() if _ref_in_window(month, date_from, date_to)}
        low = min([from_month, *feeders]) if from_month else None
        live = Balance._cmc_live(company, domain, low, date_to, from_month)
        photo_domain = Domain("company_id", "=", company.id) & Domain("month", "<=", date_to) & domain
        rows = Balance._read_group(
            photo_domain & Domain("month", ">=", from_month) if from_month else photo_domain, ["month:day", "account_id", "day:day", "exclusion_reason"], SUMS
        )
        if from_month:
            # always run (constant queries); the months that only feed the window are read by month and account, without the day (DL-081)
            feeding = Balance._read_group(
                photo_domain & Domain("month", ">=", low) & Domain("month", "<", from_month), ["month:day", "account_id", "exclusion_reason"], SUMS
            )
            rows += [(month, account, None, reason, *values) for month, account, reason, *values in feeding]
        sums = {comp: defaultdict(float) for comp in COMPONENTS}
        diffs = {comp: defaultdict(float) for comp in COMPONENTS}

        def counts(month, day):
            # a carried row keeps the day of the closed month it comes from (DL-079): it counts where it arrives
            return (not from_month or month >= from_month) and month <= date_to and _ref_in_window(day if month_start(day) == month else month, date_from, date_to)

        for comp, items in live.items():
            for (month, account, day, reason), amount in items.items():
                if month in feeders:
                    diffs[comp][month, account, reason] += amount
                if month not in first_open and counts(month, day):
                    sums[comp][account, day, reason] += amount
        for month, account, day, reason, *values in rows:
            for index, comp in enumerate(COMPONENTS):
                photographed, baseline, carried = (value or 0.0 for value in values[3 * index:3 * index + 3])
                key_reason = (reason or False) if comp == "excluded" else False
                if month in feeders:
                    diffs[comp][month, account, key_reason] += carried - baseline
                if counts(month, day):
                    sums[comp][account, day, key_reason] += photographed if month in first_open else carried
        for comp, items in diffs.items():
            for (closed, account, reason), amount in items.items():
                # a difference that is nil is no row: the readers list the accounts that moved. Its key day is the closed month's (DL-079)
                if not _is_zero(amount):
                    sums[comp][account, closed, reason] += amount
        return sums

    # ---- writing the rows ------------------------------------------------------------------------

    def _cmc_upsert(self, company, values, add=False):
        """Merge `values` {(month, account, day): {column: value}} into the rows of the company, adding to them when `add`; a row with
        nothing in it is not created, a value that does not change is not written. `exclusion_reason` is stored along."""
        if not values:
            return
        rows = {
            (row.month, row.account_id, row.day): row for row in self.search(
                Domain("company_id", "=", company.id) & Domain("month", "in", list({key[0] for key in values}))
                & Domain("account_id", "in", list({key[1].id for key in values})) & Domain("day", "in", list({key[2] for key in values}))
            )
        }
        to_create = []
        for key, vals in values.items():
            reason = vals.get("exclusion_reason")
            numbers = {column: value for column, value in vals.items() if column != "exclusion_reason"}
            if row := rows.get(key):
                changes = {
                    column: (row[column] or 0.0) + value if add else value for column, value in numbers.items()
                    if not _is_zero(value if add else value - (row[column] or 0.0))
                }
                if reason and reason != row.exclusion_reason:
                    changes["exclusion_reason"] = reason
                if changes:
                    row.write(changes)
            elif not all(_is_zero(value) for value in numbers.values()):
                month, account, day = key
                to_create.append({"company_id": company.id, "month": month, "account_id": account.id, "day": day, "exclusion_reason": reason or False, **numbers})
        self.create(to_create)

    @staticmethod
    def _cmc_pack(month, parts, fill=()):
        """{(month, account, day): {column: value, "exclusion_reason": reason}} from [(column, {(account, day, reason): value})]."""
        packed = defaultdict(lambda: dict.fromkeys(fill, 0.0))
        for column, items in parts:
            for (account, day, reason), value in items.items():
                vals = packed[month, account, day]
                vals[column] = vals.get(column, 0.0) + value
                if reason and not _is_zero(value):
                    vals["exclusion_reason"] = reason
        return packed

    def _cmc_state(self, company, months):
        """(live, rows) for `months`: live {component: {(month, account, day, reason): amount}}, rows {(month, account, day): row}."""
        live = self._cmc_live(company, PNL_DOMAIN, min(months), max(months))
        live = {comp: {key: amount for key, amount in items.items() if key[0] in months} for comp, items in live.items()}
        rows = {
            (row.month, row.account_id, row.day): row
            for row in self.search([("company_id", "=", company.id), ("month", "in", list(months))])
        }
        return live, rows

    def _cmc_diffs(self, feeders, live, rows):
        """{component: {(account, closed month, reason): live + carried - baseline}} for the closed months in `feeders`."""
        diffs = {comp: defaultdict(float) for comp in COMPONENTS}
        for comp, items in live.items():
            for (month, account, _day, reason), amount in items.items():
                if month in feeders:
                    diffs[comp][account, month, reason] += amount
        for (month, account, _day), row in rows.items():
            if month in feeders:
                for comp in COMPONENTS:
                    diffs[comp][account, month, (row.exclusion_reason or False) if comp == "excluded" else False] += row[CARRIED[comp]] - row[BASELINE[comp]]
        return diffs

    def _cmc_add_diffs(self, company, diffs, columns, target=None):
        """Add the non-nil `diffs` {component: {(account, closed month, reason): value}} to `columns` of the row (account, first day of the closed
        month): of the closed month itself (its baseline, RN-026) or of `target`, the first open month (its carried, DL-079)."""
        values = defaultdict(dict)
        for comp, items in diffs.items():
            for (account, closed, reason), value in items.items():
                if not _is_zero(value):
                    vals = values[target or closed, account, closed]
                    vals[columns[comp]] = vals.get(columns[comp], 0.0) + value
                    if reason:
                        vals["exclusion_reason"] = reason
        self._cmc_upsert(company, values, add=True)

    # ---- engine ----------------------------------------------------------------------------------

    def _cmc_take_photo(self, periods):
        """At the close of each Actual month, before its state changes, every component: photo = what the month reads (live + carried
        + the differences of the closed months that arrive in it), baseline = its own live + carried; the closed months that fed it
        count their differences from now (DL-076, RN-026, DL-090)."""
        # why sudo: the rows are system data, written by the engine for whoever closes
        Balance = self.sudo()
        for period in periods.filtered(lambda p: not p.version_id).sorted("date"):
            company, month = period.company_id, period.date
            first_open = Balance.env["cmc.control.period"]._cmc_first_open_months(company)
            feeders = {closed for closed, target in first_open.items() if target == month}
            # the feeders are read by month and account, never by day (DL-081, RN-026)
            live = Balance._cmc_live(company, PNL_DOMAIN, min({month, *feeders}), month, day_from=month)
            diffs = Balance._cmc_diffs(feeders, live, {})
            for closed, account, reason, *values in Balance._read_group(
                [("company_id", "=", company.id), ("month", "in", list(feeders))], ["month:day", "account_id", "exclusion_reason"], SUMS
            ):
                for index, comp in enumerate(COMPONENTS):
                    _photographed, baseline, carried = (value or 0.0 for value in values[3 * index:3 * index + 3])
                    diffs[comp][account, closed, (reason or False) if comp == "excluded" else False] += carried - baseline
            own = {comp: defaultdict(float) for comp in COMPONENTS}
            for comp, items in live.items():
                for (m, account, day, reason), amount in items.items():
                    if m == month:
                        own[comp][account, day, reason] += amount
            for row in Balance.search([("company_id", "=", company.id), ("month", "=", month)]):
                for comp in COMPONENTS:
                    own[comp][row.account_id, row.day, (row.exclusion_reason or False) if comp == "excluded" else False] += row[CARRIED[comp]]
            parts = []
            for comp in COMPONENTS:
                photo = defaultdict(float, own[comp])
                for (account, _closed, reason), amount in diffs[comp].items():
                    photo[account, month, reason] += amount
                parts += [(comp, photo), (BASELINE[comp], own[comp])]
            Balance._cmc_upsert(company, Balance._cmc_pack(month, parts, fill=[column for column, _items in parts]))
            Balance._cmc_add_diffs(company, diffs, BASELINE)

    def _cmc_release(self, periods):
        """At the reopening of each Actual month, before its state changes: the differences still pending on it and on the closed months
        that arrive in the same first open month become `carried` there, per component; the month keeps reading its photograph
        (carried = photo - live) and from then on the live (DL-076, DL-090)."""
        # why sudo: the rows are system data, written by the engine for whoever reopens
        Balance = self.sudo()
        baselines = [BASELINE[comp] for comp in COMPONENTS]
        for period in periods.filtered(lambda p: not p.version_id).sorted("date", reverse=True):
            company, month = period.company_id, period.date
            first_open = Balance.env["cmc.control.period"]._cmc_first_open_months(company)
            target = first_open.get(month)
            if not target:
                continue
            pending = {closed for closed, first in first_open.items() if first == target and closed <= month}
            live, rows = Balance._cmc_state(company, pending)
            diffs = Balance._cmc_diffs(pending, live, rows)
            now = {comp: defaultdict(float) for comp in COMPONENTS}
            reasons = {}
            for comp, items in live.items():
                for (m, account, day, reason), amount in items.items():
                    now[comp][m, account, day] += amount
                    if reason:
                        reasons[m, account, day] = reason
            values = defaultdict(dict)
            for key in {key for items in now.values() for key in items} | rows.keys():
                m = key[0]
                row = rows.get(key)
                if m == month:
                    # the month itself: what it reads now becomes fixed (carried = photo - live), the rest is live
                    values[key] = {column: 0.0 for column in baselines}
                    for comp in COMPONENTS:
                        values[key].update({comp: 0.0, CARRIED[comp]: (row[comp] if row else 0.0) - now[comp][key]})
                    if not row and key in reasons:
                        values[key]["exclusion_reason"] = reasons[key]
                else:
                    # a closed month that stays closed counts its differences from now: baseline = live + carried
                    values[key] = {BASELINE[comp]: now[comp][key] + (row[CARRIED[comp]] if row else 0.0) for comp in COMPONENTS}
            Balance._cmc_upsert(company, values)
            Balance._cmc_add_diffs(company, diffs, CARRIED, target=target)
            Balance.search([("company_id", "=", company.id), ("month", "=", month)]).filtered(
                lambda row: all(_is_zero(row[column]) for column in COLUMNS)
            ).unlink()

    def _cmc_photograph_closed_months(self, refill=False):
        """Install and upgrade: every closed Actual month without rows is photographed from the live reading (DL-077). `refill`: the
        months photographed before DL-090 get their classified, queue and excluded figures too, the ledger they hold stays."""
        # why sudo: the rows are system data, written by the engine
        Balance = self.sudo()
        periods = Balance.env["cmc.control.period"].search([("state", "=", "closed"), ("version_id", "=", False)])
        done = {(company.id, month) for company, month in Balance._read_group([], ["company_id", "month:day"])}
        for company, company_periods in periods.grouped("company_id").items():
            months = {p.date for p in company_periods}
            new = {month for month in months if (company.id, month) not in done}
            wanted = months if refill else new
            if not wanted:
                continue
            live = Balance._cmc_live(company, PNL_DOMAIN, min(wanted), max(wanted))
            ledger = {(month, account, day): amount for (month, account, day, _reason), amount in live["photo"].items() if month in new}
            # a month photographed before holds its ledger: the exclusions are read on it, like the readers did
            for row in Balance.search([("company_id", "=", company.id), ("month", "in", list(wanted - new))]):
                ledger[row.month, row.account_id, row.day] = row.photo
            live["excluded"] = Balance._cmc_exclude(Balance._cmc_exclusions(company), ledger)
            values = defaultdict(dict)
            for comp, items in live.items():
                for (month, account, day, reason), amount in items.items():
                    if month in wanted and (comp != "photo" or month in new):
                        vals = values[month, account, day]
                        vals.update({comp: amount, BASELINE[comp]: amount})
                        if reason:
                            vals["exclusion_reason"] = reason
            Balance._cmc_upsert(company, values)
