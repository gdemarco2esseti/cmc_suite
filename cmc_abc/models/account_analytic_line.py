from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_activity_id = fields.Many2one(
        "cmc.abc.activity",
        string="ABC Activity",
        index=True,
        check_company=True,
        help="Activity whose resource cost pool this line contributes to.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        fnames = self._get_plan_fnames()
        ids_of = [[] if vals.get("cmc_activity_id") else [vals[fname] for fname in fnames if vals.get(fname)] for vals in vals_list]
        activity_of = self._cmc_account_activities([account for ids in ids_of for account in ids]) if any(ids_of) else {}
        if activity_of:
            vals_list = [dict(vals) for vals in vals_list]
            for vals, ids in zip(vals_list, ids_of):
                day = fields.Date.to_date(vals.get("date")) or fields.Date.context_today(self)
                activity = self._cmc_pick_activity(activity_of, ids, vals.get("company_id") or self.env.company.id, day)
                if activity:
                    vals["cmc_activity_id"] = activity.id
        return super().create(vals_list)

    def write(self, vals):
        fnames = self._get_plan_fnames()
        if "cmc_activity_id" in vals or not vals.keys() & set(fnames):
            return super().write(vals)
        before = {line.id: [line[fname].id for fname in fnames if line[fname]] for line in self}
        res = super().write(vals)
        after = {line.id: [line[fname].id for fname in fnames if line[fname]] for line in self}
        activity_of = self._cmc_account_activities([account for ids in (*before.values(), *after.values()) for account in ids])
        if not activity_of:
            return res
        changes = defaultdict(list)
        for line in self:
            current = line.cmc_activity_id
            # why: an activity written by hand stays; one that came from the account follows the account
            if current and current.sudo().analytic_account_id.id not in before[line.id]:
                continue
            activity = self._cmc_pick_activity(activity_of, after[line.id], line.company_id.id, line.date)
            if activity.id != current.id:
                changes[activity.id].append(line.id)
        for activity_id, ids in changes.items():
            super(AccountAnalyticLine, self.browse(ids)).write({"cmc_activity_id": activity_id})
        return res

    @api.model
    def _cmc_account_activities(self, account_ids):
        """{analytic account id: activities (of any version) carrying it}."""
        # why sudo: the mapping is configuration, applied whoever writes the line
        activities = self.env["cmc.abc.activity"].sudo().search([("analytic_account_id", "in", account_ids)])
        return {account.id: group for account, group in activities.grouped("analytic_account_id").items()}

    @api.model
    def _cmc_pick_activity(self, activity_of, account_ids, company_id, day):
        """The activity of the accounts of a line: the version in force on its date, approved first, then taken back to
        the oldest version still on the same account, so that every later version reaches it by origin (DL-376)."""
        empty = self.env["cmc.abc.activity"].sudo()
        for account_id in account_ids:
            found = activity_of.get(account_id, empty).filtered(lambda a: a.company_id.id in (False, company_id))
            if not found:
                continue
            activity = max(found, key=lambda a: (
                bool(a.model_id) and a.model_id.date_from <= day <= a.model_id.date_to, a.model_id.state == "approved", a.id))
            while activity.origin_id.analytic_account_id.id == account_id:
                activity = activity.origin_id
            return activity
        return empty

    @api.model
    def _cmc_hour_domain(self):
        """The hour lines: a quantity of time that is neither a journal item nor a relocation."""
        hour = self.env.ref("uom.product_uom_hour")
        # why sudo: units are configuration
        units = self.env["uom.uom"].sudo().with_context(active_test=False).search([("id", "child_of", hour.id)])
        domain = Domain("product_uom_id", "in", units.ids) & Domain("cmc_is_relocation", "!=", True)
        if "move_line_id" in self._fields:
            domain &= Domain("move_line_id", "=", False)
        return domain

    def _cmc_cost_by_center(self, domain, groupby):
        """``_cmc_cost_read_group`` where the "cmc_center_id" key is the CMC center of the line, whatever plan
        column holds it (``account_id`` may be a project); lines without a center fall in an empty recordset."""
        index = groupby.index("cmc_center_id")
        columns = self._get_plan_fnames()
        keys = [*groupby[:index], *columns, *groupby[index + 1:]]
        merged = defaultdict(float)
        for *row, cost in self._cmc_cost_read_group(domain, keys):
            accounts = row[index:index + len(columns)]
            center = next((acc for acc in accounts if acc.cmc_center_type or acc.cmc_is_period), accounts[0].browse())
            merged[(*row[:index], center, *row[index + len(columns):])] += cost
        return [(*key, cost) for key, cost in merged.items()]

    def _cmc_activity_pool_groups(self, date_from=False, date_to=False, company=False, extra=Domain.TRUE):
        """[(activity, center, cost element, behavior, pool cost (net, may be negative))] aggregated
        directly on the tag column. The activity tag is a single column on the line
        (unlike a cost center, which can live on any analytic plan column: see ``_cmc_cost_by_center``)."""
        domain = [("cmc_activity_id", "!=", False), ("cmc_excluded", "=", False)]
        if company:
            domain.append(("company_id", "in", [False] + company.ids))
        if date_from:
            domain.append(("date", ">=", date_from))
        if date_to:
            domain.append(("date", "<=", date_to))
        # why sudo: a certified pool must not depend on who presses Compute
        # (timesheet rules hide other users' lines); the company domain is the scope
        lines = self.sudo() if company else self
        domain = Domain(domain) & ~self._cmc_figurative_domain() & extra  # AD-207
        return lines._cmc_cost_by_center(domain, ["cmc_activity_id", "cmc_center_id", "cmc_cost_element_id", "cmc_behavior"])

    def _cmc_activity_pools(self, date_from=False, date_to=False, company=False):
        """{activity_id: pool cost (net, may be negative)}."""
        pools = defaultdict(float)
        for activity, _center, _element, _behavior, cost in self._cmc_activity_pool_groups(date_from, date_to, company):
            pools[activity.id] += cost
        return dict(pools)
