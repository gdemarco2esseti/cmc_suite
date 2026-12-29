"""FS-0306 - product mix under constraints: several resources, revenue cap, minimum demands, whole quantities."""

from fractions import Fraction
from math import ceil, floor

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from . import cmc_mix_solver as solver

MIX_OUTPUTS = ("mix_pct_mc", "mix_pct_gain", "mix_single_mc", "mix_single_gain", "mix_note")


def _exact(value):
    return Fraction(str(value))


def _text(value):
    return ("%.2f" % value).rstrip("0").rstrip(".")


class CmcDecision(models.Model):
    _inherit = "cmc.decision"
    _cmc_output_fields = MIX_OUTPUTS

    mix_resource_ids = fields.One2many("cmc.decision.mix.resource", "decision_id", string="Resources")
    mix_consumption_ids = fields.One2many("cmc.decision.mix.consumption", "decision_id", string="Consumptions")
    mix_resource_result_ids = fields.One2many("cmc.decision.mix.resource.result", "decision_id", string="Resource Results", copy=False)
    revenue_cap = fields.Monetary(help="Ceiling on the revenue of the mix; 0 = none.")
    integer_quantities = fields.Boolean(string="Whole Quantities")
    mix_pct_mc = fields.Monetary(string="Contribution Ranking by Margin %", readonly=True, copy=False)
    mix_pct_gain = fields.Monetary(string="Gain over Margin % Ranking", readonly=True, copy=False)
    mix_single_mc = fields.Monetary(string="Contribution Ranking on One Constraint", readonly=True, copy=False)
    mix_single_gain = fields.Monetary(string="Gain over One-Constraint Ranking", readonly=True, copy=False)
    mix_note = fields.Text(readonly=True, copy=False)

    def _cmc_mix_constraints(self, lines):
        """[{"kind", "resource", "name", "capacity", "coefs"}] with `coefs` in the order of `lines`."""
        rows = []
        cells = {(cell.resource_id.id, cell.mix_line_id.id): cell.quantity for cell in self.mix_consumption_ids}
        for resource in self.mix_resource_ids.sorted("id"):
            missing = next((line for line in lines if (resource.id, line.id) not in cells), None)
            if missing:
                raise UserError(self.env._(
                    "Missing consumption of %(resource)s for product %(product)s.", resource=resource.name, product=missing.name,
                ))
            rows.append({
                "kind": "resource", "resource": resource.id, "name": resource.name, "capacity": _exact(resource.capacity),
                "coefs": [_exact(cells[resource.id, line.id]) for line in lines],
            })
        if not self.mix_resource_ids and self.resource_available > 0:
            rows.append({
                "kind": "resource", "resource": False, "name": self.env._("the scarce resource"),
                "capacity": _exact(self.resource_available), "coefs": [_exact(line.resource_per_unit) for line in lines],
            })
        if self.revenue_cap > 0:
            rows.append({
                "kind": "revenue", "resource": False, "name": self.env._("revenue"), "capacity": _exact(self.revenue_cap),
                "coefs": [_exact(line.price_unit) for line in lines],
            })
        return rows

    def _cmc_fill_consumptions(self):
        """With one resource, the figure typed on the line of the product is its consumption: nobody types it twice.

        Only a figure somebody typed: the default 1 of a product added after the resource, whose column is hidden, is asked.
        The figure moves to the consumption, so that it is never read again for another resource.
        """
        if len(self.mix_resource_ids) != 1:
            return
        default = self.env["cmc.decision.mix.line"].default_get(["resource_per_unit"])["resource_per_unit"]
        typed = (self.mix_line_ids - self.mix_consumption_ids.mix_line_id).filtered(lambda line: line.resource_per_unit != default)
        # why engine: rows the calculation adds from an input of the same decision
        self.env["cmc.decision.mix.consumption"].with_context(cmc_run_state=CMC_RUN_STATE).create([
            {"decision_id": self.id, "mix_line_id": line.id, "resource_id": self.mix_resource_ids.id, "quantity": line.resource_per_unit}
            for line in typed
        ])
        typed.with_context(cmc_run_state=CMC_RUN_STATE).resource_per_unit = default

    def _cmc_mix_bounds(self, lines):
        lower = [_exact(line.min_demand) for line in lines]
        upper = [None if line.no_max_demand else _exact(line.max_demand) for line in lines]
        if self.integer_quantities:
            lower = [Fraction(ceil(q)) for q in lower]
            upper = [None if q is None else Fraction(floor(q)) for q in upper]
        short = next((line for line, low, high in zip(lines, lower, upper, strict=True) if high is not None and low > high), None)
        if short:
            raise UserError(self.env._("No whole quantity of %s lies between its minimum and maximum demand: no feasible mix.", short.name))
        return lower, upper

    def _cmc_compute_mix(self):
        by_throughput = self.mix_ranking == "throughput"
        self._cmc_fill_consumptions()
        # a service may have no variable cost: said, not refused
        free = self.mix_line_ids.filtered(lambda line: line.price_unit and not (line.material_unit if by_throughput else line.variable_unit))
        self.unit_cost_warning = self.env._(
            "No variable cost on %s: the whole price counts as margin.", ", ".join(free.mapped("name"))) if free else False
        lines = list(self.mix_line_ids.sorted(lambda ln: (ln.sequence, ln.id)))
        rows = self._cmc_mix_constraints(lines)
        margin = [_exact(line.price_unit) - _exact(line.variable_unit) for line in lines]
        throughput = [_exact(line.price_unit) - _exact(line.material_unit) for line in lines]
        values = throughput if by_throughput else margin
        unlimited = any(value > 0 and line.no_max_demand for line, value in zip(lines, values, strict=True))
        if not self.mix_resource_ids and self.resource_available <= 0 and not self.revenue_cap and unlimited:
            raise UserError(self.env._("Enter the available quantity of the scarce resource."))

        # one constraint (or none) has a ranking ratio; with several the lines keep their order
        def ratio(index):
            if not rows:
                return values[index]
            coef = rows[0]["coefs"][index]
            return values[index] / coef if len(rows) == 1 and coef else Fraction(0)

        def key(index):
            free = len(rows) == 1 and not rows[0]["coefs"][index] and values[index] > 0
            return (not free, -ratio(index))

        order = sorted(range(len(lines)), key=key)
        ranking = [ratio(i) for i in order]
        lines = [lines[i] for i in order]
        margin, throughput, values = ([column[i] for i in order] for column in (margin, throughput, values))
        for row in rows:
            row["coefs"] = [row["coefs"][i] for i in order]
        matrix = [(row["coefs"], row["capacity"]) for row in rows]
        lower, upper = self._cmc_mix_bounds(lines)
        for row in rows:
            required = sum(a * q for a, q in zip(row["coefs"], lower, strict=True))
            if required > row["capacity"]:
                raise UserError(self.env._(
                    "The minimum demands require %(required)s of %(resource)s against %(capacity)s available: no feasible mix.",
                    required=_text(required), resource=row["name"], capacity=_text(row["capacity"]),
                ))
        notes = [
            self.env._("Product %s has a negative contribution margin: made for the minimum demand only.", line.name)
            for line, mc in zip(lines, margin, strict=True) if mc < 0
        ]
        try:
            quantities, duals = solver.solve(values, matrix, lower, upper)
            if self.integer_quantities:
                limit = solver.node_limit(len(lines), len(rows))
                quantities, gap = solver.solve_integer(values, matrix, lower, upper, limit)
                if gap:
                    notes.append(self.env._(
                        "The search for whole quantities stopped at its limit of %(nodes)s steps: this is the best mix found, "
                        "not proven optimal; at most %(gap)s of contribution can be missing.", nodes=limit, gap=_text(gap),
                    ))
        except solver.Unbounded as error:
            raise UserError(self.env._(
                "Product %s has no maximum demand and uses nothing that is limited: the contribution is unlimited.",
                lines[error.index].name,
            )) from error

        def total(quantities):
            return sum(q * mc for q, mc in zip(quantities, margin, strict=True))

        def ranked(keys):
            sequence = sorted(range(len(lines)), key=lambda i: (-keys[i], lines[i].sequence, lines[i].id))
            return total(solver.fill(lower, sequence, values, matrix, upper, self.integer_quantities))

        by_margin_ratio = ranked([mc / _exact(line.price_unit) if line.price_unit else 0 for line, mc in zip(lines, margin, strict=True)])
        single = [
            ranked([value / coef if coef else float("inf") for value, coef in zip(values, row["coefs"], strict=True)]) for row in rows
        ]
        best_single = max(single, default=total(quantities))
        if len(rows) > 1:
            notes.insert(0, self.env._("With several constraints a ranking on one ratio does not guarantee the optimum."))
        resources = [row for row in rows if row["kind"] == "resource"]
        only = resources[0]["coefs"] if len(resources) == 1 else [Fraction(0)] * len(lines)
        vals_list = [{
            "decision_id": self.id, "mix_line_id": line.id, "rank": rank, "mc_unit": float(mc), "ranking_value": float(value),
            "mc_per_resource": float(mc / coef) if coef else 0.0, "throughput_per_resource": float(flow / coef) if coef else 0.0,
            "planned_qty": float(q), "resource_used": float(q * coef), "contribution": float(q * mc), "throughput": float(q * flow),
        } for rank, (line, mc, flow, value, coef, q) in enumerate(
            zip(lines, margin, throughput, ranking, only, quantities, strict=True), start=1,
        )]
        resource_vals = []
        for row, dual in zip(rows, duals, strict=True):
            used = sum(a * q for a, q in zip(row["coefs"], quantities, strict=True))
            resource_vals.append({
                "decision_id": self.id, "kind": row["kind"], "resource_id": row["resource"], "capacity": float(row["capacity"]),
                "used_qty": float(used), "saturation": float(used / row["capacity"] * 100) if row["capacity"] else 0.0,
                "shadow_price": float(dual),
            })
        # why sudo: users read the results, the engine writes them
        self.env["cmc.decision.mix.result"].sudo().create(vals_list)
        self.env["cmc.decision.mix.resource.result"].sudo().create(resource_vals)
        total_mc = float(total(quantities))
        self.write({
            "mix_total_mc": total_mc, "mix_total_throughput": sum(vals["throughput"] for vals in vals_list),
            "mix_result": total_mc - self.fixed_cost, "resource_used": sum(vals["resource_used"] for vals in vals_list),
            "mix_pct_mc": float(by_margin_ratio), "mix_pct_gain": total_mc - float(by_margin_ratio),
            "mix_single_mc": float(best_single), "mix_single_gain": total_mc - float(best_single),
            "mix_note": "\n".join(notes) or False,
        })


class CmcDecisionMixLine(models.Model):
    _inherit = "cmc.decision.mix.line"

    min_demand = fields.Float(string="Minimum Demand", digits="Product Unit")
    no_max_demand = fields.Boolean(string="No Limit", help="No maximum demand.")

    @api.onchange("max_demand")
    def _onchange_max_demand(self):
        if self.max_demand:
            self.no_max_demand = False

    @api.constrains("min_demand", "max_demand", "no_max_demand")
    def _check_demand(self):
        for line in self:
            if line.min_demand < 0 or (not line.no_max_demand and line.min_demand > line.max_demand):
                raise ValidationError(self.env._("The minimum demand of %s must lie between 0 and the maximum demand.", line.name))


class CmcDecisionMixResult(models.Model):
    _inherit = "cmc.decision.mix.result"

    ranking_value = fields.Float(digits=(16, 4))


class CmcDecisionMixResource(models.Model):
    _name = "cmc.decision.mix.resource"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision mix resource"
    _order = "id"
    _check_company_auto = True

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    name = fields.Char(required=True)
    capacity_analysis_id = fields.Many2one("cmc.capacity.analysis", check_company=True)
    # why no dependency on the analysis figure: a later change of the analysis must not rewrite a decision
    capacity = fields.Float(compute="_compute_capacity", store=True, readonly=False, precompute=True, digits="Product Unit")
    capacity_practical = fields.Float(compute="_compute_capacity_practical", store=True, precompute=True, digits="Product Unit")
    capacity_reason = fields.Char(string="Reason of the Capacity Change")

    @api.depends("capacity_analysis_id")
    def _compute_capacity(self):
        for row in self:
            row.capacity = row.capacity_analysis_id.capacity_practical if row.capacity_analysis_id else row.capacity

    @api.depends("capacity_analysis_id")
    def _compute_capacity_practical(self):
        for row in self:
            row.capacity_practical = row.capacity_analysis_id.capacity_practical

    def _cmc_changed(self):
        return self.filtered(
            lambda row: row.capacity_analysis_id and float_compare(row.capacity, row.capacity_practical, precision_digits=6)
        )

    @api.constrains("capacity", "capacity_reason", "capacity_analysis_id")
    def _check_capacity_reason(self):
        if any(not (row.capacity_reason or "").strip() for row in self._cmc_changed()):
            raise ValidationError(self.env._("Enter the reason for the capacity change."))

    def _cmc_refuse_practical(self, vals_list):
        if not self._cmc_engine() and any("capacity_practical" in vals for vals in vals_list):
            raise UserError(self.env._("The practical capacity is the original value: change the capacity instead."))

    def _cmc_log_change(self):
        for row in self._cmc_changed():
            row.decision_id.message_post(body=self.env._(
                "%(resource)s: capacity %(original)s changed to %(new)s. Reason: %(reason)s",
                resource=row.name, original=_text(row.capacity_practical), new=_text(row.capacity), reason=row.capacity_reason,
            ), subtype_xmlid="mail.mt_note")

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_refuse_practical(vals_list)
        rows = super().create(vals_list)
        rows._cmc_log_change()
        return rows

    def write(self, vals):
        self._cmc_refuse_practical([vals])
        res = super().write(vals)
        if "capacity" in vals:
            self._cmc_log_change()
        return res


class CmcDecisionMixConsumption(models.Model):
    _name = "cmc.decision.mix.consumption"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision mix consumption (resource units per unit of product)"
    _order = "mix_line_id, resource_id"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    mix_line_id = fields.Many2one("cmc.decision.mix.line", string="Product", required=True, ondelete="cascade", index=True)
    resource_id = fields.Many2one("cmc.decision.mix.resource", required=True, ondelete="cascade", index=True)
    quantity = fields.Float(digits="Product Unit")

    _pair_uniq = models.UniqueIndex("(mix_line_id, resource_id)", "One consumption per product and resource.")
    _quantity_positive = models.Constraint("CHECK(quantity >= 0)", "A consumption cannot be negative.")

    @api.constrains("decision_id", "mix_line_id", "resource_id")
    def _check_decision(self):
        if any(row.mix_line_id.decision_id != row.decision_id or row.resource_id.decision_id != row.decision_id for row in self):
            raise ValidationError(self.env._("Product and resource of a consumption belong to the same decision."))


class CmcDecisionMixResourceResult(models.Model):
    _name = "cmc.decision.mix.resource.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Decision mix result per constraint"
    _order = "decision_id, id"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    kind = fields.Selection([("resource", "Resource"), ("revenue", "Revenue Cap")], required=True)
    resource_id = fields.Many2one("cmc.decision.mix.resource", ondelete="cascade")
    capacity = fields.Float(digits="Product Unit")
    used_qty = fields.Float(string="Used", digits="Product Unit")
    saturation = fields.Float(string="Saturation %", digits=(16, 2))
    shadow_price = fields.Float(string="Value of One More Unit", digits=(16, 4))
