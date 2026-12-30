from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class CmcAbcVersionCompare(models.TransientModel):
    _name = "cmc.abc.version.compare"
    _description = "ABC Version Comparison"

    base_run_id = fields.Many2one("cmc.abc.run", required=True, domain="[('state', '=', 'done')]")
    new_run_id = fields.Many2one("cmc.abc.run", required=True, domain="[('state', '=', 'done')]")
    currency_id = fields.Many2one(related="base_run_id.currency_id")
    line_ids = fields.One2many("cmc.abc.version.compare.line", "compare_id")
    base_total = fields.Monetary(readonly=True)
    new_total = fields.Monetary(readonly=True)
    log_ids = fields.Many2many("cmc.abc.model.log", compute="_compute_log_ids", string="Changes of the New Version")

    def _compute_display_name(self):
        for compare in self:
            compare.display_name = self.env._("Version Comparison")

    @api.depends("new_run_id")
    def _compute_log_ids(self):
        for compare in self:
            compare.log_ids = compare.new_run_id.model_id.log_ids

    def action_compute(self):
        self.ensure_one()
        base, new = self.base_run_id, self.new_run_id
        if base.company_id != new.company_id or (base.date_from, base.date_to) != (new.date_from, new.date_to):
            raise UserError(self.env._("Compare two runs of the same period."))
        if {base.state, new.state} != {"done"}:
            raise UserError(self.env._("Only computed runs can be compared."))
        # what each object keeps: the lines add up to the cost on the objects of the run
        before, after = ({row.cost_object_id.id: row.amount - row.forwarded_amount for row in run.result_ids} for run in (base, new))
        lines = []
        for oid in {**before, **after}:
            old, value = before.get(oid, 0.0), after.get(oid, 0.0)
            lines.append(Command.create({
                "cost_object_id": oid, "base_amount": old, "new_amount": value, "difference": value - old,
                "difference_percent": (value - old) / old * 100.0 if old else 0.0,
            }))
        self.write({
            "line_ids": [Command.clear(), *lines], "base_total": sum(before.values()), "new_total": sum(after.values()),
        })
        return True


class CmcAbcVersionCompareLine(models.TransientModel):
    _name = "cmc.abc.version.compare.line"
    _description = "ABC Version Comparison Line"

    compare_id = fields.Many2one("cmc.abc.version.compare", required=True, ondelete="cascade", index=True)
    cost_object_id = fields.Many2one("cmc.cost.object")
    currency_id = fields.Many2one(related="compare_id.currency_id")
    base_amount = fields.Monetary()
    new_amount = fields.Monetary()
    difference = fields.Monetary()
    difference_percent = fields.Float(digits=(16, 2), aggregator=None)
