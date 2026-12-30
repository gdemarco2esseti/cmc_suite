"""FS-0410 US-04: what-if on a confirmed run. The run is read, never written; spending falls only with an action on the resources."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, formatLang

from odoo.addons.cmc_base.models.cmc_utils import qty_rounding

AMOUNTS = tuple("%s_%s" % (name, when) for name in ("spending", "used_cost", "unused_cost") for when in ("before", "after"))
TOTALS = (*AMOUNTS, "redeployed_cost", "benefit")


class CmcAbmSimulation(models.Model):
    _name = "cmc.abm.simulation"
    _inherit = ["cmc.abc.typed"]
    _description = "ABM What-if Simulation"
    _order = "id desc"
    _check_company_auto = True
    _cmc_system_fields = ("state", "warning", "result_ids")

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    run_id = fields.Many2one(
        "cmc.abc.run", string="Starting Run", required=True, ondelete="restrict", index=True, check_company=True,
        domain="[('cmc_confirmed', '=', True)]",
    )
    model_id = fields.Many2one(related="run_id.model_id")
    line_ids = fields.One2many("cmc.abm.simulation.line", "simulation_id", string="Interventions", copy=True)
    state = fields.Selection([("draft", "Draft"), ("done", "Computed")], required=True, default="draft", readonly=True, copy=False)
    result_ids = fields.One2many("cmc.abm.simulation.result", "simulation_id", string="Results", readonly=True, copy=False)
    warning = fields.Text(readonly=True, copy=False)
    spending_before = fields.Monetary(compute="_compute_totals", store=True)
    spending_after = fields.Monetary(compute="_compute_totals", store=True)
    used_cost_before = fields.Monetary(string="Used Cost Before", compute="_compute_totals", store=True)
    used_cost_after = fields.Monetary(string="Used Cost After", compute="_compute_totals", store=True)
    unused_cost_before = fields.Monetary(string="Unused Capacity Before", compute="_compute_totals", store=True)
    unused_cost_after = fields.Monetary(string="Unused Capacity After", compute="_compute_totals", store=True)
    redeployed_cost = fields.Monetary(compute="_compute_totals", store=True)
    benefit = fields.Monetary(string="Spending Benefit", compute="_compute_totals", store=True)

    @api.depends(*["result_ids.%s" % fname for fname in TOTALS])
    def _compute_totals(self):
        for simulation in self:
            for fname in TOTALS:
                simulation[fname] = sum(simulation.result_ids.mapped(fname))

    @api.constrains("run_id")
    def _check_run(self):
        if self.run_id.filtered(lambda run: not run.cmc_confirmed):
            raise ValidationError(self.env._("Simulations start from a confirmed run."))

    def _cmc_system_message(self):
        return self.env._("The results of a simulation are written by Compute only.")

    def write(self, vals):
        res = super().write(vals)
        if "run_id" in vals:
            self._cmc_reset()
        return res

    def _cmc_reset(self):
        """The figures on screen are those of the lines on screen."""
        # why sudo: the results are written by the system, whoever changes the lines
        self.sudo().result_ids.unlink()
        self.sudo().write({"state": "draft", "warning": False})

    def action_compute(self):
        self.check_access("write")
        for simulation in self:
            simulation._cmc_reset()
            vals_list, warning = simulation._cmc_simulate()
            # why sudo: the results are written by Compute only
            self.env["cmc.abm.simulation.result"].sudo().create(vals_list)
            simulation.sudo().write({"state": "done", "warning": warning})
        return True

    def _cmc_simulate(self):
        """(result values, warning) from the rows of the run."""
        self.ensure_one()
        run = self.run_id
        lines = self.line_ids
        if not lines:
            raise UserError(self.env._("Add at least one intervention."))
        money, qty_step = self.currency_id.round, qty_rounding(self.env)
        rows = {row.activity_id.id: row for row in run.activity_cost_ids}
        objects = {row.cost_object_id.id: row for row in run.result_ids}
        self._cmc_check_no_double_count(lines)
        vals_list, lost = [], 0.0
        for (activity, cost_object), group in lines.grouped(lambda ln: (ln.activity_id, ln.cost_object_id)).items():
            if activity:
                row = rows.get(activity.id)
                if not row:
                    raise UserError(self.env._("The activity %s has no cost in the starting run.", activity.display_name))
                spending, used = row.supplied_cost, row.used_qty
                capacity = row.practical_capacity or used
            else:
                row = objects.get(cost_object.id)
                if not row:
                    raise UserError(self.env._("%s has no cost in the starting run.", cost_object.display_name))
                # the slice of the resources that served the object
                spending, used, capacity = row.activity_cost, 0.0, 0.0
            rate = spending / capacity if capacity else 0.0
            used_cost = money(used * rate) if activity else spending
            before = {
                "capacity_before": capacity, "used_qty_before": used, "unused_qty_before": capacity - used, "rate_before": rate,
                "spending_before": money(spending), "used_cost_before": used_cost, "unused_cost_before": money(spending) - used_cost,
            }
            eliminated = False
            action = group.filtered(lambda ln: ln.resource_action != "none")
            if len(action) > 1:
                raise UserError(self.env._("One action on the resources for each activity or cost object."))
            for line in group:
                if line.intervention == "eliminate":
                    used, eliminated = 0.0, True
                    lost += 0.0 if action else line.lost_revenue
                elif cost_object:
                    raise UserError(self.env._("A cost object can only be eliminated."))
                elif line.intervention == "executions":
                    used = run._cmc_executions_qty(row, line.value)
                elif line.intervention == "time":
                    used = used * line.value / line.current_value
                else:
                    capacity = line.value
                    rate = spending / capacity
            after_spending = money(spending)
            redeployed = 0.0
            if action.resource_action == "fill":
                used += action.resource_qty
            if activity and float_compare(used, capacity, precision_rounding=qty_step) > 0:
                raise UserError(self.env._(
                    "%(activity)s: the volume %(used)s exceeds the capacity %(capacity)s.",
                    activity=activity.display_name, used="%g" % used, capacity="%g" % capacity))
            if action.resource_action == "reduce":
                left = action.resource_qty
                if cost_object:
                    if left or not eliminated:
                        raise UserError(self.env._(
                            "For a cost object the reduction removes the resources that served it: eliminate it and leave the quantity at zero."))
                    after_spending = 0.0
                elif float_compare(left, used, precision_rounding=qty_step) < 0:
                    raise UserError(self.env._(
                        "%(activity)s: a capacity of %(left)s does not handle %(used)s, this saving does not exist.",
                        activity=activity.display_name, left="%g" % left, used="%g" % used))
                elif float_compare(left, capacity, precision_rounding=qty_step) > 0:
                    raise UserError(self.env._("%s: a reduction cannot add capacity.", activity.display_name))
                else:
                    after_spending, capacity = money(left * rate), left
            elif action.resource_action == "redeploy":
                moved = action.resource_qty
                if float_compare(moved, capacity - used, precision_rounding=qty_step) > 0:
                    raise UserError(self.env._("%s: only the unused capacity can be moved.", activity.display_name))
                redeployed, capacity = money(moved * rate), capacity - moved
            used_cost = money(used * rate) if activity else (0.0 if eliminated else money(spending))
            vals_list.append({
                "simulation_id": self.id, "activity_id": activity.id, "cost_object_id": cost_object.id, **before,
                "capacity_after": capacity, "used_qty_after": used, "unused_qty_after": capacity - used, "rate_after": rate,
                "spending_after": after_spending, "used_cost_after": used_cost,
                "unused_cost_after": after_spending - used_cost - redeployed if after_spending else 0.0,
                "redeployed_cost": redeployed, "benefit": money(spending) - after_spending,
            })
        warning = False
        if lost:
            warning = self.env._(
                "Lost revenue %(amount)s; spending unchanged until the resources are removed: the cost stays as unused capacity.",
                amount=formatLang(self.env, lost, currency_obj=self.currency_id))
        return vals_list, warning

    def _cmc_check_no_double_count(self, lines):
        """The cost of an activity is inside the activities and the objects it serves, also through others: one of them at a time."""
        activities, objects = lines.activity_id, lines.cost_object_id
        if len(activities) + len(objects) < 2 or not activities:
            return
        served, targets = defaultdict(set), defaultdict(set)
        for flow in self.env["cmc.abc.flow"].search_read(
                [("run_id", "=", self.run_id.id), ("source_activity_id", "!=", False)],
                ["source_activity_id", "target_activity_id", "target_object_id"], load=False):
            if flow["target_activity_id"]:
                served[flow["source_activity_id"]].add(flow["target_activity_id"])
            if flow["target_object_id"]:
                targets[flow["source_activity_id"]].add(flow["target_object_id"])
        for activity in activities:
            reached, todo = {activity.id}, [activity.id]
            while todo:
                fresh = served[todo.pop()] - reached
                reached |= fresh
                todo += fresh
            if (reached - {activity.id}) & set(activities.ids):
                raise UserError(self.env._(
                    "%s serves another activity of the simulation, which already carries its cost: simulate them separately.", activity.display_name))
            if set().union(*(targets[act_id] for act_id in reached)) & set(objects.ids):
                raise UserError(self.env._("Simulate the activities and the cost objects they serve separately: the cost would count twice."))

    def action_cmc_create_action(self):
        self.ensure_one()
        if self.state != "done":
            raise UserError(self.env._("Compute the simulation first."))
        context = {
            "default_simulation_id": self.id, "default_company_id": self.company_id.id, "default_baseline_run_id": self.run_id.id,
            "default_activity_id": self.line_ids.activity_id[:1].id, "default_cost_object_ids": self.line_ids.cost_object_id.ids,
            "default_expected_benefit": self.benefit, "default_scope": "operational",
        }
        return {"type": "ir.actions.act_window", "res_model": "cmc.abm.initiative", "view_mode": "form", "context": context}


class CmcAbmSimulationLine(models.Model):
    _name = "cmc.abm.simulation.line"
    _description = "ABM Simulation Intervention"
    _order = "simulation_id, id"
    _check_company_auto = True

    simulation_id = fields.Many2one("cmc.abm.simulation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="simulation_id.company_id", store=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", index=True, check_company=True, domain="[('node_type', '=', 'activity')]")
    cost_object_id = fields.Many2one("cmc.cost.object", index=True, check_company=True)
    intervention = fields.Selection(
        [("executions", "Fewer executions"), ("time", "Less time or resources per execution"), ("capacity", "More capacity"),
         ("eliminate", "Elimination")],
        required=True,
    )
    value = fields.Float(
        string="New Value (What Remains)", aggregator=None,
        help="What is left after the intervention: the new number of executions (for a timed activity, the number of documents), "
             "the new time per execution or the new capacity (in minutes for a timed activity).")
    current_value = fields.Float(string="Present Time per Execution", default=1.0, aggregator=None)
    lost_revenue = fields.Monetary()
    currency_id = fields.Many2one(related="company_id.currency_id")
    resource_action = fields.Selection(
        [("none", "None"), ("reduce", "Reduce the supply"), ("redeploy", "Redeploy to another activity"), ("fill", "Fill with new volume")],
        string="Action on Resources", required=True, default="none",
    )
    resource_qty = fields.Float(
        string="Quantity of the Action", help="Capacity left after the reduction, capacity moved, or extra volume.", aggregator=None)
    target_activity_id = fields.Many2one(
        "cmc.abc.activity", string="Receiving Activity", check_company=True, domain="[('node_type', '=', 'activity')]")

    @api.constrains(
        "activity_id", "cost_object_id", "intervention", "value", "current_value", "resource_action", "resource_qty", "target_activity_id")
    def _check_line(self):
        for line in self:
            if bool(line.activity_id) == bool(line.cost_object_id):
                raise ValidationError(self.env._("An intervention is on one activity or one cost object."))
            if min(line.value, line.resource_qty) < 0 or (line.intervention == "capacity" and line.value <= 0) or (
                line.intervention == "time" and line.current_value <= 0
            ):
                raise ValidationError(self.env._("The quantities of an intervention cannot be negative, the capacity and the time not zero."))
            if line.resource_action == "redeploy" and (not line.target_activity_id or line.target_activity_id == line.activity_id):
                raise ValidationError(self.env._("Indicate the other activity that receives the capacity."))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.simulation_id._cmc_reset()
        return lines

    def write(self, vals):
        simulations = self.simulation_id
        res = super().write(vals)
        (simulations | self.simulation_id)._cmc_reset()
        return res

    def unlink(self):
        simulations = self.simulation_id
        res = super().unlink()
        simulations._cmc_reset()
        return res


class CmcAbmSimulationResult(models.Model):
    _name = "cmc.abm.simulation.result"
    _description = "ABM Simulation Result"
    _order = "simulation_id, id"

    simulation_id = fields.Many2one("cmc.abm.simulation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="simulation_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    activity_id = fields.Many2one("cmc.abc.activity")
    cost_object_id = fields.Many2one("cmc.cost.object")
    capacity_before = fields.Float(aggregator=None)
    capacity_after = fields.Float(aggregator=None)
    used_qty_before = fields.Float(string="Used Quantity Before", aggregator=None)
    used_qty_after = fields.Float(string="Used Quantity After", aggregator=None)
    unused_qty_before = fields.Float(string="Unused Quantity Before", aggregator=None)
    unused_qty_after = fields.Float(string="Unused Quantity After", aggregator=None)
    rate_before = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    rate_after = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    spending_before = fields.Monetary()
    spending_after = fields.Monetary()
    used_cost_before = fields.Monetary(string="Used Cost Before")
    used_cost_after = fields.Monetary(string="Used Cost After")
    unused_cost_before = fields.Monetary(string="Unused Capacity Before")
    unused_cost_after = fields.Monetary(string="Unused Capacity After")
    redeployed_cost = fields.Monetary()
    benefit = fields.Monetary(string="Spending Benefit")
