"""FS-0303: relevant range, declared assumptions, leverage table and graphs."""

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import formatLang


class CmcCvrAnalysis(models.Model):
    _inherit = "cmc.cvr.analysis"

    cost_function_id = fields.Many2one("cmc.cost.function", check_company=True, domain="[('state', '=', 'approved')]")
    range_min = fields.Float(string="Relevant Range Min", help="0 = no bound.")
    range_max = fields.Float(string="Relevant Range Max", help="0 = no bound.")
    extra_charges = fields.Monetary(string="Charges to Cover", help="Financial and non operating charges of the extended break-even.")
    assumption_note = fields.Text(string="Other Assumptions")
    declared_assumptions = fields.Json(compute="_compute_declared_assumptions")
    graph_json = fields.Json(compute="_compute_graph_json")

    @api.constrains("range_min", "range_max")
    def _check_cvr_range(self):
        if any(rec.range_max and rec.range_max < rec.range_min for rec in self):
            raise ValidationError(self.env._("The relevant range maximum cannot be below its minimum."))

    @api.constrains("cost_function_id")
    def _check_cost_function(self):
        if any(rec.cost_function_id and rec.cost_function_id.state != "approved" for rec in self):
            raise ValidationError(self.env._("Only an approved cost function can feed an analysis."))

    def _cmc_propose_range(self, vals):
        function = self.env["cmc.cost.function"].browse(vals["cost_function_id"])
        return {"range_min": function.range_min, "range_max": function.range_max, **vals}

    @api.onchange("cost_function_id")
    def _onchange_cost_function(self):
        if self.cost_function_id:
            self.range_min, self.range_max = self.cost_function_id.range_min, self.cost_function_id.range_max

    def _cmc_units(self, quantity):
        return formatLang(self.env, quantity, digits=0)

    def _cmc_out_of_range(self, quantity):
        return bool((self.range_min and quantity < self.range_min) or (self.range_max and quantity > self.range_max))

    def _cmc_range_texts(self):
        """Warnings of the break-even and of the planned volume against the range of the analysis."""
        texts = []
        low, high = self._cmc_units(self.range_min), self._cmc_units(self.range_max)
        if self.has_breakeven and self.bep_qty and self._cmc_out_of_range(self.bep_qty):
            texts.append(self.env._(
                "The break-even point (%(qty)s units) is outside the relevant range (%(low)s–%(high)s): the result is not reliable",
                qty=self._cmc_units(self.bep_qty), low=low, high=high))
        if self.volume and self._cmc_out_of_range(self.volume):
            texts.append(self.env._(
                "The planned volume (%(qty)s units) is outside the relevant range (%(low)s–%(high)s): the result is not reliable",
                qty=self._cmc_units(self.volume), low=low, high=high))
        return texts

    @api.depends("range_min", "range_max", "assumption_note", "is_multiproduct", "mix_basis", "line_ids.mix_pct", "line_ids.qty")
    def _compute_declared_assumptions(self):
        _ = self.env._
        for rec in self:
            if rec.range_min or rec.range_max:
                linearity = _(
                    "Revenues and costs are linear within the relevant range (%(low)s–%(high)s units).",
                    low=rec._cmc_units(rec.range_min), high=rec._cmc_units(rec.range_max))
            else:
                linearity = _("Revenues and costs are linear within the relevant range (not stated).")
            texts = [
                ("short_run", _("Short run: the fixed costs stay constant, the price and the unit variable cost do not change.")),
                ("linearity", linearity),
                ("production_equals_sales", _("Production equals sales: the inventories do not change.")),
                ("single_driver", _("The volume is the only driver; fixed and variable costs are split as the cost natures are classified.")),
                ("operating_break_even", _("Operating break-even: it does not cover financial charges and taxes unless they are entered.")),
            ]
            if rec.is_multiproduct:
                declared = any(rec.line_ids.mapped("mix_pct"))
                basis = rec.mix_basis if declared else "quantity"
                total = sum(rec.line_ids.mapped("qty"))
                shares = [line.mix_pct if declared else (line.qty / total * 100 if total else 0.0) for line in rec.line_ids]
                label = _("by revenue") if basis == "revenue" else _("by quantity") if basis else _("by a basis not stated")
                texts.append(("constant_mix", _(
                    "The sales mix stays constant %(basis)s (%(shares)s), with constant unit margins.",
                    basis=label, shares="/".join("%g" % round(share, 2) for share in shares))))
            if rec.assumption_note:
                texts.append(("user", rec.assumption_note))
            rec.declared_assumptions = [{"key": key, "text": text} for key, text in texts]

    def leverage_table(self, volumes=None):
        """One row per volume, from the fields of the analysis only."""
        self.ensure_one()
        self.check_access("read")
        if volumes is None:
            volumes = sorted({value for value in (self.volume, self.bep_qty, self.range_min, self.range_max) if value})
        price, variable, fixed = self.price_unit, self.variable_unit, self.fixed_cost
        currency = self.company_id.currency_id
        rows = []
        for volume in volumes:
            figures = self._cvp_figures(price, variable, fixed, 0.0, volume, [], currency.rounding)
            status = figures["leverage_status"]
            rows.append({
                "volume": volume, "revenue": currency.round(price * volume), "contribution": currency.round((price - variable) * volume),
                "result": currency.round((price - variable) * volume - fixed),
                "leverage": None if status == "undefined" else figures["operating_leverage"], "status": status, "mos_pct": figures["mos_ratio"],
            })
        return rows

    @api.depends(
        "price_unit", "variable_unit", "fixed_cost", "volume", "range_min", "range_max", "is_multiproduct", "has_breakeven",
        "mix_basis", "planned_revenue", "line_ids.qty", "line_ids.price_unit", "line_ids.variable_unit", "line_ids.mix_pct",
        "line_ids.product_id",
    )
    def _compute_graph_json(self):
        for rec in self:
            rec.graph_json = rec._cmc_mix_graph() if rec.is_multiproduct else rec._cmc_profit_graph()

    def _cmc_profit_graph(self):
        price, variable, fixed = self.price_unit, self.variable_unit, self.fixed_cost
        breakeven = fixed / (price - variable) if self.has_breakeven else None
        end = max(self.range_max, self.volume, self.range_min, (breakeven or 0.0) * 1.5) or 1.0
        volumes = sorted({value for value in (0.0, breakeven, self.volume, self.range_min, self.range_max, end) if value is not None})
        series = {"result": [], "revenue": [], "total_cost": []}
        for volume in volumes:
            revenue, cost = price * volume, fixed + variable * volume
            for name, value in (("revenue", revenue), ("total_cost", cost), ("result", revenue - cost)):
                series[name].append({"volume": volume, "value": value})
        return {
            **series, "volume": self.volume,
            "break_even": None if breakeven is None else {"volume": breakeven, "revenue": self.bep_revenue},
            "range": {"min": self.range_min, "max": self.range_max} if self.range_min or self.range_max else None,
        }

    def _cmc_mix_graph(self):
        """Profit-volume of the mix: cumulated by descending P/V, from the fixed costs."""
        mix = self._cmc_mix()
        if not mix:
            return {"points": []}
        revenue, result = 0.0, -self.fixed_cost
        points = [{"label": self.env._("Fixed costs"), "revenue": revenue, "result": result}]
        for line in self.line_ids.sorted("pv_ratio", reverse=True):
            quantity = mix["shares"][line] * mix["volume"]
            revenue += quantity * line.price_unit
            result += quantity * (line.price_unit - line.variable_unit)
            points.append({"label": line.product_id.display_name or "", "revenue": revenue, "result": result})
        return {"points": points}
