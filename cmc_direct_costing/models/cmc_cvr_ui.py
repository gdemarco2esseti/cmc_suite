"""FS-0303/0304/0305: display wrappers of the form. The figures come from the methods of the analysis; nothing is computed twice."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import formatLang

from .cmc_cvr import LEVERS, PARAMETERS, SOURCE_KEYS, whole_units
from .cmc_cvr_source import LINE_PARAMETERS, differs
from .cmc_cvr_whatif import LEVER_FIELDS, MODES

FIGURE_DEPENDS = ("price_unit", "variable_unit", "fixed_cost", "volume", "range_min", "range_max", "is_multiproduct", "has_breakeven")


class CmcCvrAnalysis(models.Model):
    _inherit = "cmc.cvr.analysis"

    show_change_reason = fields.Boolean(compute="_compute_show_change_reason")
    kept_warning = fields.Text(compute="_compute_kept_warning")
    declare_steps = fields.Boolean(string="Fixed Costs in Steps", compute="_compute_declare_steps", readonly=False, store=False)
    leverage_json = fields.Json(compute="_compute_leverage_json")
    sensitivity_json = fields.Json(compute="_compute_sensitivity_json")
    comparison_json = fields.Json(compute="_compute_comparison_json")

    @api.depends(*PARAMETERS, "source_type", "line_ids.price_unit", "line_ids.variable_unit")
    def _compute_show_change_reason(self):
        for rec in self:
            rec.show_change_reason = rec.source_type != "manual" and rec._cmc_value_typed()

    def _cmc_value_typed(self):
        """A value read from the source was changed on the screen: saving it will ask why."""
        origin = self._origin
        if origin:
            if any(self[name] != origin[name] for name in SOURCE_KEYS):
                return False
            read = origin.source_json or {}
            return any(name in read and differs(self[name], origin[name]) for name in PARAMETERS) or any(
                differs(line[name], line._origin[name]) for line in self.line_ids if line._origin.source_json for name in LINE_PARAMETERS)
        try:
            read = self._cmc_read_source()
        except UserError:
            return False
        if not read:
            return False
        return any(name in read["figures"] and differs(self[name], read["figures"][name]) for name in PARAMETERS) or any(
            differs(line[name], figures[name])
            for line in self.line_ids for figures in [read["lines"].get(line.product_id._origin.id)] if figures for name in LINE_PARAMETERS)

    @api.depends("change_ids", "source_json", "fixed_cost", "volume")
    def _compute_kept_warning(self):
        labels = dict(self.env["cmc.cvr.change"]._fields["parameter"]._description_selection(self.env))
        for rec in self:
            texts = []
            for name in PARAMETERS:
                change = rec._cmc_correction(name)
                value = (rec.source_json or {}).get(name, {}).get("value")
                if change and value is not None and differs(value, change.original_value):
                    texts.append(self.env._(
                        "%(parameter)s: your correction %(value)s was kept; the source now reads %(read)s", parameter=labels[name],
                        value=formatLang(self.env, rec[name], digits=2), read=formatLang(self.env, value, digits=2)))
            rec.kept_warning = "\n".join(texts) or False

    @api.depends("step_ids", "cost_function_id")
    def _compute_declare_steps(self):
        for rec in self:
            # why sudo: only the behavior of the function of an analysis the user already reads
            rec.declare_steps = bool(rec.step_ids) or rec.cost_function_id.sudo().behavior == "step"

    @api.depends(*FIGURE_DEPENDS)
    def _compute_leverage_json(self):
        for rec in self:
            # the exact break-even: on the rounded ``bep_qty`` the result is a few cents and the leverage explodes
            exact = rec.fixed_cost / (rec.price_unit - rec.variable_unit) if rec.has_breakeven and not rec.is_multiproduct else 0.0
            volumes = {rec.volume * factor for factor in (0.75, 1.0, 1.25)} | {exact, rec.range_min, rec.range_max}
            rec.leverage_json = False if rec.is_multiproduct else {"rows": rec.leverage_table(sorted(v for v in volumes if v))}

    @api.depends(*FIGURE_DEPENDS, "sens_pct", "cost_function_id", "step_ids.qty_from", "step_ids.qty_to", "step_ids.fixed_cost")
    def _compute_sensitivity_json(self):
        for rec in self:
            rec.sensitivity_json = False if rec.is_multiproduct else rec.sensitivity_analysis()

    @api.depends(*FIGURE_DEPENDS, "bep_qty", "mos_ratio", "operating_leverage", "scenario_ids.name", "scenario_ids.operating_result",
                 "scenario_ids.price_unit", "scenario_ids.variable_unit", "scenario_ids.fixed_cost", "scenario_ids.volume")
    def _compute_comparison_json(self):
        for rec in self:
            rec.comparison_json = rec.scenario_comparison() if rec.scenario_ids else False

    def action_open_simulator(self):
        self.ensure_one()
        self.check_access("read")
        return {
            "type": "ir.actions.act_window", "res_model": "cmc.cvr.simulator", "name": self.env._("Simulate without saving"),
            "views": [(False, "form")], "target": "new",
            "context": {"default_analysis_id": self.id, "default_target": self.operating_result},
        }


class CmcCvrLine(models.Model):
    _inherit = "cmc.cvr.line"

    bep_units = fields.Float("Break-even Units", compute="_compute_bep_units", digits=(16, 0))

    @api.depends("bep_qty")
    def _compute_bep_units(self):
        for line in self:
            line.bep_units = whole_units(line.bep_qty)


class CmcCvrScenario(models.Model):
    _inherit = "cmc.cvr.scenario"

    changes_label = fields.Char(string="Lever Changes", compute="_compute_changes_label")

    @api.onchange(*("%s_%s" % (lever, part) for lever in LEVER_FIELDS for part in ("mode", "input")))
    def _onchange_levers(self):
        """The figures of the popup and of the row are there before the analysis is saved."""
        changes = self._cmc_changes()
        if self.analysis_id and changes:
            self.update(self.analysis_id._cmc_simulate(changes))

    @api.depends(*("%s_%s" % (lever, part) for lever in LEVER_FIELDS for part in ("mode", "input")))
    def _compute_changes_label(self):
        names = dict(self.env["cmc.cvr.analysis"]._fields["iso_lever"]._description_selection(self.env))
        for rec in self:
            texts = []
            for lever, (mode, figure) in rec._cmc_changes().items():
                number = formatLang(self.env, figure, digits=1 if mode == "percent" else 2)
                sign = "+" if figure > 0 and mode != "value" else ""
                texts.append("%s %s%s%s" % (names[lever], "= " if mode == "value" else sign, number, "%" if mode == "percent" else ""))
            rec.changes_label = " · ".join(texts)


class CmcCvrSimulator(models.TransientModel):
    """What-if and goal seek on an analysis the user only reads: every result is computed, nothing is written on the analysis."""

    _name = "cmc.cvr.simulator"
    _description = "CVR Simulation without Saving"

    analysis_id = fields.Many2one("cmc.cvr.analysis", required=True, readonly=True, ondelete="cascade")
    currency_id = fields.Many2one(related="analysis_id.currency_id")
    price_mode = fields.Selection(MODES, string="Price: kind of change")
    price_input = fields.Float(string="Price: change", digits=(16, 6))
    variable_unit_mode = fields.Selection(MODES, string="Variable cost: kind of change")
    variable_unit_input = fields.Float(string="Variable cost: change", digits=(16, 6))
    fixed_cost_mode = fields.Selection(MODES, string="Fixed cost: kind of change")
    fixed_cost_input = fields.Float(string="Fixed cost: change", digits=(16, 6))
    volume_mode = fields.Selection(MODES, string="Volume: kind of change")
    volume_input = fields.Float(string="Volume: change", digits=(16, 6))
    operating_result = fields.Monetary(compute="_compute_simulation")
    delta_result = fields.Monetary(string="Difference on the Result", compute="_compute_simulation")
    bep_units = fields.Float("Break-even Units", compute="_compute_simulation", digits=(16, 0))
    has_breakeven = fields.Boolean(compute="_compute_simulation")
    mos_ratio = fields.Float(string="Margin of Safety %", compute="_compute_simulation", digits=(16, 2))
    warning = fields.Text(compute="_compute_simulation")

    lever = fields.Selection(LEVERS, string="Lever to Solve", default="price")
    target = fields.Monetary(string="Result to Reach")
    goal_value = fields.Float(string="Value Needed", compute="_compute_goal", digits=(16, 2))
    goal_change_pct = fields.Float(string="Change on the Base %", compute="_compute_goal", digits=(16, 2))
    goal_message = fields.Text(compute="_compute_goal")

    def _cmc_changes(self):
        return {lever: (self["%s_mode" % lever], self["%s_input" % lever]) for lever in LEVER_FIELDS if self["%s_mode" % lever]}

    @api.depends("analysis_id", *("%s_%s" % (lever, part) for lever in LEVER_FIELDS for part in ("mode", "input")))
    def _compute_simulation(self):
        for rec in self:
            figures = rec.analysis_id.simulate_scenario(rec._cmc_changes())
            rec.update({name: figures[name] for name in ("operating_result", "delta_result", "has_breakeven", "mos_ratio", "warning")})
            rec.bep_units = whole_units(figures["bep_qty"])

    @api.depends("lever", "target", "analysis_id", *("%s_%s" % (lever, part) for lever in LEVER_FIELDS for part in ("mode", "input")))
    def _compute_goal(self):
        for rec in self:
            rec.goal_value = rec.goal_change_pct = 0.0
            rec.goal_message = False
            if not rec.lever:
                continue
            # the levers simulated above, but the one that is solved
            changes = {lever: change for lever, change in rec._cmc_changes().items() if lever != rec.lever}
            try:
                found = rec.analysis_id.goal_seek(rec.lever, rec.target, changes)
            except UserError as error:
                rec.goal_message = error.args[0]
                continue
            rec.goal_value = found["units"] if found["units"] is not None else found["value"]
            rec.goal_change_pct = found["change_pct"] or 0.0
            rec.goal_message = found["warning"]
