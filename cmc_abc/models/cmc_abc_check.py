from odoo import fields, models
from odoo.tools import formatLang

from .cmc_abc_loop import loops

GAP_EPSILON = 1e-9


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_abc_tolerance = fields.Float(
        string="ABC Conservation Tolerance", default=1.0, help="Difference a run of a model version may carry and still be computed.",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_abc_tolerance = fields.Float(related="company_id.cmc_abc_tolerance", readonly=False)


class CmcAbcCheck(models.Model):
    _name = "cmc.abc.check"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Run Check"
    _order = "run_id, id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    code = fields.Char(required=True)
    label = fields.Char(required=True)
    message = fields.Text()
    expected = fields.Monetary()
    actual = fields.Monetary()
    difference = fields.Monetary()
    status = fields.Selection([("ok", "OK"), ("warning", "Warning"), ("error", "Error")], required=True, default="ok")


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    def _cmc_resources_outside_activities(self):
        """Resource cost of the run that no activity holds by design (unused capacity and variances of a source). Extension point."""
        return 0.0

    def _cmc_checks(self):
        """Values of the ``cmc.abc.check`` rows of the run, read after its results. Extension point.
        A row in error keeps the run in draft, without figures (DL-391). Model versions only (DL-366)."""
        self.ensure_one()
        if not self.model_id:
            return []
        money = lambda amount: formatLang(self.env, amount, currency_obj=self.currency_id)  # noqa: E731
        entered = self.total_resource_cost + self.total_traced_cost
        actual = (self.total_object_cost + self.sustaining_cost + self.unused_capacity_cost + self.unallocated_amount
                  - self.spending_variance - self.volume_variance)
        gap = self.matrix_gap_cost
        difference = self.currency_id.round(entered - actual + gap)
        if abs(difference) <= self.company_id.cmc_abc_tolerance + GAP_EPSILON:
            expected, difference, status = entered, 0.0, "ok"
            message = self.env._(
                "Resources %(resources)s = cost objects %(objects)s + structure %(structure)s + unused capacity %(unused)s",
                resources=money(entered), objects=money(self.total_object_cost), structure=money(self.sustaining_cost),
                unused=money(self.unused_capacity_cost),
            )
        else:
            expected, status = entered + max(gap, 0.0), "error"
            message = self.env._("The assigned total differs from the resource total by %s.", money(abs(difference)))
        checks = [{
            "code": "conservation", "label": self.env._("Resources = cost objects + sustaining + unused capacity + unallocated"),
            "message": message, "expected": expected, "actual": expected - difference, "difference": difference, "status": status,
        }]
        flows = self.flow_ids
        stages = (
            ("stage_resources", self.env._("Resources = activities"), self.total_resource_cost - self._cmc_resources_outside_activities(),
             sum(self.activity_cost_ids.mapped("resource_cost"))),
            ("stage_secondary", self.env._("Given by the activities = received by the activities"),
             sum(flows.filtered(lambda f: f.stage == "activity").mapped("amount")), sum(self.activity_cost_ids.mapped("received_cost"))),
            ("stage_objects", self.env._("Charged by the activities = received by the objects"),
             sum(flows.filtered(lambda f: f.stage == "object" and f.source_activity_id).mapped("amount")),
             sum(self.result_ids.mapped("activity_cost"))),
        )
        checks += [{
            "code": code, "label": label, "expected": expected, "actual": actual, "difference": expected - actual,
            "status": "ok" if self.currency_id.is_zero(expected - actual) else "error",
        } for code, label, expected, actual in stages]
        arcs = [(f.source_activity_id.id, f.target_activity_id.id) for f in flows if f.stage == "activity"]
        looped = loops({node for arc in arcs for node in arc}, arcs)
        if looped:
            names = ", ".join(self.env["cmc.abc.activity"].browse(sorted(looped)).mapped("name"))
            checks.append({
                "code": "reciprocal", "label": self.env._("Reciprocal activities"), "status": "ok",
                "message": self.env._("Solved with simultaneous equations between the activities %(names)s.", names=names),
            })
        return checks
