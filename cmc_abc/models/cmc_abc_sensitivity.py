"""FS-0412 US-06: how much an error on the heavy estimates moves the cost of the objects. The run is only read."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

# the flows that carry the cost of an activity or of an object further on
PASSING_STAGES = ("activity", "object", "peak", "sustaining")
NEGLIGIBLE = 1e-7


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    sensitivity_pct = fields.Float(string="Sensitivity Change (%)", default=10.0, aggregator=None)

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        target.sensitivity_pct = self.sensitivity_pct


class CmcAbcSensitivity(models.TransientModel):
    _name = "cmc.abc.sensitivity"
    _description = "ABC Sensitivity Test"

    run_id = fields.Many2one("cmc.abc.run", string="Run", required=True, ondelete="cascade", domain="[('state', '=', 'done')]")
    currency_id = fields.Many2one(related="run_id.currency_id")
    line_ids = fields.One2many("cmc.abc.sensitivity.line", "sensitivity_id", string="Changes")
    result_ids = fields.One2many("cmc.abc.sensitivity.result", "sensitivity_id", string="Effect on the Objects", readonly=True)
    base_total = fields.Monetary(string="Total Before", readonly=True)
    new_total = fields.Monetary(string="Total After", readonly=True)

    @api.depends_context("lang")
    def _compute_display_name(self):
        self.display_name = self.env._("Sensitivity")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records.filtered(lambda r: not r.line_ids):
            percent = record.run_id.model_id.sensitivity_pct or 10.0
            record.line_ids = [
                Command.create({"activity_id": row.activity_id.id, "change_percent": percent})
                for row in record.run_id.activity_cost_ids.filtered(lambda r: r.pareto_class == "A")
            ]
        return records

    def action_compute(self):
        self.ensure_one()
        run = self.run_id
        if run.state != "done":
            raise UserError(self.env._("A sensitivity test reads a computed run."))
        rows = {row.activity_id.id: row for row in run.activity_cost_ids}
        results = {result.cost_object_id.id: result for result in run.result_ids}
        out = defaultdict(list)  # node -> [(node it passes cost to, share of its cost)]
        for flow in run.flow_ids.filtered(lambda f: f.stage in PASSING_STAGES):
            if flow.source_activity_id:
                source, total = ("a", flow.source_activity_id.id), rows[flow.source_activity_id.id].total_cost
            else:
                source, total = ("o", flow.source_object_id.id), results[flow.source_object_id.id].amount
            target = ("a", flow.target_activity_id.id) if flow.target_activity_id else ("o", flow.target_object_id.id)
            if total:
                out[source].append((target, flow.amount / total))
        pending = defaultdict(float)
        for line in self.line_ids:
            if line.activity_id.id in rows:
                pending[("a", line.activity_id.id)] += rows[line.activity_id.id].resource_cost * line.change_percent / 100.0
        received, forwarded = defaultdict(float), defaultdict(float)
        while pending:
            node, delta = pending.popitem()
            if abs(delta) < NEGLIGIBLE:
                continue
            for target, share in out[node]:
                moved = delta * share
                if node[0] == "o":
                    forwarded[node[1]] += moved
                if target[0] == "o":
                    received[target[1]] += moved
                pending[target] += moved
        money = self.currency_id.round
        # what each object keeps: a cost passed on is counted by who receives it, so the rows add up to the totals
        kept = {object_id: (result.amount - result.forwarded_amount, money(received[object_id] - forwarded[object_id]), False)
                for object_id, result in results.items()}
        for flow in run.flow_ids.filtered(lambda f: f.stage == "sustaining"):
            object_id = flow.target_object_id.id
            base = kept.get(object_id, (0.0,))[0] + flow.amount
            kept[object_id] = (base, money(received[object_id]), self.env._("Business-sustaining activities"))
        vals_list = [Command.create({
            "cost_object_id": object_id, "label": label or self.env["cmc.cost.object"].browse(object_id).display_name,
            "base_amount": base, "new_amount": base + difference, "difference": difference,
            "difference_percent": difference / base * 100.0 if base else 0.0,
        }) for object_id, (base, difference, label) in kept.items()]
        self.write({
            "result_ids": [Command.clear(), *vals_list], "base_total": sum(base for base, _difference, _label in kept.values()),
            "new_total": sum(base + difference for base, difference, _label in kept.values()),
        })
        return {
            "type": "ir.actions.act_window", "name": self.display_name, "res_model": self._name, "res_id": self.id, "view_mode": "form",
            "target": "new"}


class CmcAbcSensitivityLine(models.TransientModel):
    _name = "cmc.abc.sensitivity.line"
    _description = "ABC Sensitivity Change"

    sensitivity_id = fields.Many2one("cmc.abc.sensitivity", required=True, ondelete="cascade")
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade")
    change_percent = fields.Float(string="Change (%)", aggregator=None)


class CmcAbcSensitivityResult(models.TransientModel):
    _name = "cmc.abc.sensitivity.result"
    _description = "ABC Sensitivity Effect"
    _order = "sensitivity_id, id"

    sensitivity_id = fields.Many2one("cmc.abc.sensitivity", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="sensitivity_id.currency_id")
    cost_object_id = fields.Many2one("cmc.cost.object", string="Cost Object", ondelete="cascade")
    label = fields.Char(string="Cost Object or Work")
    base_amount = fields.Monetary(string="Cost Before")
    new_amount = fields.Monetary(string="Cost After")
    difference = fields.Monetary()
    difference_percent = fields.Float(string="Difference (%)", aggregator=None)
