from collections import defaultdict

from odoo import fields, models
from odoo.fields import Domain

from odoo.addons.cmc_account.models.account_move_line import EXPENSE_TYPES, REVENUE_TYPES

PNL_DOMAIN = Domain("account_id.account_type", "in", (*EXPENSE_TYPES, *REVENUE_TYPES))
VALUES = ("photo", "baseline", "carried")


class CmcGlMonthBalance(models.Model):
    """DL-076: the general ledger of a closed Actual month, saved at the close. System rows: the engine writes them."""

    _name = "cmc.gl.month.balance"
    _description = "CdG Photograph of the General Ledger"
    _order = "month, account_id, day"

    company_id = fields.Many2one("res.company", required=True, index=True, ondelete="cascade")
    month = fields.Date(required=True, index=True, help="First day of the month the row belongs to.")
    account_id = fields.Many2one("account.account", required=True, ondelete="cascade")
    day = fields.Date(required=True, help="Reference date: the key `_cmc_window_balances` returns; a carried difference keeps the day of its closed month (DL-079).")
    photo = fields.Float(digits=(16, 4), help="What the closed month shows, written at the close.")
    baseline = fields.Float(digits=(16, 4), help="Where the differences of the month are counted from: live + carried when it is absorbed.")
    carried = fields.Float(digits=(16, 4), help="A difference made fixed on this month when a month is reopened.")

    _month_account_day_uniq = models.UniqueIndex("(company_id, month, account_id, day)")

    # ---- engine ----------------------------------------------------------------------------------

    def _cmc_upsert(self, company, month, values, add=False):
        """Merge `values` {(account, day): {field: value}} into the rows of (company, month), adding to them when `add`;
        all-zero rows are not created."""
        rows = {(row.account_id, row.day): row for row in self.search([("company_id", "=", company.id), ("month", "=", month)])}
        to_create = []
        for (account, day), vals in values.items():
            if row := rows.get((account, day)):
                row.write({name: row[name] + value for name, value in vals.items()} if add else vals)
            elif any(round(value, 4) for value in vals.values()):
                to_create.append({"company_id": company.id, "month": month, "account_id": account.id, "day": day, **vals})
        self.create(to_create)

    def _cmc_state(self, company, months):
        """(live, rows) for `months`: live {(month, account, day): balance}, rows {(month, account, day): row}."""
        Move = self.env["account.move.line"]
        live = Move._cmc_live_by_month(company, PNL_DOMAIN, min(months), max(months))
        rows = {
            (row.month, row.account_id, row.day): row
            for row in self.search([("company_id", "=", company.id), ("month", "in", list(months))])
        }
        return {key: value for key, value in live.items() if key[0] in months}, rows

    def _cmc_diffs(self, feeders, live, rows):
        """{(account, closed month): live + carried - baseline} for the closed months in `feeders`."""
        diffs = defaultdict(float)
        for (month, account, _day), balance in live.items():
            if month in feeders:
                diffs[account, month] += balance
        for (month, account, _day), row in rows.items():
            if month in feeders:
                diffs[account, month] += row.carried - row.baseline
        return diffs

    def _cmc_absorb(self, company, month, live, rows):
        """Closed `month` counts its differences from now: baseline = live + carried, per (account, day)."""
        keys = {key for key in live if key[0] == month} | {key for key in rows if key[0] == month}
        values = {
            (account, day): {"baseline": live.get((month, account, day), 0.0) + (rows[month, account, day].carried if (month, account, day) in rows else 0.0)}
            for _month, account, day in keys
        }
        self._cmc_upsert(company, month, values)

    def _cmc_feeder_diffs(self, company, month, feeders):
        """({(account, closed month): live + carried - baseline}, {(account, day): live + carried of `month`}, live of
        `month`): the feeders are read by month and account, never by day (DL-081, RN-026)."""
        live = self.env["account.move.line"]._cmc_live_by_month(company, PNL_DOMAIN, min({month, *feeders}), month, day_from=month)
        diffs = defaultdict(float)
        for (m, account, _day), balance in live.items():
            if m in feeders:
                diffs[account, m] += balance
        for m, account, carried, baseline in self._read_group(
            [("company_id", "=", company.id), ("month", "in", list(feeders))], ["month:day", "account_id"], ["carried:sum", "baseline:sum"]
        ):
            diffs[account, m] += carried - baseline
        return diffs, live

    def _cmc_add_baseline(self, company, diffs):
        """RN-026: a non-nil difference of a closed month is added to the baseline of its row (account, first day of the month)."""
        diffs = {key: value for key, value in diffs.items() if round(value, 4)}
        rows = self.browse()
        if diffs:
            rows = self.search(Domain.OR(
                [Domain("company_id", "=", company.id) & Domain("month", "=", month) & Domain("day", "=", month) for month in {m for _a, m in diffs}]
            ))
        by_key = {(row.account_id, row.month): row for row in rows}
        to_create = []
        for (account, month), value in diffs.items():
            if row := by_key.get((account, month)):
                row.baseline += value
            else:
                to_create.append({"company_id": company.id, "month": month, "account_id": account.id, "day": month, "baseline": value})
        self.create(to_create)

    def _cmc_take_photo(self, periods):
        """At the close of each Actual month, before its state changes: photo = what the month reads (live + carried +
        the differences of the closed months that arrive in it), baseline = its own live + carried; the closed months
        that fed it count their differences from now (DL-076, RN-026)."""
        # why sudo: the rows are system data, written by the engine for whoever closes
        Balance = self.sudo()
        for period in periods.filtered(lambda p: not p.version_id).sorted("date"):
            company, month = period.company_id, period.date
            first_open = Balance.env["cmc.control.period"]._cmc_first_open_months(company)
            feeders = {closed for closed, target in first_open.items() if target == month}
            diffs, live = Balance._cmc_feeder_diffs(company, month, feeders)
            own = defaultdict(float)
            for (m, account, day), balance in live.items():
                if m == month:
                    own[account, day] += balance
            for row in Balance.search([("company_id", "=", company.id), ("month", "=", month)]):
                own[row.account_id, row.day] += row.carried
            photo = defaultdict(float, own)
            for (account, _closed), balance in diffs.items():
                photo[account, month] += balance
            Balance._cmc_upsert(company, month, {
                key: {"photo": photo.get(key, 0.0), "baseline": own.get(key, 0.0)} for key in photo.keys() | own.keys()
            })
            Balance._cmc_add_baseline(company, diffs)

    def _cmc_release(self, periods):
        """At the reopening of each Actual month, before its state changes: the differences still pending on it and on the
        closed months that arrive in the same first open month become `carried` there; the month keeps reading its
        photograph (carried = photo - live) and from then on the live (DL-076)."""
        # why sudo: the rows are system data, written by the engine for whoever reopens
        Balance = self.sudo()
        for period in periods.filtered(lambda p: not p.version_id).sorted("date", reverse=True):
            company, month = period.company_id, period.date
            first_open = Balance.env["cmc.control.period"]._cmc_first_open_months(company)
            target = first_open.get(month)
            if not target:
                continue
            pending = {closed for closed, first in first_open.items() if first == target and closed <= month}
            live, rows = Balance._cmc_state(company, pending)
            carried = defaultdict(float)
            # the difference keeps the first day of the closed month it comes from (DL-079): the mapping of that month
            for (account, closed), balance in Balance._cmc_diffs(pending, live, rows).items():
                carried[account, closed] += balance
            for closed in pending - {month}:
                Balance._cmc_absorb(company, closed, live, rows)
            own = {key: row for key, row in rows.items() if key[0] == month}
            keys = {key[1:] for key in own} | {key[1:] for key in live if key[0] == month}
            Balance._cmc_upsert(company, month, {
                (account, day): {
                    "carried": (own[month, account, day].photo if (month, account, day) in own else 0.0) - live.get((month, account, day), 0.0),
                    "photo": 0.0, "baseline": 0.0,
                }
                for account, day in keys
            })
            Balance._cmc_upsert(company, target, {key: {"carried": value} for key, value in carried.items()}, add=True)
            Balance.search([("company_id", "=", company.id), ("month", "=", month)]).filtered(
                lambda row: not any(round(row[name], 4) for name in VALUES)
            ).unlink()

    def _cmc_photograph_closed_months(self):
        """Install and upgrade: every closed Actual month without rows is photographed from the live reading (DL-077)."""
        # why sudo: the rows are system data, written by the engine
        Balance = self.sudo()
        periods = Balance.env["cmc.control.period"].search([("state", "=", "closed"), ("version_id", "=", False)])
        done = {(company.id, month) for company, month in Balance._read_group([], ["company_id", "month:day"])}
        for company, company_periods in periods.grouped("company_id").items():
            months = {p.date for p in company_periods if (company.id, p.date) not in done}
            if not months:
                continue
            live = Balance.env["account.move.line"]._cmc_live_by_month(company, PNL_DOMAIN, min(months), max(months))
            by_month = defaultdict(dict)
            for (month, account, day), balance in live.items():
                if month in months:
                    by_month[month][account, day] = {"photo": balance, "baseline": balance}
            for month, values in by_month.items():
                Balance._cmc_upsert(company, month, values)
