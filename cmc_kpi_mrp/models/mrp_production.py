from odoo import api, fields, models
from odoo.tools.intervals import Intervals


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    cmc_is_rework = fields.Boolean(
        string="Rework", copy=False, help="Re-processes units that failed the first pass (first-pass yield KPI)."
    )
    cmc_date_released = fields.Datetime(
        string="Released On", copy=False, readonly=True,
        help="Release to the shop floor: stamped at confirmation. Start of the manufacturing lead time.",
    )
    # why stored: the lead-time feeder groups on it, so its cost does not grow with the orders
    cmc_lead_time = fields.Float(
        string="Lead Time (min)", compute="_compute_cmc_lead_time", store=True,
        help="Minutes from release (else creation) to close of a done order.",
    )

    # why stored: the value-added feeder sums it in SQL, without loading the time entries
    cmc_productive_minutes = fields.Float(
        string="Productive Minutes", compute="_compute_cmc_productive_minutes", store=True,
        help="Productive time entries of ALL the work orders merged: time shared by parallel operations counts once.",
    )

    @api.depends("workorder_ids.time_ids.date_start", "workorder_ids.time_ids.date_end", "workorder_ids.time_ids.loss_type")
    def _compute_cmc_productive_minutes(self):
        for production in self:
            # running timers (no end) do not count yet
            times = production.workorder_ids.time_ids.filtered(lambda t: t.loss_type == "productive" and t.date_start and t.date_end)
            production.cmc_productive_minutes = sum(
                (stop - start).total_seconds() / 60 for start, stop, _timers in Intervals([(t.date_start, t.date_end, t) for t in times])
            )

    @api.depends("state", "date_finished", "cmc_date_released", "create_date")
    def _compute_cmc_lead_time(self):
        for production in self:
            start = production.cmc_date_released or production.create_date
            if production.state != "done" or not production.date_finished or not start:
                production.cmc_lead_time = 0.0
                continue
            production.cmc_lead_time = max((production.date_finished - start).total_seconds() / 60, 0.0)

    def _get_backorder_mo_vals(self):
        # why: a backorder is the same job, so rework flag and release date (lead time) carry over
        vals = super()._get_backorder_mo_vals()
        vals.update(cmc_is_rework=self.cmc_is_rework, cmc_date_released=self.cmc_date_released)
        return vals

    def action_confirm(self):
        # why not date_start: core rewrites it at the first work-order start/finish, so it is not a release
        self.filtered(lambda mo: not mo.cmc_date_released).cmc_date_released = fields.Datetime.now()
        return super().action_confirm()
