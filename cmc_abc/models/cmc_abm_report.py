"""FS-0410: reports by attribute on a computed run, and the process view."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.tools import formatLang

VALUE_ADDED_CODES = ("VA1", "VA2", "VA3", "VA4", "VA", "BVA", "NVA")
# not required work: classes 3 and 4, or the NVA of the older three-value scale
ELIMINABLE_CODES = ("VA3", "VA4", "NVA")
COQ_SIDES = {
    "prevention": "conformance", "appraisal": "conformance", "internal_failure": "nonconformance", "external_failure": "nonconformance",
}
QUADRANTS = [
    ("resize", "Downsize"), ("leverage", "Leverage"), ("outsource", "Outsource"), ("improve", "Improve now"),
]


class CmcAttributeValue(models.Model):
    _inherit = "cmc.attribute.value"

    cmc_improvement_min = fields.Float(string="Improvement from (%)", aggregator=None)
    cmc_improvement_max = fields.Float(string="Improvement to (%)", aggregator=None)

    @api.model
    def _cmc_ship_bands(self):
        """Limits of the shipped classes of room for improvement, where nobody set them; on install and upgrade."""
        bands = {"i1": (0, 5), "i2": (5, 15), "i3": (15, 25), "i4": (25, 50), "i5": (50, 100)}
        for code, (low, high) in bands.items():
            value = self.env.ref("cmc_abc.cmc_attribute_value_improvement_%s" % code, raise_if_not_found=False)
            if value and not value.cmc_improvement_min and not value.cmc_improvement_max:
                value.write({"cmc_improvement_min": low, "cmc_improvement_max": high})


class CmcAbcActivityCost(models.Model):
    _inherit = "cmc.abc.activity.cost"

    # snapshots, like the other judgements of the run
    importance_value_id = fields.Many2one("cmc.attribute.value", string="Importance")
    performance_value_id = fields.Many2one("cmc.attribute.value", string="Performance")
    improvement_value_id = fields.Many2one("cmc.attribute.value", string="Room for Improvement")
    is_eliminable = fields.Boolean(string="Eliminable")
    quadrant = fields.Selection(QUADRANTS, string="Importance and Performance")
    potential_min = fields.Monetary(string="Potential from")
    potential_max = fields.Monetary(string="Potential to")
    coq_side = fields.Selection(
        [("conformance", "Conformance"), ("nonconformance", "Non-conformance")], string="Conformance", compute="_compute_coq_side", store=True)
    center_split = fields.Char(string="By Center", compute="_compute_center_split", groups="cmc_base.group_cmc_direction")

    @api.depends("coq_value_id.code")
    def _compute_coq_side(self):
        for row in self:
            row.coq_side = COQ_SIDES.get(row.coq_value_id.code, False)

    @api.depends("run_id", "activity_id")
    def _compute_center_split(self):
        """"Sales office: 50,000.00 € · Shipping: ...", largest first: where the inefficiency sits."""
        self.center_split = False
        centers = self.env["account.analytic.account"]
        for run, rows in self.grouped("run_id").items():
            split = defaultdict(list)
            for (activity_id, center_id), amount in run._cmc_activity_center_matrix().items():
                split[activity_id].append((amount, centers.browse(center_id)))
            for row in rows:
                row.center_split = " · ".join(
                    "%s: %s" % (center.display_name or self.env._("No center"), formatLang(self.env, amount, currency_obj=run.currency_id))
                    for amount, center in sorted(split[row.activity_id.id], key=lambda pair: -pair[0]))


class CmcAbcProcessCost(models.Model):
    _name = "cmc.abc.process.cost"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Cost of a Process"
    _order = "run_id, amount desc, id"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    process_id = fields.Many2one("cmc.abc.activity", string="Process", index=True)
    amount = fields.Monetary(string="Cost")
    elapsed_median = fields.Float(string="Median Elapsed Time (working hours)", compute="_compute_elapsed")
    has_elapsed = fields.Boolean(compute="_compute_elapsed")

    @api.depends("run_id", "process_id")
    def _compute_elapsed(self):
        for run, rows in self.grouped("run_id").items():
            elapsed = run._cmc_process_elapsed()
            for row in rows:
                row.elapsed_median = elapsed.get(row.process_id.id, 0.0)
                row.has_elapsed = row.process_id.id in elapsed


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    process_cost_ids = fields.One2many("cmc.abc.process.cost", "run_id", string="Cost of the Processes")
    coq_total = fields.Monetary(string="Quality Cost", compute="_compute_coq", groups="cmc_base.group_cmc_direction")
    coq_conformance = fields.Monetary(string="Conformance Cost", compute="_compute_coq", groups="cmc_base.group_cmc_direction")
    coq_nonconformance = fields.Monetary(string="Non-conformance Cost", compute="_compute_coq", groups="cmc_base.group_cmc_direction")
    coq_conformance_percent = fields.Float(string="Conformance (%)", compute="_compute_coq", groups="cmc_base.group_cmc_direction")
    coq_nonconformance_percent = fields.Float(string="Non-conformance (%)", compute="_compute_coq", groups="cmc_base.group_cmc_direction")

    def _cmc_abm_snapshot(self, rows, flows, results):
        super()._cmc_abm_snapshot(rows, flows, results)
        fnames = ("va_class_value_id", "importance_value_id", "performance_value_id", "improvement_value_id")
        values = self.env["cmc.attribute.value"].browse({row[fname] for row in rows for fname in fnames if row[fname]})
        by_id = {value.id: value for value in values}
        code_of = {value.id: value.code for value in values}
        for row in rows:
            improvement = by_id.get(row["improvement_value_id"])
            importance, performance = code_of.get(row["importance_value_id"]), code_of.get(row["performance_value_id"])
            quadrant = False
            if importance and performance:
                essential = importance in ("critical", "essential")
                below = performance == "below"
                quadrant = ("improve" if essential else "outsource") if below else ("leverage" if essential else "resize")
            row.update(
                is_eliminable=code_of.get(row["va_class_value_id"]) in ELIMINABLE_CODES,
                quadrant=quadrant,
                potential_min=self.currency_id.round(row["resource_cost"] * improvement.cmc_improvement_min / 100.0) if improvement else 0.0,
                potential_max=self.currency_id.round(row["resource_cost"] * improvement.cmc_improvement_max / 100.0) if improvement else 0.0,
            )

    def _cmc_build_results(self):
        super()._cmc_build_results()
        costs = self._cmc_process_costs()
        self.env["cmc.abc.process.cost"].create([
            {"run_id": self.id, "process_id": process, "amount": self.currency_id.round(amount)} for process, amount in costs.items()
        ])

    def _cmc_process_elapsed(self):
        """{process id: median working hours end to end}. Extension point: the time measures live in another module."""
        return {}

    @api.depends("activity_cost_ids.resource_cost", "activity_cost_ids.coq_value_id")
    def _compute_coq(self):
        splits = self._cmc_coq_splits()
        for run in self:
            split = splits.get(run.id, {})
            for name in ("coq_total", "coq_conformance", "coq_nonconformance", "coq_conformance_percent", "coq_nonconformance_percent"):
                run[name] = split.get(name if name == "coq_total" else name.removeprefix("coq_"), 0.0)

    def _cmc_value_added_split(self):
        """{value-added class: stage-1 cost}, with "unclassified", "eliminable" and "total"."""
        self.ensure_one()
        split = dict.fromkeys((*VALUE_ADDED_CODES, "unclassified"), 0.0)
        eliminable = 0.0
        for row in self.activity_cost_ids:
            code = row.va_class_value_id.code
            split[code if code in VALUE_ADDED_CODES else "unclassified"] += row.resource_cost
            eliminable += row.resource_cost if row.is_eliminable else 0.0
        split["total"] = sum(split.values())
        split["eliminable"] = eliminable
        return split

    def _cmc_inefficiency_case(self):
        """[{"activity", "cost", "potential_min", "potential_max", "centers": {center id: amount}}] of the judged activities."""
        self.ensure_one()
        centers = defaultdict(dict)
        for (activity_id, center_id), amount in self._cmc_activity_center_matrix().items():
            centers[activity_id][center_id] = self.currency_id.round(amount)
        return [
            {
                "activity": row.activity_id, "cost": row.resource_cost, "potential_min": row.potential_min,
                "potential_max": row.potential_max, "centers": centers[row.activity_id.id],
            }
            for row in self.activity_cost_ids.filtered("improvement_value_id").sorted(lambda r: -r.potential_max)
        ]
