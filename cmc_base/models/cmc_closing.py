import logging
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, format_date
from odoo.tools.misc import format_amount

from .cmc_quality_check import month_label
from .cmc_utils import largest_remainder, month_range, qty_rounding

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


def _largest_first(weights):
    """FS-0203: when two shares have the same remainder, the odd cent goes to the larger one."""
    return dict(sorted(weights.items(), key=lambda item: -item[1]))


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
        default=lambda self: self.env.company.cmc_closing_method,
    )
    version_id = fields.Many2one(
        "cmc.plan.version", string="Plan Version", check_company=True, domain="[('state', '=', 'done')]", index="btree_not_null",
        help="Empty = the actual costs. With an approved version the run closes its planned costs and gives the predetermined rates of the centers.",
    )
    step_order = fields.Selection(
        selection=[("service_share", "Share of service to other centers"), ("auto", "Number of centers served"), ("manual", "Manual sequence")],
        required=True,
        default="service_share",
        help="Order in which the step-down method closes the centers.",
    )
    step_ids = fields.One2many("cmc.closing.step", "run_id", string="Closing Sequence")
    line_ids = fields.One2many("cmc.closing.line", "run_id")
    cost_analysis_ids = fields.One2many("cmc.cost.analysis.line", "run_id")
    quota_ids = fields.One2many("cmc.closing.quota", "run_id", string="Charges")
    warning_text = fields.Text(string="Warnings", readonly=True, copy=False)
    applied_order = fields.Char(readonly=True, copy=False, help="Order the centers were closed in.")

    fv_split_computed = fields.Boolean(
        string="Fixed/Variable Split", readonly=True, copy=False,
        help="Set by Compute: the cost received is split into fixed and variable. Closings computed before "
        "the split existed keep their figures and read as all fixed.",
    )

    _cmc_input_fields = ("company_id", "date_from", "date_to", "method", "step_order", "step_ids", "version_id")
    _cmc_result_fields = ("line_ids", "cost_analysis_ids", "quota_ids")
    _cmc_output_fields = ("fv_split_computed", "warning_text", "applied_order")

    # ---- data gathering -------------------------------------------------

    @api.model
    def _cmc_label(self, center):
        return center.code or center.name

    def _cmc_method(self):
        """(method, step order): the ones of the run, or the ones a comparison asks for (nothing is written)."""
        return self.env.context.get("cmc_closing_method") or (self.method, self.step_order)

    def _cmc_period_label(self):
        first, last = month_label(self.env, self.date_from), month_label(self.env, self.date_to)
        return first if first == last else "%s - %s" % (first, last)

    def _centers(self):
        """Every cost center of the company, the period ones included (they take their share of the localized costs and
        stay as they are). An archived center is read too: its cost of the period does not disappear with it."""
        return self.env["account.analytic.account"].with_context(active_test=False).search(
            (Domain("cmc_center_type", "!=", False) | Domain("cmc_is_period", "=", True)) & Domain("company_id", "in", [False] + self.company_id.ids)
        )

    def _cmc_line_domain(self):
        return Domain("company_id", "in", [False] + self.company_id.ids) & Domain("date", ">=", self.date_from) & Domain("date", "<=", self.date_to)

    def _cmc_own_cells(self, centers):
        """{(center id, element id): [cost, variable part]} booked on the centers. Hook: a plan version reads its budget."""
        cells = defaultdict(lambda: [0.0, 0.0])
        for index, behavior in ((0, False), (1, "variable")):
            for key, amount in centers._cmc_cost_groups(self.date_from, self.date_to, behavior=behavior, by_element=True, company=self.company_id).items():
                cells[key][index] = amount
        return cells

    def _cmc_unassigned_cells(self):
        """{element id: [cost, variable part, number of lines]} of the indirect costs booked on no center."""
        if self.version_id:
            return {}
        # why sudo: a certified figure must not depend on who presses Compute; aggregates of the run company only
        Line = self.env["account.analytic.line"].sudo()
        domain = Line._cmc_unassigned_domain() & self._cmc_line_domain()
        cells = {}
        for element, amount, count in Line._read_group(domain, ["cmc_cost_element_id"], ["amount:sum", "__count"]):
            cells[element.id] = [-amount, 0.0, count]
        for element, amount in Line._read_group(domain & Domain("cmc_behavior", "=", "variable"), ["cmc_cost_element_id"], ["amount:sum"]):
            cells[element.id][1] = -amount
        return cells

    def _cmc_input_total(self, element_ids):
        """The cost the matrix must hold, read again without going through the cells: the lines on a center, plus the ones
        on no center whose nature a localization rule takes."""
        if self.version_id:
            return None
        # why sudo: same scope as the cells
        Line = self.env["account.analytic.line"].sudo()
        domain = Domain(Line._cmc_cost_base_domain()) & Line._cmc_center_domain()
        if element_ids:
            domain |= Line._cmc_unassigned_domain() & Domain("cmc_cost_element_id", "in", list(element_ids))
        return -(Line._read_group(domain & self._cmc_line_domain(), [], ["amount:sum"])[0][0] or 0.0)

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

    def _cmc_share(self, amount, weights):
        """`amount` split on {key: weight}, to the cent; the odd cents go to the largest remainder, then the first key."""
        total = sum(weights.values())
        currency = self.company_id.currency_id
        return self._conserve(currency.round(amount), {key: amount * weight / total for key, weight in weights.items()})

    # ---- localization (FS-0201) -------------------------------------------

    def _cmc_localize(self, cells, warnings):
        """Apply the localization rules by priority on the running matrix. Returns (cells left as booked,
        [quota vals]); raises when a cost without center has no rule and the company uses the rules."""
        rules = self.env["cmc.localization.rule"]._cmc_valid_for(self)
        unassigned = self._cmc_unassigned_cells()
        if not rules:
            left = sum(amount for amount, _variable, _count in unassigned.values())
            if not self.company_id.currency_id.is_zero(left):
                warnings.append(self.env._(
                    "%(count)s indirect cost lines (%(amount)s) have no center and stay out of the closing: add localization rules to include them.",
                    count=sum(count for _amount, _variable, count in unassigned.values()), amount=self._cmc_money(left),
                ))
            return cells, [], set()
        measures = self.env["cmc.measure.quantity"].sudo()._cmc_span_quantities(  # why sudo: see _cmc_unassigned_cells
            self.company_id, self.date_from, self.date_to, rules.driver_id, self.version_id)
        current = {key: list(value) for key, value in cells.items()}
        pool = {element: value[:2] for element, value in unassigned.items()}
        quotas, taken, seen = [], set(), {}
        for rule in rules:
            for element in rule.element_ids:
                key = (element.id, rule.sequence, rule.source, rule.source_center_id.id)
                if seen.setdefault(key, rule) != rule:
                    raise UserError(self.env._(
                        "The rules «%(first)s» and «%(second)s» both allocate «%(nature)s» in the period of the run: compute the months of each rule apart.",
                        first=seen[key].name, second=rule.name, nature=element.name,
                    ))
                source = pool if rule.source == "unassigned" else current
                source_key = element.id if rule.source == "unassigned" else (rule.source_center_id.id, element.id)
                if rule.source == "unassigned":
                    taken.add(element.id)
                amount, variable = source.pop(source_key, (0.0, 0.0))
                if self.company_id.currency_id.is_zero(amount) and self.company_id.currency_id.is_zero(variable):
                    continue
                values, notes = self._cmc_rule_values(rule, measures, amount)
                shares, variable_shares = self._cmc_share(amount, values), self._cmc_share(variable, values)
                total = sum(values.values())
                for center_id, value in values.items():
                    if not shares[center_id] and not variable_shares[center_id]:
                        continue
                    quotas.append({
                        "run_id": self.id, "kind": "localization", "localization_rule_id": rule.id, "rule_name": rule.name,
                        "provider_id": rule.source_center_id.id if rule.source == "collection" else False, "element_id": element.id,
                        "receiver_id": center_id, "driver_id": rule.driver_id.id, "base_value": value, "base_total": total,
                        "source_amount": amount, "amount": shares[center_id], "amount_variable": variable_shares[center_id],
                        "criterion": rule.criterion, "rationale": rule.rationale, "value_note": notes.get(center_id),
                    })
        missing = [
            self.env._(
                "%(count)s lines of the nature «%(nature)s» (%(amount)s) have neither a center nor a localization rule.",
                count=unassigned[element][2], nature=self.env["cmc.cost.element"].browse(element).name or self.env._("no nature"),
                amount=self._cmc_money(amount),
            )
            for element, (amount, _variable) in pool.items() if not self.company_id.currency_id.is_zero(amount)
        ]
        if missing:
            raise UserError("\n".join(missing))
        self._cmc_warn_direct_natures(rules, warnings)
        return current, quotas, taken

    def _cmc_rule_values(self, rule, measures, amount):
        """({center id: value of the parameter}, {center id: note}) of a localization rule."""
        values, notes = {}, {}
        for line in rule.line_ids:
            center = line.center_id
            value = line.value
            if rule.value_source == "measure":
                measured = measures.get((rule.driver_id.id, center.id))
                if measured is not None:
                    value = measured
                elif value:
                    notes[center.id] = self.env._(
                        "reference value - %(author)s, %(date)s",
                        author=line.value_author_id.name or "-", date=format_date(self.env, line.value_date) if line.value_date else "-",
                    )
                else:
                    raise UserError(self.env._(
                        "The measure «%(driver)s» of %(period)s is missing for the center %(center)s.",
                        driver=rule.driver_id.name, period=self._cmc_period_label(), center=self._cmc_label(center),
                    ))
            values[center.id] = value
        if float_compare(sum(values.values()), 0.0, precision_digits=6) <= 0:
            raise UserError(self.env._(
                "The parameter «%(driver)s» is 0 for all the centers of the rule «%(rule)s»: %(amount)s cannot be allocated.",
                driver=rule.driver_id.name, rule=rule.name, amount=self._cmc_money(amount),
            ))
        return values, notes

    def _cmc_warn_direct_natures(self, rules, warnings):
        # why sudo: a presence test on the lines of the run company
        Line = self.env["account.analytic.line"].sudo()
        rows = Line._read_group(
            Domain(Line._cmc_cost_base_domain()) & Line._cmc_center_domain(outside=True) & Domain("cmc_directness", "=", "direct")
            & Domain("cmc_cost_element_id", "in", rules.element_ids.ids) & self._cmc_line_domain(), ["cmc_cost_element_id"],
        ) if not self.version_id else []
        warnings += [
            self.env._("The nature «%s» is direct on the product: its direct lines are left out of the localization.", element.name) for (element,) in rows
        ]

    def _cmc_warn_direct_labour(self, centers, warnings):
        """FS-0202 AC-08: direct labour that goes through a center whose output is not labour hours."""
        if self.version_id:
            return
        labour = Domain("cmc_directness", "=", "direct") & Domain("cmc_cost_element_id.cmc_economic_class", "=", "personnel")
        suspects = centers.filtered(lambda c: c.cmc_center_type and c.cmc_output_driver_id and not c.cmc_output_driver_id.is_labour_hours)
        for center_id, amount in suspects._cmc_cost_groups(self.date_from, self.date_to, company=self.company_id, extra_domain=labour).items():
            if not self.company_id.currency_id.is_zero(amount):
                center = centers.browse(center_id)
                warnings.append(self.env._(
                    "Direct labour (%(amount)s) goes through the center %(center)s, which charges the products on %(driver)s: "
                    "the result differs from charging the labour directly.",
                    amount=self._cmc_money(amount), center=self._cmc_label(center), driver=center.cmc_output_driver_id.name,
                ))

    def _cmc_money(self, amount):
        return format_amount(self.env, amount, self.company_id.currency_id)

    # ---- bases of the closing (FS-0203) ------------------------------------

    def _cmc_bases(self, to_close, warnings):
        """{provider id: {"rule", "driver", "values": {receiver key: base}}}. The rule of a center comes first; the
        services typed without a rule still close the centers that have none."""
        rules = self.env["cmc.closing.rule"]._cmc_valid_for(self).filtered(lambda rule: rule.provider_id in to_close)
        twice = [provider for provider, group in rules.grouped("provider_id").items() if len(group) > 1]
        if twice:
            raise UserError(self.env._(
                "The center %(center)s has more than one closing rule in the period of the run: compute the months of each rule apart.",
                center=self._cmc_label(twice[0]),
            ))
        planned = rules.filtered(lambda rule: rule.value_source == "planned").value_version_id
        if planned and not self.env.context.get("cmc_closing_method"):
            self._cmc_record_usage(planned)
        values = rules._cmc_base_values(self)
        bases = {}
        for rule in rules:
            base = dict(values[rule.id])
            own = base.pop(rule.provider_id.id, 0.0)
            if own:
                warnings.append(self.env._(
                    "%(quantity)g %(driver)s of %(center)s on itself are left out of the base.",
                    quantity=own, driver=rule.driver_id.name, center=self._cmc_label(rule.provider_id),
                ))
            bases[rule.provider_id.id] = {"rule": rule, "driver": rule.driver_id, "values": base}
        Service = self.env["cmc.center.service"]
        for service in Service.search(
            Domain("rule_id", "=", False) & Domain("provider_id", "in", [c for c in to_close.ids if c not in bases])
            & Domain("company_id", "in", [False] + self.company_id.ids) & Service._cmc_period_domain(self.date_from, self.date_to)
        ):
            base = bases.setdefault(service.provider_id.id, {"rule": rules.browse(), "driver": service.driver_id, "values": defaultdict(float)})
            base["values"][service.receiver_id.id] += service.quantity
            if base["driver"] != service.driver_id:
                base["driver"] = service.driver_id.browse()
        return bases

    def _cmc_weights(self, bases):
        """{provider id: {receiver key: fraction}}; a residual quantity is not an allocation base: dividing by it would
        explode the proportions instead of reporting "no base"."""
        qty_step = qty_rounding(self.env)
        weights = {}
        for provider, base in bases.items():
            values = {key: value for key, value in base["values"].items() if value}
            total = sum(values.values())
            weights[provider] = {key: value / total for key, value in values.items()} if float_compare(total, 0.0, precision_rounding=qty_step) > 0 else {}
        return weights

    def _cmc_warn_non_insulating(self, bases, flows, warnings):
        rules = self.env["cmc.closing.rule"].union(*(base["rule"] for base in bases.values())).filtered(
            lambda rule: rule.base_type == "results" and rule.alternative_driver_id
        )
        if not rules:
            return
        measures = self.env["cmc.measure.quantity"].sudo()._cmc_span_quantities(  # why sudo: see _cmc_unassigned_cells
            self.company_id, self.date_from, self.date_to, rules.alternative_driver_id, self.version_id)
        for rule in rules:
            given = flows.get(rule.provider_id.id, {})
            values = {key: measures.get((rule.alternative_driver_id.id, key), 0.0) for key in given}
            if not sum(values.values()):
                continue
            insulating = self._cmc_share(sum(given.values()), values)
            for key, amount in given.items():
                moved = self.company_id.currency_id.round(amount - insulating[key])
                if moved > 0:
                    warnings.append(self.env._(
                        "The non-insulating base moves %(amount)s onto %(center)s compared to %(driver)s: its cost depends on the results of the others.",
                        amount=self._cmc_money(moved), center=self._cmc_label(self.env["account.analytic.account"].browse(key)),
                        driver=rule.alternative_driver_id.name,
                    ))

    # ---- engine ---------------------------------------------------------

    def _cmc_solve(self):
        """The whole closing of the run, computed and not written: `_cmc_compute` stores it, the comparison reads it."""
        self.ensure_one()
        currency = self.company_id.currency_id
        warnings = []
        centers = self._centers()
        cells, localized, taken = self._cmc_localize(self._cmc_own_cells(centers), warnings)
        initial, initial_variable = defaultdict(float), defaultdict(float)
        for (center, _element), (amount, variable) in cells.items():
            initial[center] += amount
            initial_variable[center] += variable
        for quota in localized:
            initial[quota["receiver_id"]] += quota["amount"]
            initial_variable[quota["receiver_id"]] += quota["amount_variable"]
        initial = {center: currency.round(amount) for center, amount in initial.items()}
        initial_variable = {center: currency.round(amount) for center, amount in initial_variable.items()}
        self._cmc_check_balance(self._cmc_input_total(taken), sum(initial.values()))
        centers = centers.filtered(lambda c: c.active or c.id in initial)
        # the center split is read once and handed to every step
        # a structure center stays a cost of the period unless a rule closes it on the productive ones
        structure = self.env["cmc.closing.rule"]._cmc_valid_for(self).provider_id.filtered("cmc_is_period")
        to_close = centers.filtered(lambda c: c.cmc_center_type in ("auxiliary", "intermediate") or c in structure)
        bases = self._cmc_bases(to_close, warnings)
        weights = self._cmc_weights(bases)
        charges = self._cmc_set_charges(to_close, bases, warnings)
        self._cmc_check_bases(to_close.filtered(lambda c: c.id not in charges), initial, bases, weights)
        order = self._ordered_providers(to_close, weights, initial)
        flows = self._cmc_flows(order, initial, weights, charges)
        # AD-129: the same method on the vector of the variable costs only, so every flow keeps the ratio of its origin
        flows_variable = self._cmc_flows(order, initial_variable, weights, charges, variable=True)
        self._cmc_warn_direct_labour(centers, warnings)
        self._cmc_warn_non_insulating(bases, flows, warnings)
        return {
            "centers": centers, "to_close": to_close, "cells": cells, "localized": localized, "initial": initial, "initial_variable": initial_variable,
            "bases": bases, "charges": charges, "order": order, "flows": flows, "flows_variable": flows_variable, "warnings": list(dict.fromkeys(warnings)),
        }

    def _cmc_check_balance(self, expected, allocated):
        """FS-0202 §11: the matrix holds every cost it was given."""
        tolerance = self.company_id.cmc_closing_tolerance
        if expected is not None and float_compare(abs(expected - allocated), tolerance, precision_digits=4) > 0:
            raise UserError(self.env._(
                "The cost analysis does not balance: input %(input)s, allocated %(allocated)s, difference %(difference)s over the tolerance of %(tolerance)s.",
                input=self._cmc_money(expected), allocated=self._cmc_money(allocated), difference=self._cmc_money(expected - allocated),
                tolerance=self._cmc_money(tolerance),
            ))

    def _cmc_check_bases(self, to_close, initial, bases, weights):
        for center in to_close.filtered(lambda c: initial.get(c.id) and not weights.get(c.id)):
            if center.id not in bases:
                raise ValidationError(self.env._(
                    "The center %(center)s has no closing rule valid for %(period)s: %(amount)s cannot be closed.",
                    center=self._cmc_label(center), period=self._cmc_period_label(), amount=self._cmc_money(initial[center.id]),
                ))
            raise ValidationError(self.env._(
                "The base «%(driver)s» is 0 in the period: the center %(center)s cannot be closed.",
                driver=bases[center.id]["driver"].name or "-", center=self._cmc_label(center),
            ))

    def _cmc_compute(self):
        self.ensure_one()
        if self.version_id:
            self._cmc_record_usage(self.version_id)
        solution = self._cmc_solve()
        received, distributed = defaultdict(float), defaultdict(float)
        received_variable, distributed_variable = defaultdict(float), defaultdict(float)
        for provider, shares in solution["flows"].items():
            for receiver, amount in shares.items():
                distributed[provider] += amount
                received[receiver] += amount
        for provider, shares in solution["flows_variable"].items():
            for receiver, amount in shares.items():
                distributed_variable[provider] += amount
                received_variable[receiver] += amount
        currency = self.company_id.currency_id
        vals = []
        for center in solution["centers"]:
            ini, rec, dist = solution["initial"].get(center.id, 0.0), received.get(center.id, 0.0), distributed.get(center.id, 0.0)
            vals.append(
                {
                    "run_id": self.id,
                    "center_id": center.id,
                    "center_type": center.cmc_center_type,
                    "cost_initial": ini,
                    "cost_initial_variable": solution["initial_variable"].get(center.id, 0.0),
                    "cost_received": rec,
                    "cost_received_variable": received_variable.get(center.id, 0.0),
                    "cost_distributed": dist,
                    "cost_residual": currency.round(ini + rec - dist),
                    "cost_residual_variable": currency.round(
                        solution["initial_variable"].get(center.id, 0.0) + received_variable.get(center.id, 0.0) - distributed_variable.get(center.id, 0.0)
                    ),
                }
            )
        self.env["cmc.closing.line"].create(vals)
        # why sudo: the quotas are engine rows (the context carries the run sentinel), users read them only
        quotas = self.env["cmc.closing.quota"].sudo().create(solution["localized"] + self._cmc_closing_quotas(solution))
        self.write({
            "fv_split_computed": True, "warning_text": "\n".join(solution["warnings"]) or False,
            "applied_order": " > ".join(self._cmc_label(center) for center in solution["order"] if distributed.get(center.id)) or False,
        })
        self._cmc_add_assumptions(solution["warnings"])
        self._build_cost_analysis(solution, received, received_variable, quotas.filtered("product_id"))
        self._cmc_publish_plan_rates(solution, distributed)

    def _cmc_closing_quotas(self, solution):
        """The provider -> receiver charges, in the order the centers were closed, each with its base."""
        vals = []
        for center in solution["order"]:
            base = solution["bases"].get(center.id)
            charged = center.id in solution["charges"]
            shares, variable = solution["flows"].get(center.id, {}), solution["flows_variable"].get(center.id, {})
            if not base or not any(shares.values()):
                continue
            total = sum(base["values"].get(key, 0.0) for key in shares)
            rule = base["rule"]
            for key, amount in shares.items():
                product = key[1] if isinstance(key, tuple) else False
                vals.append({
                    "run_id": self.id, "kind": "closing", "closing_rule_id": rule.id, "rule_name": rule.name, "provider_id": center.id,
                    "receiver_id": False if product else key, "product_id": product, "driver_id": base["driver"].id,
                    "base_value": base["values"].get(key, 0.0), "base_total": total, "source_amount": sum(shares.values()), "is_set_price": charged,
                    "amount": amount, "amount_variable": variable.get(key, 0.0),
                    "criterion": rule.criterion or base["driver"].allocation_criterion, "rationale": rule.rationale or base["driver"].rationale,
                })
        return vals

    def _cmc_publish_plan_rates(self, solution, distributed):
        """FS-0203 AC-14: the closing of a plan version gives the predetermined rate of each closed center."""
        if not self.version_id:
            return
        rows = []
        for center in solution["to_close"]:
            base = solution["bases"].get(center.id)
            total = sum(base["values"].values()) if base else 0.0
            if not base or not base["driver"] or total <= 0 or not distributed.get(center.id):
                continue
            cost, variable = distributed[center.id], sum(solution["flows_variable"].get(center.id, {}).values())
            rows += [
                {"holder": center, "driver": base["driver"], "component": component, "date": month, "value": value / total}
                for month in month_range(self.date_from, self.date_to)
                for component, value in (("total", cost), ("variable", variable), ("fixed", cost - variable))
            ]
        # why sudo: rates of a run are engine rows (the context carries the run sentinel)
        self.env["cmc.rate"].sudo()._cmc_publish(self, rows)

    def _build_cost_analysis(self, solution, received, received_variable, product_quotas):
        """Materialize the cost-analysis matrix (center x element) before and after the closing, tying out to it."""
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
        type_by_id = {center.id: center.cmc_center_type for center in solution["centers"]}
        to_close = set(solution["to_close"].ids)
        cells = [(center, element, False, amount, variable) for (center, element), (amount, variable) in solution["cells"].items()]
        cells += [(q["receiver_id"], q["element_id"], q["localization_rule_id"], q["amount"], q["amount_variable"]) for q in solution["localized"]]
        vals = []
        for center, element, rule, amount, variable in cells:
            row = {"run_id": self.id, "center_id": center, "center_type": type_by_id.get(center), "element_id": element,
                   "localization_rule_id": rule, "amount": amount, "amount_variable": variable}
            vals.append({**row, "state": "pre"})
            # post: to-close centers are emptied; others keep their own cost
            if center not in to_close:
                vals.append({**row, "state": "post"})
        residual = {line.center_id.id: line.cost_residual for line in self.line_ids if line.center_id.id in to_close}
        for center in type_by_id:
            # what a closing leaves on a center to close (dual rate, price list) shows in its post column
            amount = residual.get(center, 0.0) if center in to_close else received.get(center, 0.0)
            if amount:
                vals.append(
                    {"run_id": self.id, "center_id": center, "center_type": type_by_id[center], "element_id": ribalt.id if ribalt else False,
                     "state": "post", "amount": amount, "amount_variable": 0.0 if center in to_close else received_variable.get(center, 0.0)}
                )
        # conservation guard: pre total must equal post total plus what went straight to the products
        currency = self.company_id.currency_id
        pre_tot = sum(v["amount"] for v in vals if v["state"] == "pre")
        post_tot = sum(v["amount"] for v in vals if v["state"] == "post") + sum(product_quotas.mapped("amount"))
        if currency.compare_amounts(pre_tot, post_tot) != 0:
            raise ValidationError(
                self.env._(
                    "Cost analysis matrix not conserved: pre %(pre)s vs post %(post)s.",
                    pre=pre_tot,
                    post=post_tot,
                )
            )
        self.env["cmc.cost.analysis.line"].create(vals)

    def _ordered_providers(self, to_close, weights, initial):
        """The order the centers are closed in. Step-down: by `step_order`; the other methods do not depend on it."""
        method, step_order = self._cmc_method()
        close_ids = set(to_close.ids)

        def serves_count(provider):
            return sum(1 for rid in weights.get(provider.id, {}) if rid in close_ids)

        def service_share(provider):
            return round(sum(w for rid, w in weights.get(provider.id, {}).items() if rid in close_ids and rid != provider.id), 10)

        if method == "step_down" and step_order == "manual":
            return self._manual_providers(to_close, initial)
        if method == "step_down" and step_order == "auto":
            return to_close.sorted(key=lambda c: (-serves_count(c), c.id))
        return to_close.sorted(key=lambda c: (-service_share(c), -initial.get(c.id, 0.0), c.code or "", c.id))

    def _manual_providers(self, to_close, initial):
        """The centers in the sequence of the run, else in the one of their rules; every to-close center with cost must be there."""
        listed = self.step_ids.sorted(lambda step: (step.sequence, step.id)).center_id
        if not listed:
            rules = self.env["cmc.closing.rule"]._cmc_valid_for(self)
            listed = rules.sorted(lambda rule: (rule.sequence, rule.id)).provider_id & to_close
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

    def _cmc_set_charges(self, to_close, bases, warnings):
        """{provider id: {receiver key: (charge, variable part)}} of the centers charged at a price set beforehand, not at
        their actual cost. Hook: none here."""
        return {}

    def _cmc_flows(self, order, amounts, weights, charges, variable=False):
        """{provider id: {receiver key: amount}} of one vector of costs, exact to the cent: what a center receives plus its
        own cost is what it gives. A center charged at a set price stays out of the method: it gives its price, and what the
        others give it adds to its actual cost, whose difference to the price stays there."""
        method = self._cmc_method()[0]
        flows = {provider: {key: pair[1 if variable else 0] for key, pair in shares.items()} for provider, shares in charges.items()}
        rest = order.filtered(lambda center: center.id not in charges)
        if charges:
            amounts = defaultdict(float, amounts)
            for shares in flows.values():
                for key, amount in shares.items():
                    amounts[key] += amount
            if method == "direct":
                # the direct method ignores every center to close, also the ones with a set price
                weights = {provider: {key: weight for key, weight in shares.items() if key not in charges} for provider, shares in weights.items()}
        solve = self._run_reciprocal if method == "reciprocal" else self._run_sequential
        return {**flows, **solve(rest, amounts, weights)}

    def _run_sequential(self, order, amounts, weights):
        """Direct and step-down share the same sweep; they differ only in which receivers are eligible at each step."""
        direct = self._cmc_method()[0] == "direct"
        close_ids = set(order.ids)
        current = {center.id: amounts.get(center.id, 0.0) for center in order}
        flows, closed = {}, set()
        for provider in order:
            amount = current[provider.id]
            blocked = close_ids if direct else closed | {provider.id}
            eligible = {key: weight for key, weight in weights.get(provider.id, {}).items() if key not in blocked}
            if amount and not eligible:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s cannot be closed: no allocation "
                        "base toward final centers.%(hint)s",
                        name=provider.display_name,
                        hint=self.env._(" (the direct method ignores services to other auxiliary centers)") if direct else "",
                    )
                )
            if eligible:
                flows[provider.id] = self._cmc_share(amount, _largest_first(eligible))
                for key, share in flows[provider.id].items():
                    if key in current:
                        current[key] += share
            closed.add(provider.id)
        return flows

    def _run_reciprocal(self, order, amounts, weights):
        """The simultaneous equations S = own cost + what the other centers give. The charges between the centers to close are
        rounded first; each center then gives exactly its own cost plus what it was given."""
        # only the centers a cost reaches enter the system
        reached, todo = set(), [center.id for center in order if amounts.get(center.id)]
        close_ids = set(order.ids)
        while todo:
            provider = todo.pop()
            if provider not in reached:
                reached.add(provider)
                todo += [key for key in weights.get(provider, {}) if key in close_ids]
        # steps from each center to a final receiver
        distance, frontier = {}, [p for p in reached if any(key not in close_ids for key in weights.get(p, {}))]
        step = 1
        while frontier:
            distance.update(dict.fromkeys(frontier, step))
            step += 1
            frontier = [p for p in reached if p not in distance and any(distance.get(key) for key in weights.get(p, {}))]
        trapped = order.filtered(lambda c: c.id in reached and c.id not in distance)
        if trapped:
            raise ValidationError(self.env._(
                "The centers %(centers)s only serve each other: no final center receives the cost. Add a final receiver.",
                centers=", ".join(self._cmc_label(center) for center in trapped),
            ))
        providers = [center.id for center in order if center.id in reached]
        index = {provider: i for i, provider in enumerate(providers)}
        matrix = [[1.0 if i == j else 0.0 for j in range(len(providers))] for i in range(len(providers))]
        for provider in providers:
            for key, weight in weights[provider].items():
                if key in index:
                    matrix[index[key]][index[provider]] -= weight
        try:
            solved = _solve_linear(matrix, [amounts.get(provider, 0.0) for provider in providers])
        except ValueError as exc:
            raise ValidationError(
                self.env._("The reciprocal services form an unsolvable system.")
            ) from exc
        currency = self.company_id.currency_id
        flows = {
            provider: {key: currency.round(weight * solved[index[provider]]) for key, weight in weights[provider].items() if key in index}
            for provider in providers
        }
        # far centers first: a cent one of them moves lands on a center still to be squared
        for provider in sorted(providers, key=lambda p: (-distance[p], index[p])):
            given = amounts.get(provider, 0.0) + sum(shares.get(provider, 0.0) for shares in flows.values())
            left = currency.round(given - sum(flows[provider].values()))
            finals = {key: weight for key, weight in weights[provider].items() if key not in index}
            if finals:
                ideal = {key: weight * solved[index[provider]] for key, weight in _largest_first(finals).items()}
                flows[provider].update(self._conserve(left, ideal))
            elif left:
                nearest = max((key for key in flows[provider] if distance[key] == distance[provider] - 1), key=lambda key: weights[provider][key])
                flows[provider][nearest] = currency.round(flows[provider][nearest] + left)
        # the receivers in the order of the base
        return {provider: {key: flows[provider][key] for key in weights[provider]} for provider in providers}

    # ---- lifecycle and actions -------------------------------------------

    def action_cmc_confirm(self):
        for run in self:
            for line in run.line_ids.filtered(lambda line: line.center_type in ("auxiliary", "intermediate") and line.cost_residual):
                if not run._cmc_residual_allowed(line):
                    raise UserError(self.env._(
                        "The auxiliary center %(center)s still holds %(amount)s not closed: add a closing base.",
                        center=self._cmc_label(line.center_id), amount=self._cmc_money(line.cost_residual),
                    ))
        return super().action_cmc_confirm()

    def _cmc_residual_allowed(self, line):
        """Hook: a way of charging may leave a variance on the center that provides the service."""
        return False

    def _cmc_snapshot_inputs(self):
        """The costs on the centers and, when a rule localizes them, the ones on no center (their center is empty)."""
        self.ensure_one()
        rows = [
            {"center_id": center, "element_id": element, "amount": amount}
            for (center, element), (amount, _variable) in self._cmc_own_cells(self._centers()).items()
        ]
        if self.quota_ids.filtered(lambda quota: quota.kind == "localization"):
            rows += [{"center_id": False, "element_id": element, "amount": amount} for element, (amount, _v, _c) in self._cmc_unassigned_cells().items()]
        return rows

    def action_open_unassigned(self):
        """The queue of the costs without center in the period of the run."""
        self.ensure_one()
        Line = self.env["account.analytic.line"]
        return Line._cmc_open_lines_action(self.env._("Costs without center"), Line._cmc_unassigned_domain() & self._cmc_line_domain())

    def action_open_qac(self):
        self.ensure_one()
        return {**self.env["ir.actions.actions"]._for_xml_id("cmc_base.action_cmc_qac"), "context": {"cmc_run_id": self.id}}

    def action_compare_methods(self):
        self.ensure_one()
        wizard = self.env["cmc.closing.compare"].create({"run_id": self.id})
        wizard._cmc_fill()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Compare Closing Methods"), "res_model": wizard._name, "res_id": wizard.id,
            "view_mode": "form", "target": "new",
        }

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
    cost_residual_variable = fields.Monetary(help="Variable part of what stays on the center.")

    @api.depends("cost_received", "cost_received_variable")
    def _compute_cost_received_fixed(self):
        for line in self:
            line.cost_received_fixed = line.cost_received - line.cost_received_variable


class CmcClosingQuota(models.Model):
    _name = "cmc.closing.quota"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Closing Charge"
    _order = "run_id, kind desc, id"
    _rec_name = "rule_name"

    run_id = fields.Many2one("cmc.closing.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    date_from = fields.Date(related="run_id.date_from", store=True)
    date_to = fields.Date(related="run_id.date_to", store=True)
    kind = fields.Selection([("localization", "Localization"), ("closing", "Closing")], required=True, index=True)
    localization_rule_id = fields.Many2one("cmc.localization.rule", index="btree_not_null", ondelete="restrict")
    closing_rule_id = fields.Many2one("cmc.closing.rule", index="btree_not_null", ondelete="restrict")
    rule_name = fields.Char(string="Rule")
    provider_id = fields.Many2one("account.analytic.account", string="Closed Center", index="btree_not_null", ondelete="restrict")
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", ondelete="restrict")
    receiver_id = fields.Many2one("account.analytic.account", string="Receiving Center", index="btree_not_null", ondelete="restrict")
    product_id = fields.Many2one("product.product", string="Receiving Product", index="btree_not_null", ondelete="restrict")
    driver_id = fields.Many2one("cmc.cost.driver", string="Base", ondelete="restrict")
    base_value = fields.Float(digits=(16, 4))
    base_total = fields.Float(digits=(16, 4), aggregator=None)
    share = fields.Float(string="Share %", compute="_compute_share", digits=(16, 4))
    coefficient = fields.Float(compute="_compute_share", digits=(16, 4), help="Cost to allocate / total of the base.")
    source_amount = fields.Monetary(string="Cost to Allocate", aggregator=None)
    amount = fields.Monetary()
    amount_variable = fields.Monetary()
    criterion = fields.Selection(
        selection=lambda self: self.env["cmc.cost.driver"]._fields["allocation_criterion"]._description_selection(self.env)
    )
    rationale = fields.Text()
    value_note = fields.Char(string="Source of the Value")
    is_set_price = fields.Boolean(string="Set Price", help="Charged at a price set beforehand (dual rate, reserved capacity, price list), not at the actual cost.")

    @api.depends("base_value", "base_total", "source_amount")
    def _compute_share(self):
        for quota in self:
            quota.share = quota.base_value / quota.base_total * 100 if quota.base_total else 0.0
            quota.coefficient = quota.source_amount / quota.base_total if quota.base_total else 0.0

    def _cmc_perimeter_center(self):
        return self.receiver_id

    def _cmc_perimeter_job(self):
        return False

    def action_open_origin(self):
        """The accounting lines behind a localized cost; the action runs as the user (no sudo)."""
        self.ensure_one()
        run, Line = self.run_id, self.env["account.analytic.line"]
        if self.kind == "closing":
            return run.cost_analysis_ids.filtered(lambda row: row.center_id == self.provider_id and row.state == "pre")._cmc_open_cells()
        if self.provider_id:
            col = self.provider_id.plan_id._column_name()
            domain = Domain(Line._cmc_cost_base_domain()) & Domain(col, "=", self.provider_id.id) & Line._cmc_first_center_domain(col)
        else:
            domain = Line._cmc_unassigned_domain()
        return Line._cmc_open_lines_action(
            "%s - %s" % (self.rule_name, self.element_id.display_name),
            domain & Domain("cmc_cost_element_id", "=", self.element_id.id) & run._cmc_line_domain(),
        )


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
