"""FS-0304: what-if scenarios, sensitivity, goal seek and the steps of the fixed costs."""

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import formatLang

from .cmc_cvr import _DERIVING, LEVERS, whole_units

# lever of the what-if -> field of the analysis; the order breaks the ties of the tornado
LEVER_FIELDS = {"price": "price_unit", "volume": "volume", "variable_unit": "variable_unit", "fixed_cost": "fixed_cost"}
MODES = [("percent", "Change %"), ("amount", "Change"), ("value", "New value")]
RESULTS = (
    "price_unit", "variable_unit", "fixed_cost", "volume", "operating_result", "bep_qty", "has_breakeven", "mos_ratio",
    "operating_leverage", "leverage_status", "delta_result", "delta_pct", "out_of_range", "step_applied", "warning",
)
LEVER_INPUTS = {"%s_%s" % (lever, part) for lever in LEVER_FIELDS for part in ("mode", "input")}


class CmcCvrAnalysis(models.Model):
    _inherit = "cmc.cvr.analysis"

    step_ids = fields.One2many("cmc.cvr.step", "analysis_id", string="Steps of the Fixed Costs", copy=True)
    scenario_ids = fields.One2many("cmc.cvr.scenario", "analysis_id", string="Scenarios")

    def _cmc_steps(self):
        """[[from, to (0 = no end), fixed cost]]: the steps typed here, else the ones of the step cost function."""
        if self.step_ids:
            return sorted([step.qty_from, step.qty_to, step.fixed_cost] for step in self.step_ids)
        # why sudo: the steps of the function of an analysis the user already reads (a Responsible has no right on the functions)
        function = self.cost_function_id.sudo()
        if function.behavior != "step":
            return []
        return sorted([step.qty_from, step.qty_to, step.amount] for step in function.step_ids)

    def _cmc_step(self, volume, steps):
        """(fixed cost added, out of range, fixed cost of the covering step or None) at `volume`."""
        if not self._cmc_out_of_range(volume):
            return 0.0, False, None

        def covering(quantity):
            return next((fixed for low, high, fixed in steps if low <= quantity and (not high or quantity < high)), None)

        step = covering(volume)
        if step is None:
            return 0.0, True, None
        planned = covering(self.volume)
        return step - (self.fixed_cost if planned is None else planned), True, step

    def _cmc_changed(self, changes):
        values = {lever: self[fname] for lever, fname in LEVER_FIELDS.items()}
        for lever, (mode, figure) in (changes or {}).items():
            if lever not in values or mode not in dict(MODES):
                raise UserError(self.env._("Unknown lever or kind of change: %s", "%s / %s" % (lever, mode)))
            values[lever] = figure if mode == "value" else values[lever] + figure if mode == "amount" else values[lever] * (1 + figure / 100)
        return values

    def _cmc_simulate(self, changes=None, steps=None):
        values = self._cmc_changed(changes)
        price, variable, volume = values["price"], values["variable_unit"], values["volume"]
        applied, out, step = self._cmc_step(volume, self._cmc_steps() if steps is None else steps)
        fixed = values["fixed_cost"] + applied
        currency = self.currency_id
        figures = self._cvp_figures(price, variable, fixed, 0.0, volume, [], currency.rounding)
        result = currency.round((price - variable) * volume - fixed)
        delta = result - self.operating_result
        warning = False
        if out:
            texts = {"volume": self._cmc_units(volume), "low": self._cmc_units(self.range_min), "high": self._cmc_units(self.range_max)}
            warning = self.env._(
                "Volume %(volume)s outside the relevant range (%(low)s–%(high)s): step of the fixed costs to %(fixed)s applied",
                fixed=formatLang(self.env, step, digits=0), **texts,
            ) if step is not None else self.env._(
                "Volume %(volume)s outside the relevant range (%(low)s–%(high)s): no step declared: the result is not reliable", **texts)
        return {
            "price_unit": price, "variable_unit": variable, "fixed_cost": fixed, "volume": volume, "operating_result": result,
            "bep_qty": figures["bep_qty"], "has_breakeven": figures["has_breakeven"], "mos_ratio": figures["mos_ratio"],
            "operating_leverage": figures["operating_leverage"], "leverage_status": figures["leverage_status"],
            "delta_result": delta, "delta_pct": delta / abs(self.operating_result) * 100 if not currency.is_zero(self.operating_result) else 0.0,
            "out_of_range": out, "step_applied": applied, "warning": warning,
        }

    def simulate_scenario(self, changes):
        """Figures of `changes` = {lever: (mode, input)}; nothing is saved."""
        self.ensure_one()
        self.check_access("read")
        return self._cmc_simulate(changes)

    def _cmc_solve(self, lever, target, values, steps):
        """Value of `lever` giving `target`, the other `values` unchanged; None when there is none."""
        price, variable, volume, fixed = values["price"], values["variable_unit"], values["volume"], values["fixed_cost"]
        margin = price - variable
        if lever == "volume":
            if margin <= 0:
                return None
            planned = self._cmc_step(self.volume, steps)[0]
            # every amount a step can add, and none: a solution is a volume that really gets the amount it was solved with
            added = {0.0, planned} | {self._cmc_step(low or high / 2, steps)[0] for low, high, _fixed in steps}
            added |= {self._cmc_step(high * 2, steps)[0] for _low, high, _fixed in steps if high}
            found = []
            for amount in added:
                quantity = round((target + fixed + amount) / margin, 6)
                if quantity >= 0 and abs(self._cmc_step(quantity, steps)[0] - amount) < 0.005:
                    found.append(quantity)
            return min(found, default=None)
        applied = self._cmc_step(volume, steps)[0]
        if lever == "fixed_cost":
            value = margin * volume - applied - target
        elif not volume:
            return None
        else:
            unit = (target + fixed + applied) / volume
            value = variable + unit if lever == "price" else price - unit
        return value if value >= 0 else None

    def goal_seek(self, lever, target, changes=None):
        self.ensure_one()
        self.check_access("read")
        if lever not in LEVER_FIELDS:
            raise UserError(self.env._("Unknown lever or kind of change: %s", lever))
        steps = self._cmc_steps()
        value = self._cmc_solve(lever, target, self._cmc_changed(changes), steps)
        if value is None:
            raise UserError(self.env._("No value of the lever reaches the requested result"))
        base = self[LEVER_FIELDS[lever]]
        solved = self._cmc_simulate({**(changes or {}), lever: ("value", value)}, steps)
        return {
            "lever": lever, "value": value, "units": whole_units(value) if lever == "volume" else None,
            "change_pct": (value / base - 1) * 100 if base else None, "warning": solved["warning"],
        }

    def sensitivity_analysis(self, pct=None):
        self.ensure_one()
        self.check_access("read")
        pct = self.sens_pct if pct is None else pct
        steps = self._cmc_steps()
        labels = dict(self._fields["iso_lever"]._description_selection(self.env))
        values = self._cmc_changed({})
        base = self._cmc_simulate(steps=steps)["operating_result"]
        zero = self.currency_id.is_zero(base)
        # what the lever moves: its own amount, over the result
        moved = {
            "price": values["price"] * values["volume"], "volume": (values["price"] - values["variable_unit"]) * values["volume"],
            "variable_unit": values["variable_unit"] * values["volume"], "fixed_cost": values["fixed_cost"],
        }
        rows = []
        for lever in LEVER_FIELDS:
            up, down = (self._cmc_simulate({lever: ("percent", sign * pct)}, steps)["operating_result"] for sign in (1, -1))
            value = self._cmc_solve(lever, 0.0, values, steps)
            rows.append({
                "lever": lever, "label": labels[lever], "result_up": up, "result_down": down,
                "delta_up_pct": None if zero else (up - base) / abs(base) * 100,
                "delta_down_pct": None if zero else (down - base) / abs(base) * 100,
                "elasticity": None if zero else abs(moved[lever] / base),
                "break_value": value,
                "break_pct": (value / values[lever] - 1) * 100 if value is not None and values[lever] else None,
            })
        rows.sort(key=lambda row: -round(abs(row["result_up"] - row["result_down"]), 2))
        return {
            "pct": pct, "base_result": base, "rows": rows,
            "message": self.env._("Base result is zero: elasticity not defined") if zero else False,
        }

    def scenario_comparison(self):
        self.ensure_one()
        self.check_access("read")
        scenarios = self.scenario_ids.sorted("id")
        columns = [("base", self.env._("Base"), self)] + [("scenario-%s" % rec.id, rec.name, rec) for rec in scenarios]
        absent = {"bep_qty": lambda rec: not rec["has_breakeven"], "mos_ratio": lambda rec: not rec["has_breakeven"],
                  "operating_leverage": lambda rec: rec["leverage_status"] == "undefined"}
        # a row typed and not saved yet has its levers only: the client does not send the figures back
        columns = [
            (key, label, self._cmc_simulate(record._cmc_changes()) if key != "base" and not record.id and (
                not record._origin or record._cmc_changes() != record._origin._cmc_changes()) and record._cmc_changes() else record)
            for key, label, record in columns
        ]
        _ = self.env._
        labels = {
            "price_unit": _("Unit price"), "variable_unit": _("Unit variable cost"), "fixed_cost": _("Fixed cost"), "volume": _("Volume"),
            "operating_result": _("Operating result"), "bep_qty": _("Break-even quantity"), "mos_ratio": _("Margin of safety %"),
            "operating_leverage": _("Operating leverage"),
        }
        return {
            "columns": [{"key": key, "label": label} for key, label, _record in columns],
            "rows": [{
                "key": name, "label": label,
                "values": {key: None if name in absent and absent[name](record) else record[name] for key, _label, record in columns},
            } for name, label in labels.items()],
        }

    def action_recompute_scenarios(self):
        self.check_access("write")
        self.scenario_ids.action_compute()
        return True

    def _cmc_base(self):
        """What a scenario is computed on: a change of any of it makes its figures old."""
        return {
            **{fname: round(self[fname], 6) for fname in (*LEVER_FIELDS.values(), "range_min", "range_max")},
            "steps": self._cmc_steps(),
        }


class CmcCvrStep(models.Model):
    _name = "cmc.cvr.step"
    _description = "CVR Step of the Fixed Costs"
    _order = "analysis_id, qty_from"

    analysis_id = fields.Many2one("cmc.cvr.analysis", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="analysis_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="analysis_id.currency_id")
    qty_from = fields.Float(string="From Volume", digits="Product Unit", help="Included.")
    qty_to = fields.Float(string="To Volume", digits="Product Unit", help="Excluded; 0 = no end.")
    fixed_cost = fields.Monetary(required=True)

    _bounds_ordered = models.Constraint("CHECK(qty_to = 0 OR qty_to > qty_from)", "A step must end above its start.")


class CmcCvrScenario(models.Model):
    _name = "cmc.cvr.scenario"
    _description = "CVR What-if Scenario"
    _order = "analysis_id, id"

    name = fields.Char(required=True)
    analysis_id = fields.Many2one("cmc.cvr.analysis", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="analysis_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="analysis_id.currency_id")
    price_mode = fields.Selection(MODES, string="Price: kind of change")
    price_input = fields.Float(string="Price: change", digits=(16, 6))
    variable_unit_mode = fields.Selection(MODES, string="Variable cost: kind of change")
    variable_unit_input = fields.Float(string="Variable cost: change", digits=(16, 6))
    fixed_cost_mode = fields.Selection(MODES, string="Fixed cost: kind of change")
    fixed_cost_input = fields.Float(string="Fixed cost: change", digits=(16, 6))
    volume_mode = fields.Selection(MODES, string="Volume: kind of change")
    volume_input = fields.Float(string="Volume: change", digits=(16, 6))

    price_unit = fields.Float(string="Unit Price", digits=(16, 6), readonly=True)
    variable_unit = fields.Float(string="Unit Variable Cost", digits=(16, 6), readonly=True)
    fixed_cost = fields.Monetary(readonly=True)
    volume = fields.Float(digits="Product Unit", readonly=True)
    operating_result = fields.Monetary(readonly=True)
    bep_qty = fields.Float(string="Break-even Qty", digits="Product Unit", readonly=True)
    has_breakeven = fields.Boolean(string="Break-even Exists", readonly=True)
    mos_ratio = fields.Float(string="Margin of Safety %", digits=(16, 2), readonly=True)
    operating_leverage = fields.Float(digits=(16, 2), readonly=True)
    leverage_status = fields.Selection(
        [("defined", "Defined"), ("undefined", "Not defined"), ("below_breakeven", "Below break-even")], readonly=True)
    delta_result = fields.Monetary(string="Difference on the Result", readonly=True)
    delta_pct = fields.Float(string="Difference %", digits=(16, 2), readonly=True)
    out_of_range = fields.Boolean(readonly=True)
    step_applied = fields.Monetary(readonly=True)
    warning = fields.Text(readonly=True)
    base_json = fields.Json(readonly=True)
    base_changed = fields.Boolean(compute="_compute_base_changed", store=True)
    base_warning = fields.Char(compute="_compute_base_warning")

    @api.depends(
        "base_json", "analysis_id.price_unit", "analysis_id.variable_unit", "analysis_id.fixed_cost", "analysis_id.volume",
        "analysis_id.range_min", "analysis_id.range_max", "analysis_id.step_ids.qty_from", "analysis_id.step_ids.qty_to",
        "analysis_id.step_ids.fixed_cost", "analysis_id.cost_function_id", "analysis_id.cost_function_id.step_ids.qty_from",
        "analysis_id.cost_function_id.step_ids.qty_to", "analysis_id.cost_function_id.step_ids.amount",
    )
    def _compute_base_changed(self):
        for rec in self:
            rec.base_changed = bool(rec.base_json) and rec.base_json != rec.analysis_id._cmc_base()

    @api.depends("base_changed")
    def _compute_base_warning(self):
        for rec in self:
            rec.base_warning = self.env._("Base changed: recompute the scenarios") if rec.base_changed else False

    @api.constrains("analysis_id", "price_mode", "variable_unit_mode", "fixed_cost_mode", "volume_mode")
    def _check_scenario(self):
        for rec in self:
            if rec.analysis_id.is_multiproduct:
                raise ValidationError(self.env._("A what-if scenario is for one product: use the alternative mix on a multi-product analysis."))
            if not rec._cmc_changes():
                raise ValidationError(self.env._("Change at least one lever."))

    def _cmc_changes(self):
        return {lever: (self["%s_mode" % lever], self["%s_input" % lever]) for lever, _label in LEVERS if self["%s_mode" % lever]}

    def _cmc_compute_results(self):
        for rec in self:
            analysis = rec.analysis_id
            figures = analysis._cmc_simulate(rec._cmc_changes())
            rec.with_context(cmc_deriving=_DERIVING).write({**figures, "base_json": analysis._cmc_base()})

    def action_compute(self):
        self.check_access("write")
        self._cmc_compute_results()
        return True

    @api.model_create_multi
    def create(self, vals_list):
        # the results are written by the engine only
        records = super().create([{name: value for name, value in vals.items() if name not in (*RESULTS, "base_json")} for vals in vals_list])
        records._cmc_compute_results()
        return records

    def write(self, vals):
        if self.env.context.get("cmc_deriving") is _DERIVING:
            return super().write(vals)
        res = super().write({name: value for name, value in vals.items() if name not in (*RESULTS, "base_json")})
        if LEVER_INPUTS & vals.keys():
            self._cmc_compute_results()
        return res
