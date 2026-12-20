from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class AccountAnalyticAccount(models.Model):
    _name = "account.analytic.account"
    _inherit = ["account.analytic.account", "cmc.attribute.mixin"]
    # NB: deliberately no _parent_name override — retargeting child_of /
    # parent_of for every reader of this core model buys nothing here
    # (no _parent_store, and the suite never queries the CMC hierarchy);
    # _check_cmc_center_cycle below guards the recursion explicitly.

    cmc_center_type = fields.Selection(
        selection=[
            ("auxiliary", "Auxiliary"),
            ("intermediate", "Productive - Intermediate"),
            ("final", "Final / Common"),
        ],
        string="Cost Center Type",
        index=True,
        help="Role of the cost center in the allocation flow: auxiliary and "
        "intermediate centers are closed onto final centers.",
    )
    cmc_parent_id = fields.Many2one(
        "account.analytic.account",
        string="Parent Cost Center",
        index="btree_not_null",
        check_company=True,
        ondelete="restrict",
    )
    cmc_child_ids = fields.One2many(
        "account.analytic.account", "cmc_parent_id", string="Sub Cost Centers"
    )
    cmc_responsibility_ids = fields.Many2many(
        "cmc.responsibility.center",
        "cmc_responsibility_center_account_rel",
        "center_id",
        "responsibility_id",
        string="Responsibility Centers",
        readonly=True,
    )
    cmc_is_period = fields.Boolean(
        string="Period Cost Center",
        help="Commercial/administrative period costs. Excluded from the closing "
        "(ribaltamento) pool; consumed only at the 'complessivo' cost level. "
        "A period center should NOT have a cost center type.",
    )
    cmc_is_center = fields.Boolean(
        string="Is a Cost Center",
        compute="_compute_cmc_is_center",
        store=True,
        index=True,
        help="A typed or a period cost center: the accounts a cost line can belong to.",
    )

    @api.depends("cmc_center_type", "cmc_is_period")
    def _compute_cmc_is_center(self):
        for account in self:
            account.cmc_is_center = bool(account.cmc_center_type or account.cmc_is_period)

    @api.constrains("cmc_is_period", "cmc_center_type")
    def _check_period_no_type(self):
        for rec in self:
            if rec.cmc_is_period and rec.cmc_center_type:
                raise ValidationError(
                    self.env._(
                        "A period cost center must not also have a cost center "
                        "type (it would be double-counted in the ribaltamento)."
                    )
                )

    def write(self, vals):
        if not {"cmc_center_type", "cmc_is_period"} & vals.keys():
            return super().write(vals)
        before = {account.id: account.cmc_is_center for account in self}
        res = super().write(vals)
        self.flush_recordset(["cmc_is_center"])
        changed = [account.id for account in self if account.cmc_is_center != before[account.id]]
        if changed:
            # the lines of an account that became (or is no longer) a center get their center again (CONSOLIDA)
            Line = self.env["account.analytic.line"]
            Line._cmc_recompute_center(Line._cmc_lines_of_accounts_sql(changed))
        return res

    def _update_accounts_in_analytic_lines(self, new_fname, current_fname, accounts):
        # why: the core moves the column values with a raw UPDATE, which the ORM dependencies of the stored
        # center never see; the lines of the moved accounts get their center again (RN-006, CONSOLIDA)
        res = super()._update_accounts_in_analytic_lines(new_fname, current_fname, accounts)
        if current_fname != new_fname and accounts:
            Line = self.env["account.analytic.line"]
            Line._cmc_recompute_center(Line._cmc_lines_of_accounts_sql(accounts.ids))
        return res

    def _cmc_center_descendants(self):
        """Self + every CMC descendant: one search per tree level (bounded master data)."""
        tree = self
        level = self
        while level:
            # archived children keep their cost: same scope as the SQL roll-up view
            level = self.with_context(active_test=False).search([("cmc_parent_id", "in", level.ids)]) - tree
            tree |= level
        return tree

    def _cmc_center_subtrees(self):
        """{id: set of ids of the node and its descendants} for every record of self."""
        tree = self._cmc_center_descendants()
        children = defaultdict(list)
        for center in tree:
            children[center.cmc_parent_id.id].append(center.id)
        memo = {}

        def walk(node_id):
            if node_id not in memo:
                memo[node_id] = {node_id}.union(*(walk(child) for child in children[node_id]))
            return memo[node_id]

        return {center.id: walk(center.id) for center in self}

    def _cmc_cost_groups(self, date_from=False, date_to=False, behavior=False,
                         by_element=False, company=False, controllable=None, extra_domain=None):
        """Plan-aware aggregation of the COSTS (positive) of these centers.
        A center may live on any analytic plan, so its costs sit in that plan's
        column (not necessarily the default one). Returns {account_id: amount}
        or {(account_id, element_id): amount} when by_element. `controllable`
        keeps the lines whose element is (True) or is not (False) controllable;
        a line without element is not controllable. `extra_domain` narrows the lines."""
        Line = self.env["account.analytic.line"]
        # AD-124: the one cost base (a positive unclassified line is revenue, not a cost reduction)
        base = Domain(Line._cmc_cost_base_domain()) & (extra_domain or Domain.TRUE)
        if company:
            # why sudo: a certified figure must not depend on who presses
            # Compute (timesheet rules show a user only their own lines); the
            # company domain below is the scope, the aggregate is read-only
            Line = Line.sudo()
            base &= Domain("company_id", "in", [False] + company.ids)
        if date_from:
            base &= Domain("date", ">=", date_from)
        if date_to:
            base &= Domain("date", "<=", date_to)
        if behavior:
            base &= Domain("cmc_behavior", "=", behavior)
        if controllable is True:
            base &= Domain("cmc_cost_element_id.cmc_controllable", "=", True)
        elif controllable is False:
            base &= Domain("cmc_cost_element_id", "=", False) | Domain("cmc_cost_element_id.cmc_controllable", "=", False)
        result = {}
        # RN-003: a line is the cost of ONE center, the stored `cmc_center_id` (CONSOLIDA)
        groupby = ["cmc_center_id", "cmc_cost_element_id"] if by_element else ["cmc_center_id"]
        for vals in Line._cmc_cost_read_group(base & Domain("cmc_center_id", "in", self.ids), groupby=groupby):
            account = vals[0]
            if by_element:
                element, amount = vals[1], vals[2]
                key = (account.id, element.id if element else False)
            else:
                amount = vals[1]
                key = account.id
            result[key] = result.get(key, 0.0) + (amount or 0.0)
        return result

    def _cmc_transfer_legs(self, date_from, date_to, company):
        """{center id: (total, variable, hours)} signed cost and hours of the lines the capacity pool takes out (lot L3
        labour-transfer legs): negative cost on the center that gives labour away. Net pool = gross pool + legs; the
        hours are the capacity the center spent on those lines."""
        Line = self.env["account.analytic.line"]
        excluded = Domain(Line._cmc_capacity_excluded_domain())
        if excluded.is_false():
            return {}
        total = self._cmc_cost_groups(date_from, date_to, company=company, extra_domain=excluded)
        variable = self._cmc_cost_groups(date_from, date_to, behavior="variable", company=company, extra_domain=excluded)
        # why sudo: certified company scope, as _cmc_cost_groups
        hours = {center.id: qty for center, qty in Line.sudo()._read_group(
            excluded & Domain([("company_id", "in", [False] + company.ids), ("date", ">=", date_from), ("date", "<=", date_to),
                               ("cmc_center_id", "in", self.ids)]),
            ["cmc_center_id"], ["unit_amount:sum"],
        )}
        return {center_id: (total.get(center_id, 0.0), variable.get(center_id, 0.0), hours.get(center_id, 0.0)) for center_id in self.ids}

    def _cmc_fixed_variable_pools(self, date_from, date_to, company, closing_run=False):
        """{center id: (CF, CV)} of the period, the one pool read by the capacity analysis and full costing (AD-130).
        CV = own variable + variable received - stamped direct variable; CF = the rest. GROSS of the labour transfer
        (see _cmc_transfer_legs). With a closing the own cost is the one it froze (L2-RN-002), else it is read live.
        Set-based: the number of queries depends on the plans of the centers, not on their number."""
        Line = self.env["account.analytic.line"]
        # why: capacity is read gross, a module may take lines out of the pool (lot L3: internal labour transfers)
        kept = ~Domain(Line._cmc_capacity_excluded_domain())
        # a direct line without cost object stays in the pool: only the stamped ones are prime cost
        stamped = kept & Domain([
            ("cmc_directness", "=", "direct"),
            ("cmc_cost_object_id.res_model", "=", "product.product"),
            ("cmc_cost_object_id.company_id", "=", company.id),
        ])
        own = self._cmc_cost_groups(date_from, date_to, company=company, extra_domain=kept)
        own_variable = self._cmc_cost_groups(date_from, date_to, behavior="variable", company=company, extra_domain=kept)
        direct = self._cmc_cost_groups(date_from, date_to, company=company, extra_domain=stamped)
        direct_variable = self._cmc_cost_groups(date_from, date_to, behavior="variable", company=company, extra_domain=stamped)
        received, received_variable = {}, {}
        if closing_run:
            legs = self._cmc_transfer_legs(date_from, date_to, company)
            # why sudo: a certified figure must not depend on the lines of the closing the user may read
            for line in closing_run.sudo().line_ids:
                center_id = line.center_id.id
                received[center_id] = line.cost_received
                # a closing computed before the split has no variable received: it all reads as fixed
                received_variable[center_id] = line.cost_received_variable if closing_run.fv_split_computed else 0.0
                # the closing froze the NET own cost: the legs of the transfer give the gross back; a legacy closing
                # has no frozen variable, it keeps the live (already gross) split
                leg_total, leg_variable, _leg_hours = legs.get(center_id, (0.0, 0.0, 0.0))
                own[center_id] = line.cost_initial - leg_total
                if closing_run.fv_split_computed:
                    own_variable[center_id] = line.cost_initial_variable - leg_variable
        currency = company.currency_id
        pools = {}
        for center_id in self.ids:
            variable = own_variable.get(center_id, 0.0) - direct_variable.get(center_id, 0.0) + received_variable.get(center_id, 0.0)
            total = own.get(center_id, 0.0) - direct.get(center_id, 0.0) + received.get(center_id, 0.0)
            pools[center_id] = (currency.round(total - variable), currency.round(variable))
        return pools

    def _cmc_cost_rollup(self, date_from, date_to, company=False):
        """{id: cost of the node + all its descendants}: one cost read for the whole forest."""
        subtrees = self._cmc_center_subtrees()
        costs = self.browse(list(set().union(*subtrees.values())))._cmc_cost_groups(date_from, date_to, company=company)
        return {
            center_id: sum(costs.get(node_id, 0.0) for node_id in nodes)
            for center_id, nodes in subtrees.items()
        }

    def action_cmc_drilldown(self, date_from, date_to):
        """Cost-base lines of the subtree; the action runs as the user (no sudo)."""
        self.ensure_one()
        domain = (
            Domain("cmc_center_id", "in", self._cmc_center_descendants().ids) & Domain("cmc_excluded", "=", False)
            & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Cost lines of %(center)s", center=self.display_name),
            "res_model": "account.analytic.line",
            "view_mode": "list,form",
            "domain": list(domain),
        }

    @api.constrains("cmc_parent_id")
    def _check_cmc_center_cycle(self):
        for account in self:
            parent = account.cmc_parent_id
            seen = {account.id}
            while parent:
                if parent.id in seen:
                    raise ValidationError(
                        self.env._(
                            "A cost center cannot be its own ancestor "
                            "(cycle on %(name)s).",
                            name=account.display_name,
                        )
                    )
                seen.add(parent.id)
                parent = parent.cmc_parent_id
