from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.tools import SQL
from odoo.tools.translate import LazyTranslate

from .cmc_run_mixin import CMC_RUN_STATE

_lt = LazyTranslate(__name__)

# why a sentinel: the context travels over RPC, so a plain True under
# ``cmc_auto_classify`` could be forged by any client. An ``object()`` cannot be
# serialised, hence only server code can put it there.
CMC_AUTO = object()


def center_update_sql(fnames, where):
    """UPDATE giving the lines matching `where` (SQL on the alias ``l``) their center: the first account of the plan
    columns `fnames`, in that order, that is a cost center (RN-003). The one place where the rule is written in
    SQL: the compute writes it in Python, the pre-migration and the recompute hooks run this."""
    first = SQL("COALESCE(%s)", SQL(", ").join(
        SQL("(SELECT a.id FROM account_analytic_account a WHERE a.id = l.%s AND a.cmc_is_center)", SQL.identifier(fname))
        for fname in fnames
    ))
    return SQL(
        "UPDATE account_analytic_line l SET cmc_center_id = %(first)s WHERE (%(where)s) AND l.cmc_center_id IS DISTINCT FROM %(first)s",
        first=first, where=where,
    )


CAPACITY_DERIVED_FIELDS = (
    "fixed_cost",
    "fixed_cost_coefficient",
    "imputed_fixed_cost",
    "unused_capacity_cost",
    "unused_theoretical_cost",
    "over_absorbed_cost",
    "utilization_rate",
    "total_cost",
    "coefficient_theoretical",
    "coefficient_practical",
    "coefficient_normal",
    "coefficient_budget",
    "coefficient_actual",
)


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_behavior = fields.Selection(
        selection=[
            ("fixed", "Fixed"),
            ("variable", "Variable"),
            ("semi_variable", "Semi-variable"),
        ],
        string="Cost Behavior",
        index=True,
        help="Behavior of the cost with respect to the cost driver, within the "
        "relevant range.",
    )
    cmc_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Cost Driver", check_company=True
    )
    cmc_cost_element_id = fields.Many2one(
        "cmc.cost.element", string="Cost Element", index=True, check_company=True,
        help="Nature of the cost (materials, direct labor, depreciation...).",
    )
    cmc_center_id = fields.Many2one(
        "account.analytic.account",
        string="Cost Center",
        compute="_compute_cmc_center_id",
        inverse="_inverse_cmc_center_id",
        store=True,
        readonly=False,
        index=True,
        domain="[('cmc_is_center', '=', True)]",
        help="The cost center of the line, whatever the analytic plan it lives on: the first cost center in the "
        "order of the plans. Every cost management figure reads it.",
    )
    cmc_cost_amount = fields.Monetary(
        string="Cost",
        compute="_compute_cmc_cost_amount",
        inverse="_inverse_cmc_cost_amount",
        currency_field="currency_id",
        readonly=False,
        help="Cost as a positive figure; stored as a negative analytic amount, "
        "the Odoo sign of a cost.",
    )
    cmc_excluded = fields.Boolean(
        string="Excluded from Cost Base",
        copy=False,
        readonly=True,
        help="Excluded from the cost base: a system twin of a cost already "
        "counted elsewhere.",
    )
    cmc_relevance_min = fields.Float(string="Relevant Range Min")
    cmc_relevance_max = fields.Float(string="Relevant Range Max")
    cmc_directness = fields.Selection(
        selection=[("direct", "Direct"), ("indirect", "Indirect")],
        string="Imputation",
        default="indirect",
    )
    cmc_cost_object_ref = fields.Reference(
        selection="_selection_cost_object",
        string="Cost Object",
        help="The object this cost is referred to (product, line, project, cost "
        "center, customer, channel).",
    )
    cmc_cost_object_id = fields.Many2one(
        "cmc.cost.object",
        string="Cost Object (registry)",
        index=True,
        ondelete="restrict",
        help="Registry key of the object this cost is referred to: groupable, unlike the Reference.",
    )
    cmc_allocation_id = fields.Many2one(
        "cmc.allocation",
        string="Allocation",
        index="btree_not_null",
        ondelete="restrict",
        readonly=True,
        copy=False,
        help="Allocation run that posted this system line.",
    )
    cmc_is_relocation = fields.Boolean(
        string="Relocation Posting",
        index="btree_not_null",
        readonly=True,
        copy=False,
        help="The line only moves cost between centers (posted by an allocation or chargeback run): "
        "never revenue, behavior evidence or classification input.",
    )
    cmc_cost_traceability = fields.Selection(
        selection=[("special", "Special"), ("common", "Common")],
        string="Traceability",
        compute="_compute_cmc_cost_traceability",
        store=False,
        help="Special vs common is RELATIVE to the cost object under evaluation, "
        "passed via the 'cmc_cost_object' context key.",
    )

    _cmc_allocation_requires_relocation = models.Constraint(
        "CHECK(cmc_allocation_id IS NULL OR cmc_is_relocation IS TRUE)",
        "A line linked to an allocation run must be a relocation posting.",
    )

    @api.depends("amount")
    def _compute_cmc_cost_amount(self):
        for line in self:
            line.cmc_cost_amount = -line.amount

    def _inverse_cmc_cost_amount(self):
        by_cost = defaultdict(set)
        for line in self:
            by_cost[line.cmc_cost_amount].add(line.id)
        for cost, ids in by_cost.items():
            self.browse(ids).amount = -cost

    @api.model
    def _cmc_check_one_amount(self, vals):
        if "amount" in vals and "cmc_cost_amount" in vals:
            raise UserError(self.env._("Set either Amount or Cost, not both: Cost is the Amount with the opposite sign."))

    @api.model
    def _cmc_cost_base_domain(self):
        """The cost base: classified or negative lines. A positive unclassified line is revenue (invoice)."""
        return [("cmc_excluded", "=", False), "|", ("cmc_behavior", "!=", False), ("amount", "<", 0)]

    @api.model
    def _cmc_center_in_domain(self, fname):
        """The plan column `fname` holds a cost center (a typed or a period center)."""
        return Domain(f"{fname}.cmc_is_center", "=", True)

    @api.model
    def _cmc_center_domain(self, outside=False):
        """Lines on a cost center; `outside`: the lines with no cost center in any plan column."""
        return Domain("cmc_center_id", "=" if outside else "!=", False)

    @api.model
    def _cmc_multi_center_domain(self):
        """RN-003: the lines holding a center in two plan columns or more (they belong to the first, `cmc_center_id`)."""
        fnames = self._get_plan_fnames()
        return Domain.OR(
            self._cmc_center_in_domain(first) & self._cmc_center_in_domain(second)
            for i, first in enumerate(fnames) for second in fnames[i + 1:]
        )

    @api.model
    def _cmc_lines_of_accounts_sql(self, account_ids):
        """SQL condition (alias ``l``): the line holds one of `account_ids` in a plan column."""
        return SQL(" OR ").join(SQL("l.%s = ANY(%s)", SQL.identifier(fname), list(account_ids)) for fname in self._get_plan_fnames())

    @api.model
    def _cmc_multi_center_sql(self):
        """SQL condition (alias ``l``): the line holds a cost center in two plan columns or more."""
        columns = SQL(", ").join(SQL("l.%s", SQL.identifier(fname)) for fname in self._get_plan_fnames())
        return SQL("(SELECT COUNT(*) FROM account_analytic_account a WHERE a.id IN (%s) AND a.cmc_is_center) > 1", columns)

    @api.model
    def _cmc_recompute_center(self, where):
        """Give the lines matching the SQL condition `where` their stored center again, in one UPDATE.

        For the changes the ORM dependencies do not see: the order of the plans (RN-006) and the raw UPDATE with
        which the core moves an account to another plan. Every company: the center is not a matter of rules.
        Raw SQL, no `modified()`: a stored field depending on `cmc_center_id` would not follow; the SQL views
        declare it in `_depends`. Returns the number of lines rewritten."""
        self.env.flush_all()
        self.env.cr.execute(center_update_sql(self._get_plan_fnames(), where))
        self.invalidate_model(["cmc_center_id"])
        return self.env.cr.rowcount

    @api.model
    def _cmc_capacity_excluded_domain(self):
        # why: the capacity pools read the cost GROSS. A module that writes internal labour-transfer legs
        # (cmc_hr_timesheet, lot L3) returns here the domain matching them, so they never enter the pool
        return Domain.FALSE

    @api.model
    def _cmc_revenue_excluded_domain(self):
        # why: revenue is read as "not cost"; a module that takes lines out of the cost base without making them
        # income (cmc_hr_timesheet, AD-135) returns here those lines, so they never read as negative revenue
        return Domain.FALSE

    @api.model
    def _cmc_cost_read_group(self, domain, groupby=()):
        """``_read_group`` whose last aggregate is the COST (positive) of the
        group: the one place where the analytic sign (cost < 0) is flipped."""
        return [
            (*row[:-1], -(row[-1] or 0.0))
            for row in self._read_group(domain, groupby=groupby, aggregates=["amount:sum"])
        ]

    @api.constrains("cmc_relevance_min", "cmc_relevance_max")
    def _check_cmc_relevant_range(self):
        # A bound left at 0 (or unset) means "no bound": handles both the ORM
        # NULL and the form widget sending 0.0. Enforce only when BOTH are set.
        for line in self:
            lo, hi = line.cmc_relevance_min, line.cmc_relevance_max
            if lo and hi and hi < lo:
                raise ValidationError(
                    self.env._("Relevant range max must be greater than or equal to min.")
                )

    @api.model
    def _selection_cost_object(self):
        candidates = [
            ("product.product", _lt("Product")),
            ("product.template", _lt("Product Template")),
            ("sale.order.line", _lt("Sale Line")),
            ("project.project", _lt("Project / Commessa")),
            ("account.analytic.account", _lt("Cost Center")),
            ("res.partner", _lt("Customer")),
        ]
        return [(model, label) for model, label in candidates if model in self.env]

    # why no "<column>.cmc_is_center" dependency: an account becoming (or no longer being) a center rewrites its
    # lines in one SQL UPDATE (account.analytic.account.write): through the ORM 60k lines took 2.5 s in the request
    @api.depends(lambda self: self._get_plan_fnames())
    def _compute_cmc_center_id(self):
        """RN-003: the center of the line is its first cost center in plan order; the one place of the rule."""
        for line in self:
            centers = line._get_analytic_accounts().filtered("cmc_is_center")
            line.cmc_center_id = centers[:1]

    def _inverse_cmc_center_id(self):
        for line in self:
            center = line.cmc_center_id
            if center and not center.cmc_is_center:
                # why: the field is stored, so a non-center written over RPC would stay on the line as its center
                raise ValidationError(self.env._("%s is not a cost center.", center.display_name))
            new_col = (
                center.plan_id._column_name() if center and center.plan_id else False
            )
            # set the new center first (so the line never has zero accounts)
            if new_col:
                line[new_col] = center.id
            # then clear any OTHER plan column holding a cost-center/period account
            for acc in line._get_analytic_accounts():
                if acc.cmc_is_center and acc != center:
                    col = acc.plan_id._column_name()
                    if col != new_col:
                        line[col] = False

    def _is_directly_attributable_to(self, cost_object):
        """A cost is *special* for a cost object when it is directly and uniquely
        attributable to it; here, when the line points to that very object."""
        self.ensure_one()
        if len(cost_object) != 1 or not self.cmc_cost_object_ref:
            return False
        ref = self.cmc_cost_object_ref
        if not ref.exists() or not cost_object.exists():
            return False
        return ref._name == cost_object._name and ref.id == cost_object.id

    def cmc_classify_for(self, cost_object):
        """Public API: classify the line relative to an arbitrary cost object."""
        self.ensure_one()
        return "special" if self._is_directly_attributable_to(cost_object) else "common"

    @api.depends("cmc_cost_object_ref")
    @api.depends_context("cmc_cost_object")
    def _compute_cmc_cost_traceability(self):
        target = False
        ref = self.env.context.get("cmc_cost_object")
        if ref and isinstance(ref, str) and "," in ref:
            model, _sep, res_id = ref.partition(",")
            allowed = dict(self._selection_cost_object())
            if model in allowed and res_id.isdigit():
                target = self.env[model].browse(int(res_id)).exists()
        for line in self:
            if target:
                line.cmc_cost_traceability = line.cmc_classify_for(target)
            else:
                line.cmc_cost_traceability = False

    def cmc_ensure_classified(self):
        """Guard for downstream calculations: a cost without behavior
        classification must not silently feed a model."""
        for line in self:
            if not line.cmc_behavior:
                raise UserError(
                    self.env._(
                        "Cost line %(name)s has no behavior classification "
                        "(fixed/variable). Classify it before using it in cost "
                        "management calculations.",
                        name=line.display_name,
                    )
                )
        return True

    # ---- keep capacity analyses in sync with the underlying costs ----------

    def _cmc_capacity_rows(self):
        """Capacity analyses whose center+period covers these dated cost-base lines.

        Runs sudo on purpose: anybody may book an analytic line (timesheets,
        vendor bills, manufacturing), while capacity rows are CMC-only data.
        The author of the line must not need access to them just to keep the
        derived figures in sync.
        """
        CA = self.env["cmc.capacity.analysis"]
        fixed = self.filtered(lambda line: line.date and not line.cmc_excluded)
        if not fixed:
            return CA.sudo()
        # plan-aware: the center may live on any analytic plan, not just the
        # default column read by account_id.
        # core's _get_analytic_accounts() is a singleton API: ask line by line
        by_line = {line.id: line._get_analytic_accounts() for line in fixed}
        accounts = self.env["account.analytic.account"].union(*by_line.values())
        if not accounts:
            return CA.sudo()
        dates = fixed.mapped("date")
        candidates = CA.sudo().search(
            [
                ("center_id", "in", accounts.ids),
                ("date_from", "<=", max(dates)),
                ("date_to", ">=", min(dates)),
            ]
        )
        matched = set()
        for line in fixed:
            line_accounts = by_line[line.id]
            for ca in candidates:
                if (
                    ca.center_id in line_accounts
                    and ca.date_from <= line.date <= ca.date_to
                ):
                    matched.add(ca.id)
        return CA.sudo().browse(matched)

    def _cmc_touch_capacity(self, rows):
        """Let the ORM recompute the derived figures.

        Calling _compute_capacity() imperatively turns every assignment into a
        separate write() with full access checks — five writes per capacity row
        on every analytic-line CRUD. Scheduling the recompute batches them.
        """
        if not rows:
            return
        for fname in CAPACITY_DERIVED_FIELDS:
            self.env.add_to_compute(rows._fields[fname], rows)

    @api.model
    def _cmc_relocation_link_fields(self):
        # why a hook: modules posting relocations extend the run-link fields the lock refuses
        return ("cmc_allocation_id",)

    @api.model
    def _cmc_relocation_domain(self, include=True):
        return Domain("cmc_is_relocation", "=", include)

    def _cmc_check_relocation_lock(self, vals_list=()):
        # why no env.su bypass: a relocation line is a result of a run;
        # only compute/reset (the sentinel) may touch it or set the flag, whoever calls
        if self.env.context.get("cmc_run_state") is CMC_RUN_STATE:
            return
        guarded = {"cmc_is_relocation", *self._cmc_relocation_link_fields()}
        if any(guarded & vals.keys() for vals in vals_list) or self.filtered("cmc_is_relocation"):
            raise UserError(self.env._("Lines posted by a run change only by computing or resetting it."))

    def _cmc_check_manual_entry(self):
        # why after super(): the center is resolved from whichever plan column the line ends up with;
        # the UserError rolls the whole create/write back, so nothing half-recorded survives
        if any(not line.cmc_center_id or not line.cmc_behavior for line in self):
            raise UserError(self.env._("Fill in the Cost Center and the Cost Behavior of the cost entry before saving."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_relocation_lock(vals_list)
        if not self.env.su and any("cmc_excluded" in vals for vals in vals_list):
            raise AccessError(self.env._("The cost base exclusion is set by the system only."))
        for vals in vals_list:
            self._cmc_check_one_amount(vals)
        # why: the inverses of Cost/Center write the new lines before they are complete, so the
        # inner writes must not check; the whole create is checked once below
        manual = self.env.context.get("cmc_manual_entry")
        lines = super(AccountAnalyticLine, self.with_context(cmc_manual_entry=False)).create(vals_list).with_env(self.env)
        if manual:
            lines._cmc_check_manual_entry()
        lines._cmc_touch_capacity(lines._cmc_capacity_rows())
        return lines

    def write(self, vals):
        self._cmc_check_relocation_lock([vals])
        self._cmc_check_one_amount(vals)
        if "cmc_excluded" in vals and not self.env.su:
            raise AccessError(self.env._("The cost base exclusion is set by the system only."))
        # a twin cannot be forced back into the cost base by hand; only system
        # (superuser) writes may touch it
        if (
            not self.env.su
            and any(
                vals.get(fname)
                for fname in (
                    "cmc_cost_element_id",
                    "cmc_behavior",
                    "cmc_directness",
                    "cmc_classified_manually",
                )
            )
            and any(self.mapped("cmc_excluded"))
        ):
            raise UserError(
                self.env._("An excluded cost line cannot be classified: it is a twin of a cost already counted elsewhere.")
            )
        watched = {"amount", "date", "cmc_behavior", "cmc_excluded", "cmc_directness", "cmc_cost_object_id"} | set(self._get_plan_fnames())
        # why: inner writes of the Cost/Center inverses must not check half-built lines; checked once below
        manual = self.env.context.get("cmc_manual_entry")
        plain = super(AccountAnalyticLine, self.with_context(cmc_manual_entry=False) if manual else self)
        if not (vals.keys() & watched):
            res = plain.write(vals)
            if manual:
                self._cmc_check_manual_entry()
            return res
        rows_before = self._cmc_capacity_rows()
        res = plain.write(vals)
        if manual:
            self._cmc_check_manual_entry()
        self._cmc_touch_capacity(rows_before | self._cmc_capacity_rows())
        return res

    def unlink(self):
        self._cmc_check_relocation_lock()
        rows = self._cmc_capacity_rows()
        res = super().unlink()
        self._cmc_touch_capacity(rows)
        return res
