import logging
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, float_round

from .cmc_utils import largest_remainder, qty_rounding

_logger = logging.getLogger(__name__)


def _solve_linear(matrix, vector):
    """Gaussian elimination with partial pivoting for a small dense system
    matrix @ x = vector. Returns x. Raises ValueError if singular."""
    n = len(vector)
    a = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise ValueError("singular system")
        a[col], a[pivot] = a[pivot], a[col]
        piv = a[col][col]
        a[col] = [v / piv for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                factor = a[r][col]
                a[r] = [v - factor * a[col][i] for i, v in enumerate(a[r])]
    return [a[i][n] for i in range(n)]


class CmcClosingRun(models.Model):
    _name = "cmc.closing.run"
    _inherit = ["cmc.run.mixin"]
    _description = "Cost Center Closing Run"
    _order = "date_to desc, id desc"
    _check_company_auto = True

    name = fields.Char(required=True, default=lambda self: self.env._("Closing"))
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    method = fields.Selection(
        selection=[
            ("direct", "Direct"),
            ("step_down", "Step-down"),
            ("reciprocal", "Reciprocal"),
        ],
        required=True,
        default="direct",
    )
    step_order = fields.Selection(
        selection=[("auto", "Automatic"), ("service_share", "Share of service to other centers"), ("manual", "Manual sequence")],
        required=True,
        default="auto",
        help="Order in which the step-down method closes the centers.",
    )
    step_ids = fields.One2many("cmc.closing.step", "run_id", string="Closing Sequence")
    line_ids = fields.One2many("cmc.closing.line", "run_id")
    cost_analysis_ids = fields.One2many("cmc.cost.analysis.line", "run_id")

    fv_split_computed = fields.Boolean(
        string="Fixed/Variable Split", readonly=True, copy=False,
        help="Set by Compute: the cost received is split into fixed and variable. Closings computed before "
        "the split existed keep their figures and read as all fixed.",
    )

    _cmc_input_fields = ("company_id", "date_from", "date_to", "method", "step_order", "step_ids")
    _cmc_result_fields = ("line_ids", "cost_analysis_ids")
    _cmc_output_fields = ("fv_split_computed",)

    # ---- data gathering -------------------------------------------------

    def _centers(self):
        return self.env["account.analytic.account"].search(
            [
                ("cmc_center_type", "!=", False),
                ("company_id", "in", [False] + self.company_id.ids),
            ]
        )

    def _initial_costs(self, centers):
        return centers._cmc_cost_groups(
            self.date_from, self.date_to, company=self.company_id
        )

    def _proportion_maps(self, to_close, final_ids):
        """Build, in ONE query, the per-provider allocation proportions.
        Returns (prop_full, prop_final): provider_id -> {receiver_id: fraction}.
        prop_full normalizes over all receivers; prop_final over final ones only."""
        Service = self.env["cmc.center.service"]
        services = Service.search(
            Domain("provider_id", "in", to_close.ids)
            & Domain("company_id", "in", [False] + self.company_id.ids)
            & Service._cmc_period_domain(self.date_from, self.date_to)
        )
        qty_step = qty_rounding(self.env)
        raw = defaultdict(lambda: defaultdict(float))
        for svc in services:
            raw[svc.provider_id.id][svc.receiver_id.id] += svc.quantity

        def _normalize(weights):
            total = sum(weights.values())
            # a residual quantity is not an allocation base: dividing by it
            # would explode the proportions instead of reporting "no base"
            if float_compare(total, 0.0, precision_rounding=qty_step) <= 0:
                return {}
            return {rid: q / total for rid, q in weights.items()}

        prop_full, prop_final = {}, {}
        for pid in to_close.ids:
            weights = raw.get(pid, {})
            prop_full[pid] = _normalize(weights)
            prop_final[pid] = _normalize(
                {rid: q for rid, q in weights.items() if rid in final_ids}
            )
        return prop_full, prop_final

    @api.constrains("date_from", "date_to")
    def _check_dates_ordered(self):
        for run in self:
            if run.date_to < run.date_from:
                raise ValidationError(
                    self.env._("The period end date cannot precede its start date.")
                )

    def _conserve(self, total, raw):
        """Round raw {key: value} so the rounded parts re-sum to `total` exactly."""
        rounding = self.company_id.currency_id.rounding
        try:
            return largest_remainder(total, raw, rounding)
        except ValueError as err:
            raise ValidationError(
                self.env._("Allocation rounding failed to converge.")
            ) from err

    # ---- engine ---------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        centers = self._centers()
        initial = self._initial_costs(centers)
        # the center split is read once and handed to every step
        to_close = centers.filtered(
            lambda c: c.cmc_center_type in ("auxiliary", "intermediate")
        )
        final_ids = set(centers.filtered(lambda c: c.cmc_center_type == "final").ids)
        prop_full, prop_final = self._proportion_maps(to_close, final_ids)

        received, distributed = self._cmc_propagate(to_close, initial, prop_full, prop_final)
        initial_variable = centers._cmc_cost_groups(self.date_from, self.date_to, behavior="variable", company=self.company_id)
        received_variable = self._cmc_propagate_variable(to_close, initial_variable, prop_full, prop_final)

        vals = []
        for center in centers:
            ini = initial.get(center.id, 0.0)
            rec = received.get(center.id, 0.0)
            dist = distributed.get(center.id, 0.0)
            vals.append(
                {
                    "run_id": self.id,
                    "center_id": center.id,
                    "center_type": center.cmc_center_type,
                    "cost_initial": ini,
                    "cost_initial_variable": initial_variable.get(center.id, 0.0),
                    "cost_received": rec,
                    "cost_received_variable": received_variable.get(center.id, 0.0),
                    "cost_distributed": dist,
                    "cost_residual": ini + rec - dist,
                }
            )
        self.env["cmc.closing.line"].create(vals)
        self.fv_split_computed = True
        self._build_cost_analysis(centers, set(to_close.ids), final_ids, received)

    def _cmc_propagate(self, to_close, initial, prop_full, prop_final):
        if self.method == "reciprocal":
            return self._run_reciprocal(to_close, initial, prop_full)
        return self._run_sequential(to_close, initial, prop_full, prop_final)

    def _cmc_propagate_variable(self, to_close, initial_variable, prop_full, prop_final):
        """{center id: variable cost received}: the same method on the vector of the variable costs only, so
        every flow keeps the variable / total ratio of its origin (AD-129). Hook of the dual rate basis."""
        return self._cmc_propagate(to_close, initial_variable, prop_full, prop_final)[0]

    def _build_cost_analysis(self, centers, to_close, final_ids, received):
        """Materialize the cost-analysis matrix (center x element) in both
        pre- and post-ribaltamento states, tying out to this closing."""
        cost_by = centers._cmc_cost_groups(
            self.date_from, self.date_to, by_element=True, company=self.company_id
        )
        ribalt = self.env.ref(
            "cmc_base.cost_element_ribaltamento", raise_if_not_found=False
        )
        if not ribalt:
            # the record is noupdate="1", so a reinstall will not bring it back:
            # say it out loud instead of silently merging the reallocated cost
            # into the "no element" bucket
            _logger.warning(
                "cmc_base.cost_element_ribaltamento is missing: reallocated "
                "cost will be booked without a cost element."
            )
        type_by_id = {center.id: center.cmc_center_type for center in centers}
        vals = []
        for (cid, eid), amount in cost_by.items():
            vals.append(
                {"run_id": self.id, "center_id": cid, "center_type": type_by_id.get(cid), "element_id": eid,
                 "state": "pre", "amount": amount}
            )
            # post: to-close centers are emptied; others keep their own cost
            if cid not in to_close:
                vals.append(
                    {"run_id": self.id, "center_id": cid, "center_type": type_by_id.get(cid), "element_id": eid,
                     "state": "post", "amount": amount}
                )
        # finals absorb the reallocated auxiliary/intermediate cost
        for cid, amount in received.items():
            if cid in final_ids and amount:
                vals.append(
                    {"run_id": self.id, "center_id": cid, "center_type": type_by_id.get(cid),
                     "element_id": ribalt.id if ribalt else False,
                     "state": "post", "amount": amount}
                )
        # conservation guard: pre total must equal post total
        currency = self.company_id.currency_id
        pre_tot = sum(v["amount"] for v in vals if v["state"] == "pre")
        post_tot = sum(v["amount"] for v in vals if v["state"] == "post")
        if currency.compare_amounts(pre_tot, post_tot) != 0:
            raise ValidationError(
                self.env._(
                    "Cost analysis matrix not conserved: pre %(pre)s vs post %(post)s.",
                    pre=pre_tot,
                    post=post_tot,
                )
            )
        self.env["cmc.cost.analysis.line"].create(vals)

    def _ordered_providers(self, to_close, prop_full, initial):
        """Step-down order: by `step_order` (auto: centers serving more other to-close centers first)."""
        close_ids = set(to_close.ids)

        def serves_count(provider):
            return sum(1 for rid in prop_full.get(provider.id, {}) if rid in close_ids)

        def service_share(provider):
            return sum(w for rid, w in prop_full.get(provider.id, {}).items() if rid in close_ids and rid != provider.id)

        if self.step_order == "service_share":
            return to_close.sorted(key=lambda c: (-service_share(c), c.id))
        if self.step_order == "manual":
            return self._manual_providers(to_close, initial)
        return to_close.sorted(key=lambda c: (-serves_count(c), c.id))

    def _manual_providers(self, to_close, initial):
        """The listed centers in sequence; every to-close center with cost must be listed."""
        listed = self.step_ids.sorted(lambda step: (step.sequence, step.id)).center_id
        stray = listed - to_close
        missing = to_close.filtered(lambda c: initial.get(c.id) and c not in listed)
        if stray or missing:
            raise ValidationError(
                self.env._(
                    "The closing sequence must list every center to close that has cost, and only those. "
                    "Not to close: %(stray)s. Missing: %(missing)s.",
                    stray=", ".join(stray.mapped("display_name")) or "-",
                    missing=", ".join(missing.mapped("display_name")) or "-",
                )
            )
        return listed | (to_close - listed).sorted("id")

    def _run_sequential(self, to_close, initial, prop_full, prop_final):
        """Direct and step-down share the same sweep; they differ only in which
        receivers are eligible at each step."""
        received = defaultdict(float)
        distributed = defaultdict(float)
        current = {c.id: initial.get(c.id, 0.0) for c in to_close}

        order = to_close if self.method == "direct" else self._ordered_providers(
            to_close, prop_full, initial
        )
        closed = set()

        for provider in order:
            amount = current[provider.id]
            if self.method == "direct":
                props = prop_final.get(provider.id, {})
                hint = self.env._(
                    " (the direct method ignores services to other auxiliary centers)"
                )
            else:
                eligible = {
                    rid: w
                    for rid, w in prop_full.get(provider.id, {}).items()
                    if rid not in closed and rid != provider.id
                }
                total = sum(eligible.values())
                props = {rid: w / total for rid, w in eligible.items()} if total else {}
                hint = ""
            if amount and not props:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s cannot be closed: no allocation "
                        "base toward final centers.%(hint)s",
                        name=provider.display_name,
                        hint=hint,
                    )
                )
            shares = self._conserve(amount, {rid: w * amount for rid, w in props.items()})
            for rid, share in shares.items():
                received[rid] += share
                if rid in current:
                    current[rid] += share
            distributed[provider.id] = amount
            closed.add(provider.id)
        return received, distributed

    def _run_reciprocal(self, to_close, initial, prop_full):
        providers = list(to_close)
        n = len(providers)
        idx = {p.id: i for i, p in enumerate(providers)}
        total_initial = sum(initial.get(p.id, 0.0) for p in providers)

        for p in providers:
            if initial.get(p.id, 0.0) and not prop_full.get(p.id):
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s cannot be closed: it has cost but "
                        "renders no service.",
                        name=p.display_name,
                    )
                )

        final_ids = {
            rid
            for p in providers
            for rid in prop_full.get(p.id, {})
            if rid not in idx
        }
        if total_initial and not final_ids:
            raise ValidationError(
                self.env._(
                    "Reciprocal closing has no path to any final center: the "
                    "auxiliary centers only serve each other."
                )
            )

        # build (I - A^T): S = initial + sum_j prop[j][p] * S[j]
        amat = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
        for j_p in providers:
            j = idx[j_p.id]
            for rid, w in prop_full.get(j_p.id, {}).items():
                if rid in idx:  # provider receiver
                    amat[idx[rid]][j] -= w
        vector = [initial.get(p.id, 0.0) for p in providers]
        try:
            solved = _solve_linear(amat, vector)
        except ValueError as exc:
            raise ValidationError(
                self.env._("The reciprocal services form an unsolvable system.")
            ) from exc
        s = {providers[i].id: solved[i] for i in range(n)}

        received = defaultdict(float)
        distributed = defaultdict(float)
        final_raw = defaultdict(float)
        for p in providers:
            distributed[p.id] = s[p.id]
            for rid, w in prop_full.get(p.id, {}).items():
                flow = w * s[p.id]
                received[rid] += flow
                if rid not in idx:  # final receiver
                    final_raw[rid] += flow
        # enforce exact conservation on final absorption
        rounding = self.company_id.currency_id.rounding
        conserved = self._conserve(
            float_round(total_initial, precision_rounding=rounding), dict(final_raw)
        )
        for rid in final_raw:
            received[rid] = conserved.get(rid, received[rid])
        return received, distributed

    def _cmc_check_no_dependents(self):
        super()._cmc_check_no_dependents()
        # why sudo: the dependency must be seen whole whatever the user's rules
        linked = self.env["cmc.capacity.analysis"].sudo().search([("closing_run_id", "in", self.ids)])
        if linked:
            raise UserError(
                self.env._(
                    "%(runs)s is read by the capacity analyses %(analyses)s. Unlink it from them first.",
                    runs=", ".join(linked.closing_run_id.mapped("display_name")),
                    analyses=", ".join(linked.mapped("display_name")),
                )
            )


class CmcClosingLine(models.Model):
    _name = "cmc.closing.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Cost Center Closing Result Line"
    _order = "run_id, center_id"

    run_id = fields.Many2one(
        "cmc.closing.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    # restrict: a cascade would delete result rows of a computed closing at
    # database level, past the AD-001 lock, and change what costing reads
    center_id = fields.Many2one(
        "account.analytic.account", required=True, index=True, ondelete="restrict"
    )
    # frozen by Compute: a related field would be rewritten on the results of
    # a computed closing when the center is reclassified
    center_type = fields.Selection(
        selection=lambda self: self.env["account.analytic.account"]._fields["cmc_center_type"]._description_selection(self.env),
        readonly=True,
    )
    cost_initial = fields.Monetary()
    cost_initial_variable = fields.Monetary(help="Own cost with variable behavior (semi-variable and unclassified cost are fixed).")
    cost_received = fields.Monetary()
    cost_received_variable = fields.Monetary()
    cost_received_fixed = fields.Monetary(compute="_compute_cost_received_fixed")
    cost_distributed = fields.Monetary()
    cost_residual = fields.Monetary()

    @api.depends("cost_received", "cost_received_variable")
    def _compute_cost_received_fixed(self):
        for line in self:
            line.cost_received_fixed = line.cost_received - line.cost_received_variable


class CmcClosingStep(models.Model):
    _name = "cmc.closing.step"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Closing Sequence Step"
    _order = "sequence, id"
    _check_company_auto = True
    _cmc_run_field = "run_id"

    run_id = fields.Many2one("cmc.closing.run", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    center_id = fields.Many2one(
        "account.analytic.account", required=True, check_company=True, ondelete="restrict"
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)

    _run_center_uniq = models.UniqueIndex(
        "(run_id, center_id)", "A center appears once in the closing sequence."
    )
