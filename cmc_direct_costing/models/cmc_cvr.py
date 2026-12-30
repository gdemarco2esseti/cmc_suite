import math
from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, float_is_zero, float_round, formatLang

from odoo.addons.cmc_base.models import cmc_utils
from odoo.addons.cmc_base.models.cmc_utils import qty_rounding, spread

# ratio fields carry 4 decimals (see mc_ratio digits): compare them at that step,
# never at the currency step
RATIO_ROUNDING = 0.0001

# set on the write of a derived fixed cost: the caller refreshes warning and curve itself.
# why a sentinel: the context travels over RPC, so a plain True could be forged by a
# client; an ``object()`` cannot be serialised (same as CMC_AUTO in cmc_base).
_DERIVING = object()

# choosing one of these proposes the parameters again (FS-0303)
SOURCE_KEYS = ("source_type", "margin_run_id", "version_id", "object_type", "product_id", "categ_id", "is_multiproduct")
PARAMETERS = ("price_unit", "variable_unit", "fixed_cost", "volume")


def whole_units(quantity):
    """Rounded up to the unit, the noise of the floats aside: 1000.0000000000035 is 1,000 units."""
    return math.ceil(float_round(quantity, precision_digits=6))

LEVERS = [("price", "Price"), ("volume", "Volume"), ("variable_unit", "Unit variable cost"), ("fixed_cost", "Fixed cost")]


class CmcCvrAnalysis(models.Model):
    _name = "cmc.cvr.analysis"
    _description = "Cost-Volume-Profit / Break-even Analysis"
    _order = "date_to desc, name"
    _check_company_auto = True

    # a write on any of these invalidates the plotted break-even curve
    CURVE_TRIGGERS = frozenset(
        {"price_unit", "variable_unit", "fixed_cost", "is_multiproduct", "mode", "center_id", "date_from", "date_to",
         "line_ids", "common_fixed_share", *SOURCE_KEYS}
    )
    # a write on any of these changes the source of the actual-mode fixed cost
    FIXED_COST_TRIGGERS = frozenset({"mode", "center_id", "date_from", "date_to", "source_type"})

    name = fields.Char(required=True, default=lambda s: s.env._("CVR Analysis"))
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", index=True,
        check_company=True, domain="[('cmc_center_type', '!=', False)]",
    )
    date_from = fields.Date(required=True, default=fields.Date.context_today)
    date_to = fields.Date(required=True, default=fields.Date.context_today)
    mode = fields.Selection(
        [("consuntivo", "Actual (derived)"), ("simulazione", "Simulation (override)")],
        default="consuntivo", required=True,
    )
    is_multiproduct = fields.Boolean()

    # inputs (manual; fixed cost derivable from the center)
    # 6 decimals: revenue / quantity x quantity must give the revenue back (FS-0303 §8.3)
    price_unit = fields.Float(string="Unit Price (p)", digits=(16, 6))
    variable_unit = fields.Float(string="Unit Variable Cost (v)", digits=(16, 6))
    # plain stored value: an editable compute that skips branches is nulled by
    # the ORM for the records it leaves unset (a CF typed in simulation mode was
    # silently reset), and no @api.depends can track the analytic lines behind
    # the actual mode. It is derived on change and by action_recompute() instead.
    fixed_cost = fields.Monetary(string="Fixed Cost (CF)")
    target_profit = fields.Monetary(string="Target Profit (Uo)")
    volume = fields.Float(string="Volume (Q)", digits="Product Unit")
    target_basis = fields.Selection(
        [("pretax", "Pre-tax profit"), ("after_tax", "After-tax profit"), ("margin_pct", "% of sales")],
        default="pretax", required=True,
    )
    tax_rate = fields.Float(string="Tax Rate %", digits=(16, 2))
    target_margin_pct = fields.Float(string="Target Margin %", digits=(16, 2))
    range_warning = fields.Text(readonly=True, copy=False)
    assumptions = fields.Text(readonly=True, copy=False, help="Cost functions behind the fixed cost and the months outside their range.")
    # what-if scratch inputs of the Sensitivity page
    sens_pct = fields.Float(string="Change %", default=10.0, digits=(16, 2))
    iso_lever = fields.Selection(LEVERS, string="If this changes", default="fixed_cost")
    iso_pct = fields.Float(string="By %", default=10.0, digits=(16, 2))
    iso_compensate = fields.Selection(LEVERS, string="Compensate with", default="price")
    alt_variable_unit = fields.Monetary(string="Alternative Unit Variable Cost")
    alt_fixed_cost = fields.Monetary(string="Alternative Fixed Cost")
    sensitivity_html = fields.Html(compute="_compute_whatif", sanitize=False)
    iso_profit_html = fields.Html(compute="_compute_whatif", sanitize=False)
    structure_html = fields.Html(compute="_compute_whatif", sanitize=False)

    line_ids = fields.One2many("cmc.cvr.line", "analysis_id")
    curve_ids = fields.One2many("cmc.cvr.curve", "analysis_id")

    # derived outputs
    mc_unit = fields.Monetary("Unit MC (p-v)", compute="_compute_cvr", store=True)
    mc_ratio = fields.Float(
        "MC Ratio", compute="_compute_cvr", store=True, digits=(16, 4)
    )
    has_breakeven = fields.Boolean(
        "Break-even Exists", compute="_compute_cvr", store=True
    )
    bep_qty = fields.Float(
        "Break-even Qty (Q*)", compute="_compute_cvr", store=True,
        digits="Product Unit",
    )
    bep_revenue = fields.Monetary("Break-even Revenue", compute="_compute_cvr", store=True)
    target_qty = fields.Float(
        "Target-Profit Qty (Qo)", compute="_compute_cvr", store=True,
        digits="Product Unit",
    )
    target_profit_pretax = fields.Monetary("Pre-tax Target Profit", compute="_compute_cvr", store=True)
    target_revenue = fields.Monetary("Target Revenue", compute="_compute_cvr", store=True)
    margin_of_safety = fields.Monetary(
        "Margin of Safety", compute="_compute_cvr", store=True
    )
    mos_ratio = fields.Float(
        "Margin of Safety %", compute="_compute_cvr", store=True, digits=(16, 2)
    )
    operating_leverage = fields.Float(
        "Operating Leverage (LO)", compute="_compute_cvr", store=True, digits=(16, 2)
    )
    breakeven_missing = fields.Boolean(compute="_compute_breakeven_missing", help="No break-even, and there are data to say it.")
    leverage_status = fields.Selection(
        [("defined", "Defined"), ("undefined", "Not defined"), ("below_breakeven", "Below break-even")],
        string="Leverage Status", compute="_compute_cvr", store=True,
    )

    # whole units are new fields: the exact quantities above keep their meaning
    bep_units = fields.Float("Break-even Units", compute="_compute_cvr", store=True, digits=(16, 0))
    target_units = fields.Float("Target-Profit Units", compute="_compute_cvr", store=True, digits=(16, 0))
    extended_bep_qty = fields.Float("Extended Break-even Qty", compute="_compute_cvr", store=True, digits="Product Unit")
    extended_bep_units = fields.Float("Extended Break-even Units", compute="_compute_cvr", store=True, digits=(16, 0))
    extended_bep_revenue = fields.Monetary("Extended Break-even Revenue", compute="_compute_cvr", store=True)
    operating_result = fields.Monetary(compute="_compute_cvr", store=True)
    margin_of_safety_qty = fields.Float("Margin of Safety Qty", compute="_compute_cvr", store=True, digits="Product Unit")
    mix_mc_unit = fields.Float("Average Unit Margin", compute="_compute_cvr", store=True, digits=(16, 6))
    alt_mc_ratio = fields.Float("Alternative Mix: MC Ratio", compute="_compute_cvr", store=True, digits=(16, 4))
    alt_bep_revenue = fields.Monetary("Alternative Mix: Break-even Revenue", compute="_compute_cvr", store=True)
    alt_operating_result = fields.Monetary("Alternative Mix: Result", compute="_compute_cvr", store=True)
    alt_delta_result = fields.Monetary("Alternative Mix: Difference", compute="_compute_cvr", store=True)

    _dates_ok = models.Constraint(
        "CHECK(date_to >= date_from)", "End date must be on/after start date."
    )
    _price_non_negative = models.Constraint(
        "CHECK(price_unit >= 0 AND variable_unit >= 0)",
        "Price and variable cost cannot be negative.",
    )

    @api.constrains("fixed_cost", "volume", "source_type", "mode", "center_id", "date_from", "date_to")
    def _check_typed_quantities(self):
        # why typed only: the fixed costs read from a run or from the lines of a center may hold more credits than costs
        def is_derived(rec):
            return rec.mode == "consuntivo" and rec.center_id and rec.date_from and rec.date_to

        if self.filtered(lambda rec: rec.source_type == "manual" and (rec.volume < 0 or (rec.fixed_cost < 0 and not is_derived(rec)))):
            raise ValidationError(self.env._("Fixed cost and volume cannot be negative."))

    @api.constrains("tax_rate")
    def _check_tax_rate(self):
        if self.filtered(lambda rec: not 0 <= rec.tax_rate < 100):
            raise ValidationError(self.env._("The tax rate must be at least 0 and below 100%."))

    # ---- fixed cost (actual mode) ---------------------------------------

    def _semi_variable_fixed_share(self, centers, date_from, date_to, company):
        """M21 / K4: {center_id: fixed part of its semi-variable cost}, the K4 warning, {center_id: assumptions}. One read, one split."""
        Line = self.env["account.analytic.line"]
        # why sudo: a certified figure must not depend on the lines the user can see (same rule as _cmc_cost_groups)
        base = Domain(Line._cmc_cost_base_domain()) & Domain("cmc_behavior", "=", "semi_variable") \
            & Domain("company_id", "in", [False, company.id]) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
        rows = []
        for plan, accounts in centers.grouped("plan_id").items():
            if plan:
                rows += Line.sudo()._cmc_cost_read_group(
                    base & Domain(plan._column_name(), "in", accounts.ids) & Line._cmc_first_center_domain(plan._column_name()), groupby=[plan._column_name(), "cmc_cost_element_id", "date:month"])
        split = self.env["cmc.cost.function"]._cmc_split_semi_variable(rows, company)
        share = defaultdict(float)
        for (center_id, _element, _month), part in split["split"].items():
            share[center_id] += part["fixed"]
        return share, split["warning"], split["center_assumptions"]

    def _cmc_actual_batches(self):
        """{(company, date_from, date_to): the actual-mode analyses with a center}: one derivation per key."""
        return self.filtered(
            lambda rec: rec.source_type == "manual" and rec.mode == "consuntivo" and rec.center_id and rec.date_from and rec.date_to
        ).grouped(lambda rec: (rec.company_id, rec.date_from, rec.date_to))

    def _derive_fixed_cost(self):
        """Pull the fixed cost of the center from its analytic lines: the fixed lines plus the fixed part of the
        semi-variable ones (M21). Only in actual mode: a simulation CF is typed by the user and kept as is.
        One cost query per (company, period), whatever the number of analyses. Returns {id: (K4 warning, assumptions)}."""
        derived = {}
        for (company, date_from, date_to), recs in self._cmc_actual_batches().items():
            groups = recs.center_id._cmc_cost_groups(date_from, date_to, behavior="fixed", company=company)
            share, warning, assumptions = self._semi_variable_fixed_share(recs.center_id, date_from, date_to, company)
            for rec in recs:
                derived[rec.id] = (warning, assumptions.get(rec.center_id.id))
                rec.with_context(cmc_deriving=_DERIVING).fixed_cost = (
                    groups.get(rec.center_id.id, 0.0) + share[rec.center_id.id] + rec.common_fixed_share)
        return derived

    def _refresh_range_warning(self, derived=None):
        """G-1: the break-even is a linear statement; say so when the volume or the break-even
        quantity leave the relevant range of a cost function of the center. One read for all.
        The K4 warning and the declared cost functions follow the derivation (`derived`); an actual-mode
        analysis missing there (typed fixed cost) is split here."""
        derived = dict(derived or {})
        for (company, date_from, date_to), recs in self.filtered(lambda rec: rec.id not in derived)._cmc_actual_batches().items():
            _share, warning, assumptions = self._semi_variable_fixed_share(recs.center_id, date_from, date_to, company)
            derived.update({rec.id: (warning, assumptions.get(rec.center_id.id)) for rec in recs})
        centers = self.center_id
        Function = self.env["cmc.cost.function"]
        functions = Function.search(Function._cmc_feeding_domain() & Domain("center_id", "in", centers.ids)) if centers else Function
        today = fields.Date.context_today(self)
        for rec in self:
            day = rec.date_to or today
            warnings = [
                warning
                for function in functions.filtered(lambda fn: fn.center_id == rec.center_id and fn.company_id == rec.company_id and fn._cmc_valid_on(day))
                for qty in (rec.volume, rec.bep_qty) if qty
                for warning in [function._cmc_range_warning(qty)] if warning
            ] if rec.center_id and not rec.is_multiproduct else []  # units of different products are no driver quantity
            warning, assumptions = derived.get(rec.id, (False, None))
            if warning:
                warnings.append(warning)
            warnings += rec._cmc_range_texts()
            rec.with_context(cmc_deriving=_DERIVING).write({"range_warning": "\n".join(warnings) or False, "assumptions": "\n".join(assumptions or []) or False})

    @api.onchange("mode", "center_id", "date_from", "date_to")
    def _onchange_fixed_cost_source(self):
        self._derive_fixed_cost()

    # ---- CVP maths -------------------------------------------------------

    @api.depends("has_breakeven", "is_multiproduct", "price_unit", "variable_unit", "line_ids")
    def _compute_breakeven_missing(self):
        for rec in self:
            typed = rec.line_ids if rec.is_multiproduct else rec.price_unit or rec.variable_unit
            rec.breakeven_missing = bool(typed) and not rec.has_breakeven

    @api.depends(
        "price_unit", "variable_unit", "fixed_cost", "target_profit", "volume",
        "is_multiproduct", "target_basis", "tax_rate", "target_margin_pct", "extra_charges", "mix_basis", "planned_revenue",
        "line_ids.qty", "line_ids.price_unit", "line_ids.variable_unit", "line_ids.mix_pct", "line_ids.alt_mix_pct",
    )
    def _compute_cvr(self):
        for rec in self:
            rec.update(rec._cmc_results())

    def _cmc_results(self):
        """{field: value} of every stored result."""
        self.ensure_one()
        currency = self.company_id.currency_id
        rounding = currency.rounding or 0.01
        mix = self._cmc_mix() if self.is_multiproduct else None
        results = dict.fromkeys((
            "extended_bep_qty", "extended_bep_units", "extended_bep_revenue", "bep_units", "target_units", "margin_of_safety_qty",
            "operating_result", "mix_mc_unit", "alt_mc_ratio", "alt_bep_revenue", "alt_operating_result", "alt_delta_result"), 0.0)
        if self.is_multiproduct and mix is None:
            # shares that cannot be read: no result is shown
            results.update(self._cvp_figures(0.0, 0.0, 0.0, 0.0, 0.0, [], rounding), operating_leverage=0.0, leverage_status="undefined")
            return results
        if mix:
            price, mc, volume = mix["price"], mix["mc"], mix["volume"]
        else:
            price, mc, volume = self.price_unit, self.price_unit - self.variable_unit, self.volume
        tuples = [(line.qty, line.price_unit, line.variable_unit) for line in self.line_ids] if mix and not mix["declared"] else []
        results.update(self._cvp_figures(
            price, price - mc, self.fixed_cost, self.target_profit, volume, tuples, rounding,
            self.target_basis, self.tax_rate, self.target_margin_pct,
        ))
        if mix:
            results.update(mc_unit=0.0, mix_mc_unit=mc)
        results["operating_result"] = currency.round(mc * volume - self.fixed_cost)
        if results["has_breakeven"]:
            exact = self.fixed_cost / mc
            extended = (self.fixed_cost + self.extra_charges) / mc
            results.update(
                bep_units=whole_units(exact), margin_of_safety_qty=volume - exact, extended_bep_qty=extended,
                extended_bep_units=whole_units(extended), extended_bep_revenue=currency.round(extended * price),
                target_units=whole_units(results["target_qty"]))
        if mix and mix["alternative"]:
            alt_price, alt_mc = mix["alternative"]
            revenue = price * volume
            ratio = alt_mc / alt_price if alt_price else 0.0
            alternative = currency.round(revenue * ratio - self.fixed_cost)
            results.update(
                alt_mc_ratio=ratio, alt_operating_result=alternative, alt_delta_result=alternative - results["operating_result"],
                alt_bep_revenue=currency.round(self.fixed_cost / ratio) if ratio > 0 else 0.0)
        return results

    @api.model
    def _cvp_figures(self, p, v, cf, target_profit, volume, mix, rounding, target_basis="pretax", tax_rate=0.0, target_margin_pct=0.0):
        """Pure CVP maths: {field: value} of the derived outputs. ``mix`` holds
        (qty, price, variable) per product of a multi-product analysis, else is
        empty. A margin below the currency step is rounding noise, not a margin:
        comparing bare floats turned v=9.999 against p=10.00 into a break-even
        quantity three orders of magnitude off."""
        pretax = target_profit / (1 - tax_rate / 100) if target_basis == "after_tax" and tax_rate < 100 else target_profit
        if mix:
            tot_rev = sum(qty * price for qty, price, _var in mix)
            tot_mc = sum(qty * (price - var) for qty, price, var in mix)
            has_rev = not float_is_zero(tot_rev, precision_rounding=rounding)
            ratio = (tot_mc / tot_rev) if has_rev else 0.0
            positive_mc = float_compare(tot_mc, 0.0, precision_rounding=rounding) > 0
            tot_qty = sum(qty for qty, _price, _var in mix)
            res = {
                "mc_unit": 0.0,
                "mc_ratio": ratio,
                "has_breakeven": positive_mc and has_rev,
                # constant mix: Q* = CF / sum(alpha_j x mc_j) with alpha_j = qty_j / sum(qty)
                "bep_qty": cf * tot_qty / tot_mc if positive_mc and tot_qty > 0 else 0.0,
                "bep_revenue": (cf / ratio) if positive_mc and not float_is_zero(ratio, precision_rounding=RATIO_ROUNDING) else 0.0,
                "target_qty": 0.0,
                "target_revenue": 0.0,
            }
            mc_total, actual_rev = tot_mc, tot_rev
        else:
            mc = p - v
            has_price = not float_is_zero(p, precision_rounding=rounding)
            ratio = (mc / p) if has_price else 0.0
            has_breakeven = float_compare(mc, 0.0, precision_rounding=rounding) > 0
            res = {"mc_unit": mc, "mc_ratio": ratio, "has_breakeven": has_breakeven,
                   "bep_qty": 0.0, "bep_revenue": 0.0, "target_qty": 0.0}
            if has_breakeven:
                res["bep_qty"] = cf / mc
                res["bep_revenue"] = (
                    (cf / ratio) if not float_is_zero(ratio, precision_rounding=RATIO_ROUNDING) else 0.0
                )
                res["target_qty"] = (pretax + cf) / mc
            if target_basis == "margin_pct":
                # Frost: profit = PM x sales -> Q = CF / (p - v - PM x p), unreachable when that is <= 0
                margin = mc - target_margin_pct / 100 * p
                reachable = float_compare(margin, 0.0, precision_rounding=rounding) > 0
                res["target_qty"] = cf / margin if reachable else 0.0
                pretax = target_margin_pct / 100 * p * res["target_qty"]
            res["target_revenue"] = float_round(res["target_qty"] * p, precision_rounding=rounding)
            mc_total, actual_rev = mc * volume, p * volume
        # monetary outputs at the currency step, as the stored fields hold
        # them: margin and ratio are derived from the rounded figures
        res["bep_revenue"] = float_round(res["bep_revenue"], precision_rounding=rounding)
        res["target_profit_pretax"] = float_round(pretax, precision_rounding=rounding)
        # F06: no break-even -> no margin of safety (not "the whole revenue")
        res["margin_of_safety"] = float_round(actual_rev - res["bep_revenue"], precision_rounding=rounding) if res["has_breakeven"] else 0.0
        res["mos_ratio"] = (
            res["margin_of_safety"] / actual_rev * 100
            if res["has_breakeven"] and not float_is_zero(actual_rev, precision_rounding=rounding)
            else 0.0
        )
        # operating leverage LO = MC_total / UO (guard near-zero UO, not just 0)
        uo = mc_total - cf
        # UO = 0 -> LO tends to infinity: stated as "undefined", never as a fake 0.00
        undefined = float_is_zero(uo, precision_rounding=rounding)
        res["operating_leverage"] = 0.0 if undefined else mc_total / uo
        res["leverage_status"] = "undefined" if undefined else "below_breakeven" if uo < 0 else "defined"
        return res

    # ---- sensitivity, iso-profit, cost structures (DC-08) -----------------

    def _cmc_profit(self, price=None, volume=None, variable_unit=None, fixed_cost=None):
        self.ensure_one()
        price = self.price_unit if price is None else price
        volume = self.volume if volume is None else volume
        variable_unit = self.variable_unit if variable_unit is None else variable_unit
        fixed_cost = self.fixed_cost if fixed_cost is None else fixed_cost
        return (price - variable_unit) * volume - fixed_cost

    def _cmc_levers(self):
        self.ensure_one()
        return {"price": self.price_unit, "volume": self.volume, "variable_unit": self.variable_unit, "fixed_cost": self.fixed_cost}

    def _cmc_sensitivity(self, pct):
        """Profit when each lever moves by `pct` %, the others unchanged."""
        self.ensure_one()
        base = self._cmc_profit()
        rows = []
        for lever, value in self._cmc_levers().items():
            profit = self._cmc_profit(**{lever: value * (1 + pct / 100)})
            rows.append({
                "lever": lever, "base_profit": base, "profit": profit, "delta": profit - base,
                "delta_pct": (profit - base) / abs(base) * 100 if base else 0.0,
            })
        return rows

    def _cmc_iso_profit(self, lever, pct, compensate):
        """% change of `compensate` keeping the profit unchanged when `lever` moves by `pct` %."""
        self.ensure_one()
        levers = self._cmc_levers()
        if lever not in levers or compensate not in levers or lever == compensate:
            raise UserError(self.env._("Choose two different levers among price, volume, variable cost and fixed cost."))
        base = self._cmc_profit()
        new = dict(levers)
        new[lever] = levers[lever] * (1 + pct / 100)
        price, volume, var, fixed = new["price"], new["volume"], new["variable_unit"], new["fixed_cost"]
        if compensate == "price" and volume:
            target = (base + fixed) / volume + var
        elif compensate == "volume" and price > var:
            target = (base + fixed) / (price - var)
        elif compensate == "variable_unit" and volume:
            target = price - (base + fixed) / volume
        elif compensate == "fixed_cost":
            target = (price - var) * volume - base
        else:
            target = None
        if target is None or not levers[compensate]:
            raise UserError(self.env._("No change of %(lever)s restores the profit.", lever=dict(self._fields["iso_lever"]._description_selection(self.env))[compensate]))
        return (target / levers[compensate] - 1) * 100

    def _cmc_compare_structure(self, variable_unit, fixed_cost, pct=20.0):
        """Current structure vs (variable_unit, fixed_cost) at the same price and volume."""
        self.ensure_one()
        current = self._cmc_profit()
        alternative = self._cmc_profit(variable_unit=variable_unit, fixed_cost=fixed_cost)
        structures = {"current": (self.variable_unit, self.fixed_cost), "alternative": (variable_unit, fixed_cost)}
        figures = {}
        for name, (variable, fixed) in structures.items():
            margin = self.price_unit - variable
            figures["breakeven_%s" % name] = fixed / margin if margin > 0 else None
            for direction, sign in (("up", 1), ("down", -1)):
                figures["profit_%s_%s" % (direction, name)] = self._cmc_profit(
                    volume=self.volume * (1 + sign * pct / 100), variable_unit=variable, fixed_cost=fixed)
        return {
            **figures,
            "indifference_qty": cmc_utils.indifference_qty(self.fixed_cost, self.variable_unit, fixed_cost, variable_unit),
            "profit_current": current,
            "profit_alternative": alternative,
            "leverage_current": (self.price_unit - self.variable_unit) * self.volume / current if current else None,
            "leverage_alternative": (self.price_unit - variable_unit) * self.volume / alternative if alternative else None,
        }

    @api.depends(
        "price_unit", "variable_unit", "fixed_cost", "volume", "is_multiproduct", "sens_pct",
        "iso_lever", "iso_pct", "iso_compensate", "alt_variable_unit", "alt_fixed_cost",
    )
    def _compute_whatif(self):
        labels = dict(self._fields["iso_lever"]._description_selection(self.env))

        def number(value):
            return "-" if value is None else formatLang(self.env, value, digits=2)

        for rec in self:
            rec.sensitivity_html = rec.iso_profit_html = rec.structure_html = False
            if rec.is_multiproduct:
                continue
            rows = Markup("").join(
                Markup("<tr><td>%s</td><td>%.2f</td><td>%.2f</td><td>%.2f %%</td></tr>")
                % (labels[row["lever"]], row["profit"], row["delta"], row["delta_pct"])
                for row in rec._cmc_sensitivity(rec.sens_pct)
            )
            rec.sensitivity_html = Markup(
                "<table class='table table-sm'><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>%s</table>"
            ) % (self.env._("Lever"), self.env._("Profit"), self.env._("Change"), self.env._("Change %"), rows)
            try:
                rec.iso_profit_html = Markup("<p>%s: %s %%</p>") % (
                    labels[rec.iso_compensate], number(rec._cmc_iso_profit(rec.iso_lever, rec.iso_pct, rec.iso_compensate)),
                )
            except UserError as err:
                rec.iso_profit_html = Markup("<p class='text-danger'>%s</p>") % err.args[0]
            cmp = rec._cmc_compare_structure(rec.alt_variable_unit, rec.alt_fixed_cost)
            rec.structure_html = Markup("<p>%s: %s<br/>%s: %s / %s<br/>%s: %s / %s</p>") % (
                self.env._("Indifference quantity"), number(cmp["indifference_qty"]),
                self.env._("Profit (current / alternative)"), number(cmp["profit_current"]), number(cmp["profit_alternative"]),
                self.env._("Operating leverage (current / alternative)"),
                number(cmp["leverage_current"]), number(cmp["leverage_alternative"]),
            )

    def action_recompute(self):
        # re-derive the fixed cost from current analytic lines (consuntivo),
        # then rebuild the break-even curve — never from a stale CF
        self._refresh_range_warning(self._derive_fixed_cost())
        self._build_curve()
        self._cmc_check_computable()
        return True

    def _cmc_check_computable(self):
        """«Calcola» says why there is no result; create and write never do."""
        for rec in self:
            if rec.is_multiproduct:
                rec._cmc_check_mix()
                continue
            if not rec.has_breakeven:
                raise UserError(self.env._(
                    "The price (%(price)s) does not exceed the unit variable cost (%(variable)s): contribution margin null or negative, "
                    "no break-even possible at any volume", price=formatLang(self.env, rec.price_unit, digits=2),
                    variable=formatLang(self.env, rec.variable_unit, digits=2)))
            if rec.target_basis == "after_tax" and rec.target_profit and not rec.tax_rate:
                raise UserError(self.env._("Enter the tax rate for the net target profit"))

    # ---- break-even curve ------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._cmc_complete_vals(vals) for vals in vals_list]
        reasons = [(vals.pop("change_reason", False) or "").strip() for vals in vals_list]
        records = super(CmcCvrAnalysis, self.with_context(cmc_parent=_DERIVING)).create(vals_list).with_env(self.env)
        if self.env.context.get("cmc_cvr_copy") is not _DERIVING:
            records._cmc_after_create(vals_list, reasons)
        # explicit fixed_cost wins; create preserves vals order. A fixed_cost
        # coming only from context (default_fixed_cost) is not in vals_list and is
        # overridden by the derivation in actual mode, as intended.
        derived = records.browse(
            [r.id for r, v in zip(records, vals_list) if "fixed_cost" not in v]
        )._derive_fixed_cost()
        records._refresh_range_warning(derived)
        records._build_curve()
        return records

    def copy(self, default=None):
        # why: a duplicate keeps the figures and their source as they are, it reads nothing again
        default = dict(default or {})
        if {"source_json", "line_ids"} & default.keys():
            raise UserError(self.env._("The values read from the source are written by the system only."))
        reason = (default.pop("change_reason", False) or "").strip()
        copies = super(CmcCvrAnalysis, self.with_context(cmc_cvr_copy=_DERIVING)).copy(default).with_env(self.env)
        # a figure given to the duplicate in place of the one read is a change as any other
        for record in copies.filtered(lambda record: record.source_type != "manual"):
            record._cmc_log(record._cmc_typed_changes(default), reason)
        return copies

    def write(self, vals):
        if self.env.context.get("cmc_deriving") is _DERIVING:
            return super().write(vals)
        vals = dict(vals)
        reason = (vals.get("change_reason") or "").strip()
        if "change_reason" in vals:
            vals["change_reason"] = False  # the reason of one change never justifies the next one
        if vals.get("cost_function_id"):
            vals = self._cmc_propose_range(vals)
        before = self._cmc_before_write()
        # the lines typed with a new source are compared after it: a sentinel, and only when the source really moves
        reload = _DERIVING if self and all(rec._cmc_moves_source(vals) for rec in self) else False
        res = super(CmcCvrAnalysis, self.with_context(cmc_parent=_DERIVING, cmc_change_reason=reason, cmc_reload=reload)).write(vals)
        self._cmc_after_write(before, vals, reason)
        derived = None
        if "fixed_cost" not in vals and self.FIXED_COST_TRIGGERS & vals.keys():
            derived = self._derive_fixed_cost()  # before the curve, which reads fixed_cost
        self._refresh_range_warning(derived)
        # the curve is a snapshot of the parameters: never leave the tab showing
        # points computed from the previous ones
        if self.CURVE_TRIGGERS & vals.keys():
            self._build_curve()
        return res

    def _build_curve(self):
        """(Re)build the plotted points. No break-even (or a zero one, whose
        four samples would collapse on the origin) means no curve at all."""
        self.curve_ids.unlink()
        qty_step = qty_rounding(self.env)
        vals_list = []
        for rec in self:
            if rec.is_multiproduct or not rec.has_breakeven:
                continue
            if float_is_zero(rec.bep_qty, precision_rounding=qty_step):
                continue
            p, v, cf = rec.price_unit, rec.variable_unit, rec.fixed_cost
            # why: bep_qty is stored rounded to the quantity digits, so revenue and
            # cost computed on it differ by a few cents at the break-even point
            bep = cf / (p - v)
            vals_list += [
                {
                    "analysis_id": rec.id,
                    "volume": q,
                    "revenue": p * q,
                    "total_cost": cf + v * q,
                }
                for q in (0.0, bep, bep * 1.5, bep * 2)
            ]
        if vals_list:
            self.env["cmc.cvr.curve"].create(vals_list)


class CmcCvrLine(models.Model):
    _name = "cmc.cvr.line"
    _description = "CVR Product Line (mix)"

    analysis_id = fields.Many2one(
        "cmc.cvr.analysis", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="analysis_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="analysis_id.currency_id")
    product_id = fields.Many2one("product.product")
    qty = fields.Float(digits="Product Unit")
    price_unit = fields.Float(digits=(16, 6))
    variable_unit = fields.Float(digits=(16, 6))
    mc_unit = fields.Monetary(compute="_compute_mc", store=True)
    mix_share = fields.Float(compute="_compute_bep_share", store=True, digits=(16, 4))
    bep_qty = fields.Float(compute="_compute_bep_share", store=True, digits="Product Unit")
    bep_revenue = fields.Monetary(compute="_compute_bep_share", store=True)

    _price_non_negative = models.Constraint(
        "CHECK(price_unit >= 0 AND variable_unit >= 0)",
        "Price and variable cost cannot be negative.",
    )

    @api.depends("price_unit", "variable_unit")
    def _compute_mc(self):
        for line in self:
            line.mc_unit = line.price_unit - line.variable_unit

    @api.depends(
        "qty", "price_unit", "variable_unit", "mix_pct", "analysis_id.is_multiproduct", "analysis_id.mix_basis",
        "analysis_id.fixed_cost", "analysis_id.has_breakeven", "analysis_id.bep_revenue", "analysis_id.line_ids.qty",
        "analysis_id.line_ids.price_unit", "analysis_id.line_ids.variable_unit", "analysis_id.line_ids.mix_pct",
    )
    def _compute_bep_share(self):
        for analysis, lines in self.grouped("analysis_id").items():
            mix = analysis._cmc_mix() if analysis.is_multiproduct else None
            shares = mix["shares"] if mix else {}
            exact = analysis.fixed_cost / mix["mc"] if mix and analysis.has_breakeven else 0.0
            # from the exact break-even; the cents add up to the one of the header
            weights = {line: shares[line] * line.price_unit for line in shares}
            revenues = spread(analysis.bep_revenue, weights, analysis.currency_id.rounding) if exact and sum(weights.values()) else {}
            for line in lines:
                line.mix_share = shares.get(line, 0.0)
                line.bep_qty = shares.get(line, 0.0) * exact
                line.bep_revenue = revenues.get(line, 0.0)


class CmcCvrCurve(models.Model):
    _name = "cmc.cvr.curve"
    _description = "CVR Break-even Curve Point"
    _order = "volume"

    analysis_id = fields.Many2one(
        "cmc.cvr.analysis", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(
        related="analysis_id.company_id", store=True, index=True
    )
    currency_id = fields.Many2one(related="analysis_id.currency_id")
    volume = fields.Float(digits="Product Unit")
    revenue = fields.Monetary()
    total_cost = fields.Monetary()
