from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain


class AccountAnalyticAccount(models.Model):
    _name = "account.analytic.account"
    _inherit = ["account.analytic.account", "cmc.attribute.mixin"]
    # NB: deliberately no _parent_name override — retargeting child_of /
    # parent_of for every reader of this core model buys nothing here
    # (no _parent_store, and the suite never queries the CMC hierarchy);
    # _check_cmc_center_cycle below guards the recursion explicitly.

    cmc_center_typology = fields.Selection(
        selection=[
            ("productive", "Productive"),
            ("auxiliary", "Auxiliary"),
            ("common", "Common"),
            ("functional", "Functional"),
            ("mixed", "Mixed"),
            ("virtual", "Virtual"),
        ],
        string="Center Typology",
        index="btree_not_null",
    )
    cmc_center_level = fields.Selection(
        selection=[("intermediate", "Intermediate"), ("final", "Final")], string="Center Level"
    )
    cmc_cost_destination = fields.Selection(
        selection=[("product", "Product cost"), ("period", "Period cost")], string="Cost Destination"
    )
    cmc_output_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Output Unit", check_company=True, index="btree_not_null"
    )
    cmc_date_from = fields.Date(string="Valid From")
    cmc_date_to = fields.Date(string="Valid To")
    cmc_is_grouping = fields.Boolean(
        string="Grouping Center", help="Summary only: the center receives no cost and sums its children."
    )
    cmc_keeps_common_cost = fields.Boolean(
        string="Keeps Common Cost",
        help="The center has sub-centers and still takes costs of its own: the ones common to the sub-centers that no rule allocates.",
    )
    cmc_localization_line_ids = fields.One2many("cmc.localization.rule.line", "center_id", string="Localization Rules", readonly=True)
    cmc_center_type = fields.Selection(
        selection=[
            ("auxiliary", "Auxiliary"),
            ("intermediate", "Productive - Intermediate"),
            ("final", "Final / Common"),
        ],
        string="Cost Center Type",
        compute="_compute_cmc_center_roles",
        store=True,
        readonly=False,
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
    _CMC_PERIMETER_KEYS = frozenset(
        (
            "cmc_manager_id", "cmc_parent_id", "cmc_center_type", "cmc_is_period", "company_id", "active",
            # the two roles are computed from these three (lot E1)
            "cmc_center_typology", "cmc_center_level", "cmc_cost_destination",
        )
    )

    cmc_manager_id = fields.Many2one(
        "res.users", string="Center Manager", index="btree_not_null", copy=False,
        help="Sees the center, with all its history, as Controlling Responsible.",
    )
    cmc_is_period = fields.Boolean(
        string="Period Cost Center",
        compute="_compute_cmc_center_roles",
        store=True,
        readonly=False,
        help="Commercial/administrative period costs. Excluded from the closing "
        "(ribaltamento) pool; consumed only at the 'complessivo' cost level. "
        "A period center should NOT have a cost center type.",
    )

    @api.depends("cmc_center_typology", "cmc_center_level", "cmc_cost_destination")
    def _compute_cmc_center_roles(self):
        for center in self:
            typology, level, destination = center.cmc_center_typology, center.cmc_center_level, center.cmc_cost_destination
            # why: old writers set cmc_center_type / cmc_is_period alone, they stay as they are
            if typology == "auxiliary":
                center.cmc_center_type, center.cmc_is_period = "auxiliary", False
            elif level == "intermediate":
                center.cmc_center_type, center.cmc_is_period = "intermediate", False
            elif level == "final":
                is_period = destination == "period"
                center.cmc_center_type, center.cmc_is_period = (False if is_period else "final"), is_period
            else:
                center.cmc_center_type, center.cmc_is_period = center.cmc_center_type, center.cmc_is_period

    @api.constrains("cmc_center_typology", "cmc_center_level", "cmc_cost_destination", "cmc_output_driver_id")
    def _check_cmc_center_profile(self):
        for center in self:
            # why (RN-100): a typed centre without level gets no role and silently drops out of the closing
            if center.cmc_center_typology and not center.cmc_center_level:
                raise ValidationError(self.env._("Indicate whether the center is intermediate or final."))
            if center.cmc_center_level == "final" and not center.cmc_cost_destination:
                raise ValidationError(
                    self.env._("Indicate whether the costs of the final center are product costs or period costs.")
                )
            if center.cmc_center_typology in ("productive", "auxiliary") and not center.cmc_output_driver_id:
                raise ValidationError(
                    self.env._("Indicate the output unit of the center (e.g. direct labour hours, machine hours).")
                )

    @api.constrains("cmc_date_from", "cmc_date_to")
    def _check_cmc_center_dates(self):
        for center in self:
            if center.cmc_date_from and center.cmc_date_to and center.cmc_date_to < center.cmc_date_from:
                raise ValidationError(self.env._("The end date of the center cannot be before its start date."))

    @api.constrains("code", "cmc_center_typology", "company_id")
    def _check_cmc_center_code(self):
        typed = self.filtered(lambda c: c.code and c.cmc_center_typology)
        if not typed:
            return
        seen = {}
        for center in typed:
            key = (center.company_id.id, center.code)
            if seen.setdefault(key, center) is not center:
                raise ValidationError(self.env._("The code %(code)s is already used by another center.", code=center.code))
        others = self.with_context(active_test=False).search_fetch(
            Domain("code", "in", typed.mapped("code")) & Domain("cmc_center_typology", "!=", False) & Domain("id", "not in", typed.ids),
            ["code", "company_id"],
        )
        taken = {(other.company_id.id, other.code) for other in others}
        for key, center in seen.items():
            if key in taken:
                raise ValidationError(self.env._("The code %(code)s is already used by another center.", code=center.code))

    def _cmc_is_summary_only(self):
        """A grouping center, flagged or with sub-centers, receives no cost, unless it keeps the cost common to them."""
        self.ensure_one()
        return self.cmc_is_grouping or bool(self.cmc_child_ids and not self.cmc_keeps_common_cost)

    def unlink(self):
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)  # why sudo: the guard sees every user's lines
        used = set()
        for fname in Line._get_plan_fnames():
            used.update(account.id for (account,) in Line._read_group(Domain(fname, "in", self.ids), [fname]))
        for center in self.filtered(lambda c: c.id in used):
            raise UserError(
                self.env._(
                    "The center %(code)s has movements: set an end date instead of deleting it.",
                    code=center.code or center.name,
                )
            )
        return super().unlink()

    @api.model_create_multi
    def create(self, vals_list):
        accounts = super().create(vals_list)
        if any(self._CMC_PERIMETER_KEYS & vals.keys() for vals in vals_list):
            self.env["res.users"]._cmc_perimeter_reset()
        return accounts

    def write(self, vals):
        res = super().write(vals)
        if self._CMC_PERIMETER_KEYS & vals.keys():
            self.env["res.users"]._cmc_perimeter_reset()
        return res

    def _cmc_perimeter_center(self):
        return self if self.cmc_center_type or self.cmc_is_period else self.browse()

    def _cmc_perimeter_job(self):
        return False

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
        for plan, accounts in self.grouped("plan_id").items():
            if not plan:
                continue
            col = plan._column_name()
            groupby = [col, "cmc_cost_element_id"] if by_element else [col]
            groups = Line._cmc_cost_read_group(base & Domain(col, "in", accounts.ids) & Line._cmc_first_center_domain(col), groupby=groupby)
            for vals in groups:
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
        hours = defaultdict(float)
        for plan, accounts in self.grouped("plan_id").items():
            if not plan:
                continue
            col = plan._column_name()
            # why sudo: certified company scope, as _cmc_cost_groups
            rows = Line.sudo()._read_group(
                excluded & Domain([("company_id", "in", [False] + company.ids), ("date", ">=", date_from), ("date", "<=", date_to), (col, "in", accounts.ids)]) & Line._cmc_first_center_domain(col),
                [col], ["unit_amount:sum"],
            )
            for account, qty in rows:
                hours[account.id] += qty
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
        domain = Domain.OR(
            Domain(plan._column_name(), "in", accounts.ids) & self.env["account.analytic.line"]._cmc_first_center_domain(plan._column_name())
            for plan, accounts in self._cmc_center_descendants().grouped("plan_id").items()
            if plan
        ) & Domain("cmc_excluded", "=", False) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to) \
            & ~self.env["account.analytic.line"]._cmc_figurative_domain()
        return self.env["account.analytic.line"]._cmc_open_lines_action(
            self.env._("Cost lines of %(center)s", center=self.display_name), domain,
        )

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
