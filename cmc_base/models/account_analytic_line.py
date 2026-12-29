from collections import defaultdict
from collections.abc import Collection

from odoo import Command, api, fields, models
from odoo.fields import Domain
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.tools import SQL, float_is_zero
from odoo.tools.translate import LazyTranslate

from .cmc_control_period import CmcOperational
from .cmc_run_mixin import CMC_RUN_STATE

_lt = LazyTranslate(__name__)

# why a sentinel: the context travels over RPC, so a plain True under
# ``cmc_auto_classify`` could be forged by any client. An ``object()`` cannot be
# serialised, hence only server code can put it there.
CMC_AUTO = object()
# same reason: set by create() once it has checked the periods of the new lines, so the engine that runs
# right after does not look them up again
CMC_PERIODS_CHECKED = object()
# same reason: marks the detaching of a closed month's line from its journal item (DL-021), the only change
# of a closed month's line that is not refused
CMC_GL_DETACH = object()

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
    cmc_group_nature_id = fields.Many2one(
        related="cmc_cost_element_id.cmc_group_nature_id", string="Group Nature", store=True, index="btree_not_null",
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
        search="_search_cmc_center_id",
        store=False,
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
        help="Convenience field: routes the cost to a cost center regardless of "
        "the analytic plan it lives on.",
    )
    cmc_perimeter_neutral = fields.Boolean(
        string="Perimeter Neutral", compute="_compute_cmc_perimeter_neutral", search="_search_cmc_perimeter_neutral", compute_sudo=True,
        help="No cost center (and no job): the lines of the perimeter rules that every Responsible reads.",
    )
    cmc_in_cost_base = fields.Boolean(string="In Cost Base", compute="_compute_cmc_in_cost_base", search="_search_cmc_in_cost_base")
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
    cmc_competence_date = fields.Date(
        string="Competence Date", readonly=True, copy=False,
        help="Original date of a line that was moved to the first open month because its own month was closed.",
    )
    cmc_reversal_id = fields.Many2one(
        "account.analytic.line", string="Reversal", readonly=True, copy=False, ondelete="set null",
        help="Line of the first open month that reverses this one, after accounting deleted or changed the journal item "
        "of a closed month.",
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

    def _read_group_select(self, aggregate_spec, query):
        # why: the cost is computed, not stored; its group figures are those of the amount, turned
        fname, _sep, func = aggregate_spec.partition(":")
        if fname == "cmc_cost_amount" and func in ("sum", "avg", "sum_currency"):
            return SQL("-(%s)", super()._read_group_select(f"amount:{func}", query))
        return super()._read_group_select(aggregate_spec, query)

    @api.model
    def _cmc_open_lines_action(self, name, domain):
        """The lines behind a figure, in the cost list of Cost Entries (never the timesheet one), without "New"."""
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": self._name, "view_mode": "list,form",
            "views": [
                (self.env.ref("cmc_base.view_cmc_cost_entry_list").id, "list"),
                (self.env.ref("cmc_base.view_cmc_cost_entry_form").id, "form"),
            ],
            "search_view_id": [self.env.ref("cmc_base.view_cmc_cost_entry_search").id, False],
            "domain": list(domain), "context": {"create": False},
        }

    @api.depends("cmc_excluded", "cmc_behavior", "amount", "cmc_cost_element_id.cmc_kind")
    def _compute_cmc_in_cost_base(self):
        inside = self.filtered_domain(self._cmc_cost_base_domain())
        for line in self:
            line.cmc_in_cost_base = line in inside

    def _search_cmc_in_cost_base(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        domain = Domain(self._cmc_cost_base_domain())
        return domain if (operator == "=") == value else ~domain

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
        return [("cmc_excluded", "=", False), "|", ("cmc_behavior", "!=", False), ("amount", "<", 0)] + list(~self._cmc_figurative_domain())

    @api.model
    def _cmc_figurative_domain(self):
        # AD-207: figurative costs are out of the shared cost base; a reader that wants them adds them with this predicate
        Element = self.env["cmc.cost.element"]
        if self.env.su or Element.has_access("read"):
            return Domain("cmc_cost_element_id.cmc_kind", "=", "figurative")
        # why sudo: who reads the lines without access to the natures (accounting, projects) gets the same base, by id
        figurative = Element.sudo().with_context(active_test=False).search([("cmc_kind", "=", "figurative")])
        return Domain("cmc_cost_element_id", "in", figurative.ids)

    @api.model
    def _cmc_center_in_domain(self, fname, has=True):
        """The plan column `fname` holds a cost center (a typed or a period center); `has=False`: it does not."""
        if has:
            return Domain(f"{fname}.cmc_center_type", "!=", False) | Domain(f"{fname}.cmc_is_period", "=", True)
        return Domain(fname, "=", False) | (Domain(f"{fname}.cmc_center_type", "=", False) & Domain(f"{fname}.cmc_is_period", "=", False))

    @api.model
    def _cmc_center_domain(self, outside=False):
        """Lines on a cost center in ANY plan column; `outside`: the complement.

        Written leaf by leaf, without subqueries, so it can also travel to the client as an action domain."""
        fnames = self._get_plan_fnames()
        if outside:
            return Domain.AND(self._cmc_center_in_domain(fname, has=False) for fname in fnames)
        return Domain.OR(self._cmc_center_in_domain(fname) for fname in fnames)

    @api.model
    def _cmc_unassigned_domain(self):
        """FS-0201: the indirect costs on no center and of no cost object, the ones a localization rule may take."""
        return (
            Domain(self._cmc_cost_base_domain()) & self._cmc_center_domain(outside=True)
            & Domain("cmc_directness", "!=", "direct") & Domain("cmc_cost_object_id", "=", False)
        )

    @api.model
    def _cmc_first_center_domain(self, fname):
        """RN-003: the lines whose center is the one in column `fname`, i.e. no plan column before it holds a center.

        A line carries ONE center: the first in plan order, the one `cmc_center_id` shows. Every reader that sums
        the cost of centers column by column adds this domain, or a line with two centers is counted twice."""
        fnames = self._get_plan_fnames()
        if fname not in fnames:
            return Domain.TRUE
        return Domain.AND(self._cmc_center_in_domain(name, has=False) for name in fnames[:fnames.index(fname)])

    @api.model
    def _cmc_multi_center_domain(self):
        """RN-003: the lines holding a center in two plan columns or more (counted on the first, see above)."""
        fnames = self._get_plan_fnames()
        return Domain.OR(
            self._cmc_center_in_domain(first) & self._cmc_center_in_domain(second)
            for i, first in enumerate(fnames) for second in fnames[i + 1:]
        )

    @api.model
    def _cmc_perimeter_neutral_domain(self):
        """The lines the perimeter never hides: no cost center in any column and no transfer leg (a bridge adds: and no job)."""
        return Domain(self._cmc_center_domain(outside=True)) & ~Domain(self._cmc_transfer_leg_domain())

    @api.depends(lambda self: self._get_plan_fnames())
    def _compute_cmc_perimeter_neutral(self):
        # why active_test: an archived project still makes its account a job
        neutral = self.with_context(active_test=False).filtered_domain(self._cmc_perimeter_neutral_domain())
        for line in self:
            line.cmc_perimeter_neutral = line in neutral

    def _search_cmc_perimeter_neutral(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        domain = self._cmc_perimeter_neutral_domain()
        return domain if (operator == "=") == value else ~domain

    def _cmc_group_center(self):
        """{line id: center of the group of people whose time the line is}; a hook for the bridges."""
        fnames = self._get_plan_fnames()
        # why: fetched together, the center compute reads the accounts one line at a time
        accounts = self.env["account.analytic.account"].union(*(self.mapped(fname) for fname in fnames))
        accounts.mapped("cmc_center_type")
        accounts.mapped("cmc_is_period")
        return {line.id: line.cmc_center_id for line in self}

    @api.model
    def _cmc_group_center_domain(self, centers):
        """The lines whose group may be one of ``centers``: a superset, ``_cmc_group_center`` decides."""
        return Domain.OR(Domain(fname, "in", centers.ids) for fname in self._get_plan_fnames())

    def _cmc_perimeter_center(self):
        return self.cmc_center_id

    def _cmc_perimeter_job(self):
        return False

    @api.model
    def _cmc_transfer_leg_domain(self):
        # why a hook (AD-203): each bridge that posts zero-sum transfer legs (labour, work orders) ORs its link field here;
        # QC-05, row L and the capacity pools read this one predicate
        return Domain.FALSE

    @api.model
    def _cmc_capacity_excluded_domain(self):
        # why: the capacity pools read the cost GROSS, so the transfer legs never enter the pool
        return self._cmc_transfer_leg_domain()

    @api.model
    def _cmc_revenue_excluded_domain(self):
        # why: revenue is read as "not cost"; a module that takes lines out of the cost base without making them
        # income (cmc_hr_timesheet, AD-135) returns here those lines, so they never read as negative revenue
        return self._cmc_figurative_domain()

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

    @api.depends(lambda self: self._get_plan_fnames())
    def _compute_cmc_center_id(self):
        for line in self:
            accounts = line._get_analytic_accounts()
            centers = accounts.filtered(
                lambda a: a.cmc_center_type or a.cmc_is_period
            )
            line.cmc_center_id = centers[:1].id if centers else False

    def _search_cmc_center_id(self, operator, value):
        """The field is the first column of the Cost Entry screen: without a
        search implementation it cannot be filtered, grouped or sorted.

        RN-003: a line is found under the center it shows, its first center in plan order. A column matches
        only when it holds a center and no column before it does, so neither the second center of a line nor a
        job named like the center (an account that is not a center) brings the line in."""
        if operator in Domain.NEGATIVE_OPERATORS:
            return NotImplemented
        domain = Domain.OR(
            Domain(fname, operator, value) & self._cmc_center_in_domain(fname) & self._cmc_first_center_domain(fname)
            for fname in self._get_plan_fnames()
        )
        # "no center" is not a column value: it is the line with no center in any column
        # why Collection: the ORM turns "=" into "in" with an OrderedSet, which is not a set
        values = value if isinstance(value, Collection) and not isinstance(value, str) else [value]
        if operator in ("=", "in") and False in values:
            domain |= self._cmc_center_domain(outside=True)
        return domain

    def _inverse_cmc_center_id(self):
        for line in self:
            center = line.cmc_center_id
            new_col = (
                center.plan_id._column_name() if center and center.plan_id else False
            )
            # set the new center first (so the line never has zero accounts)
            if new_col:
                line[new_col] = center.id
            # then clear any OTHER plan column holding a cost-center/period account
            for acc in line._get_analytic_accounts():
                if (acc.cmc_center_type or acc.cmc_is_period) and acc != center:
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

    @api.model
    def _cmc_period_guarded_fields(self):
        # what a closed month freezes: the figures, their classification and where they sit (DL-007). The
        # markers of manual/bridge classification only change together with the classification itself
        stored_cmc = {
            fname for fname, field in self._fields.items()
            if fname.startswith("cmc_") and field.store
            and fname not in ("cmc_competence_date", "cmc_classified_manually", "cmc_bridge_source")
        }
        return {"amount", "unit_amount", "date", "general_account_id", "product_id", "partner_id", *self._get_plan_fnames(), *stored_cmc}

    def _cmc_period_keys(self, day=None):
        return [(line.company_id.id, False, day or line.date) for line in self]

    def _cmc_open_lines(self):
        """The lines whose month is open in the Actual: ONE query for the whole set."""
        if self.env.context.get("cmc_periods_checked") is CMC_PERIODS_CHECKED:
            return self
        closed = self.env["cmc.control.period"]._cmc_closed_keys(self._cmc_period_keys())
        return self.filtered(lambda line: (line.company_id.id, False, line.date.replace(day=1)) not in closed)

    @api.model
    def _cmc_operational_link_fields(self):
        # why a hook: the bridges of the operational sources (warehouse, production) add the field that links their lines
        return ()

    @api.model
    def _cmc_source_fields(self):
        """The fields that say a line comes from an operational source (DL-223)."""
        return (*self._cmc_operational_link_fields(), "cmc_allocation_id")

    def _cmc_period_unlink_keys(self):
        """The (company, version, date) a deletion needs open: a hook for the sources that keep less."""
        return self._cmc_period_keys()

    def _cmc_shift_late_lines(self):
        """A line of a closed month with a journal item or an operational source moves to the first open month, its
        original date kept as competence (DL-008, AD-206); without either it is refused (DL-007)."""
        Period = self.env["cmc.control.period"]
        closed = Period._cmc_closed_keys(self._cmc_period_keys())
        if not closed:
            return
        late = self.filtered(lambda line: (line.company_id.id, False, line.date.replace(day=1)) in closed)
        if not CmcOperational.of(self):
            links = self._cmc_operational_link_fields()
            # why sudo: who books may not read the documents the lines come from
            manual = late.sudo().filtered(lambda line: not line.move_line_id and not any(line[fname] for fname in links))
            if manual:
                Period._cmc_check_open_many(manual._cmc_period_keys())
        first_open = {}
        # one write per (company, date): the first open month is read once per company and month, not per line
        for (company, day), group in late.grouped(lambda line: (line.company_id, line.date)).items():
            key = (company, day.replace(day=1))
            if key not in first_open:
                first_open[key] = Period._cmc_first_open_date(*key)
            # why super(): the move is part of the creation, no period check and no capacity resync of its own
            super(AccountAnalyticLine, group).write({"cmc_competence_date": day, "date": first_open[key]})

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
        lines._cmc_shift_late_lines()
        if manual:
            lines._cmc_check_manual_entry()
        lines._cmc_touch_capacity(lines._cmc_capacity_rows())
        return lines

    def write(self, vals):
        self._cmc_check_relocation_lock([vals])
        self._cmc_check_one_amount(vals)
        self._cmc_check_period_write(vals)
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

    def _cmc_check_period_write(self, vals):
        # the classification engine writes only the lines it found open
        if (
            self.env.context.get("cmc_auto_classify") is CMC_AUTO
            or self.env.context.get("cmc_gl_detach") is CMC_GL_DETACH
            or not (vals.keys() & self._cmc_period_guarded_fields())
        ):
            return
        # the lines where they are and, when the date changes, where they would go
        keys = self._cmc_period_keys()
        if vals.get("date"):
            keys += self._cmc_period_keys(fields.Date.to_date(vals["date"]))
        self.env["cmc.control.period"]._cmc_check_open_many(keys)

    def _cmc_reversal_vals(self, first_open):
        """Values of the reversal line, born in the first open month of the line's company and month."""
        self.ensure_one()
        vals = self.copy_data({
            "move_line_id": False, "amount": -self.amount, "unit_amount": -self.unit_amount,
            "date": first_open, "cmc_competence_date": self.cmc_competence_date or self.date,  # RN-005
        })[0]
        # computed stored fields are not copied
        return {**vals, "general_account_id": self.general_account_id.id, "partner_id": self.partner_id.id}

    # ---- one rule for the system lines of closed months (FS-0112) -----------

    def _cmc_difference_vals(self, amount, unit_amount):
        """Values of a line that corrects this one: same account, nature, classification, links and date."""
        self.ensure_one()
        vals = self._cmc_reversal_vals(self.cmc_competence_date or self.date)
        # why no competence: only _cmc_shift_late_lines moves a date, and it records the original one
        vals.update({"amount": amount, "unit_amount": unit_amount, "cmc_competence_date": False})
        for fname in self._cmc_operational_link_fields():
            if linked := self[fname]:
                vals[fname] = [Command.set(linked.ids)] if self._fields[fname].type == "many2many" else linked.id
        # why: not copied by the ORM, and the correction of such a line is one too
        vals.update({fname: True for fname in ("cmc_is_relocation", "cmc_excluded") if self[fname]})
        return vals

    def _cmc_settle(self, plan, rewrite=False):
        """FS-0112 §7.0: bring the lines of each document to its current value, never writing a closed line.

        plan: [(booked lines, wanted amount, wanted units, values of a new line)]. The difference is computed on all the booked
        lines; `rewrite` puts it on the original line while its month is open, else it is a new line. Returns the new lines."""
        prefetch = [line_id for booked, *_rest in plan for line_id in booked.ids]
        create_vals, differences = [], []
        for booked, amount, units, vals in plan:
            booked = booked.with_prefetch(prefetch)
            company = booked[:1].company_id or self.env["res.company"].browse(vals.get("company_id")) or self.env.company
            delta = company.currency_id.round(amount - sum(booked.mapped("amount")))
            delta_units = units - sum(booked.mapped("unit_amount"))
            if company.currency_id.is_zero(delta) and float_is_zero(delta_units, precision_digits=6):
                continue
            if booked:
                original = min(booked, key=lambda line: (line.cmc_competence_date or line.date, line.id))
                differences.append((original.id, delta, delta_units, vals))
            else:
                create_vals.append({**vals, "amount": delta, "unit_amount": delta_units})
        originals = self.browse([line_id for line_id, *_rest in differences])
        open_ids = set(originals._cmc_open_lines().ids) if rewrite else set()
        writes = defaultdict(list)
        for original, (line_id, delta, delta_units, vals) in zip(originals, differences, strict=True):
            if line_id in open_ids:
                writes[original.amount + delta, original.unit_amount + delta_units].append(line_id)
                continue
            new_vals = original._cmc_difference_vals(delta, delta_units)
            # why: an original core booked may have no nature or link yet, the caller knows them
            new_vals.update({
                fname: value for fname, value in vals.items() if fname.startswith("cmc_") and value and not new_vals.get(fname)
            })
            create_vals.append(new_vals)
        for (amount, units), ids in writes.items():
            self.browse(ids).with_context(cmc_auto_classify=CMC_AUTO).write({"amount": amount, "unit_amount": units})
        if "employee_id" in self._fields:
            # why: hr_timesheet looks the employee of the user up for every new line, and a system line has none
            for vals in create_vals:
                vals.setdefault("employee_id", False)
        return self.with_context(cmc_auto_classify=CMC_AUTO).create(create_vals) if create_vals else self.browse()

    def _cmc_settle_distribution(self, core, distribution, amount, unit_amount, obj, additive=False):
        """Core re-distributes the lines of a document (`core` = the bound ``_perform_analytic_distribution``): it keeps
        doing it while they are all open and of one month, else the rule above applies. Returns the values to create."""
        # why sudo: the lines are system data, whoever corrects the document
        lines = self.sudo()
        columns = self._get_plan_fnames()
        groups = lines.grouped(lambda line: tuple(line[column].id for column in columns))
        closed = lines - lines._cmc_open_lines()
        if additive or not any(
            group & closed or len({day.replace(day=1) for day in group.mapped("date")}) > 1 for group in groups.values()
        ):
            return core(distribution, amount, unit_amount, self, obj, additive=additive)
        # why a pass on no lines: it returns what each account should hold in total
        wanted = {
            tuple(vals.get(column) or False for column in columns): vals
            for vals in core(distribution, amount, unit_amount, self.browse(), obj)
        }
        day = min(line.cmc_competence_date or line.date for line in lines)
        plan, gone = [], lines.browse()
        for key, group in groups.items():
            vals = wanted.pop(key, {})
            if not vals and not group & closed:
                gone |= group
                continue
            plan.append((group, vals.get("amount", 0.0), vals.get("unit_amount", 0.0), vals))
        gone.unlink()
        lines._cmc_settle(plan, rewrite=True)
        return [{**vals, "date": day} for vals in wanted.values()]

    def _cmc_offset_instead_of_unlink(self):
        """Core deletes what a document no longer costs: a group with a closed line, or lines of several months, stays and
        is brought to zero. Returns the lines that stay."""
        # why sudo: as above
        lines = self.sudo()
        fnames = [*self._get_plan_fnames(), "cmc_cost_element_id", *self._cmc_operational_link_fields()]
        groups = lines.grouped(lambda line: tuple(tuple(sorted(line[fname].ids)) for fname in fnames))
        closed = lines - lines._cmc_open_lines()
        kept = [
            group for group in groups.values()
            if group & closed or len({day.replace(day=1) for day in group.mapped("date")}) > 1
        ]
        lines._cmc_settle([(group, 0.0, 0.0, {}) for group in kept])
        return self.browse([line_id for group in kept for line_id in group.ids])

    def _cmc_reverse_closed_lines(self):
        """DL-021: accounting deletes the lines of a closed month with a journal item: they stay, detached,
        and a reversal is born in the first open month. Returns the lines that are really deleted."""
        Period = self.env["cmc.control.period"]
        closed = Period._cmc_closed_keys(self._cmc_period_keys())
        late = self.filtered(lambda line: line.move_line_id and (line.company_id.id, False, line.date.replace(day=1)) in closed)
        if not late:
            return self
        first_open = {}
        vals_list = []
        to_reverse = late.filtered(lambda line: not line.cmc_excluded)
        for line in to_reverse:
            key = (line.company_id, line.date.replace(day=1))
            if key not in first_open:
                first_open[key] = Period._cmc_first_open_date(*key)
            vals_list.append(line._cmc_reversal_vals(first_open[key]))
        # why AUTO: the reversal repeats the classification of the original, it is not a manual one
        reversals = self.with_context(cmc_auto_classify=CMC_AUTO).create(vals_list)
        # why sudo: the accountant who resets a bill is not the owner of the line (timesheet write checks refuse a
        # foreign line); the sentinel limits the write to the detaching and the link to the reversal
        detach = late.sudo().with_context(cmc_gl_detach=CMC_GL_DETACH, skip_analytic_sync=True)
        # why the account is written: its compute follows the journal item and would empty it
        for account, group in detach.grouped("general_account_id").items():
            group.write({"move_line_id": False, "general_account_id": account.id})
        for line, reversal in zip(to_reverse, reversals, strict=True):
            line.sudo().with_context(cmc_gl_detach=CMC_GL_DETACH).write({"cmc_reversal_id": reversal.id})
        return self - late

    def unlink(self):
        self._cmc_check_relocation_lock()
        rest = self._cmc_reverse_closed_lines()
        if CmcOperational.of(self):
            rest -= rest._cmc_offset_instead_of_unlink()
        self.env["cmc.control.period"]._cmc_check_open_many(rest._cmc_period_unlink_keys())
        rows = rest._cmc_capacity_rows()
        res = super(AccountAnalyticLine, rest).unlink()
        rest._cmc_touch_capacity(rows)
        return res
