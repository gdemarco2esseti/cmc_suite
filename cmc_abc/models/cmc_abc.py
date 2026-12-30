import math
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import float_compare, float_round

from odoo.addons.cmc_base.models.cmc_utils import is_whole_months, month_start, qty_rounding

from .cmc_abc_campaign import JUDGEMENTS
from .cmc_abc_extend import ABC_COPY, LEVELS

# Explicit precision for activity-driver quantities. A bare `if base` truthiness
# test lets a degenerate 1e-18 through the CHECK(driver_qty > 0) constraint and
# yields an astronomic coefficient; largest_remainder then walks its residual one
# `rounding` step at a time (tens of millions of iterations). Below this
# threshold the driver base counts as absent and the pool stays unallocated.
DRIVER_QTY_ROUNDING = 1e-6


def _batches(units, batch_size):
    """A started batch is a whole batch."""
    return math.ceil(float_round(units / batch_size, precision_digits=6))
# what makes an edge the user's: a change of one of these stops Compute from reading it again
TYPED_EDGE_FIELDS = {
    "activity_id", "source_object_id", "target_activity_id", "cost_object_id", "product_id", "driver_id", "output_units", "batch_size", "driver_qty",
}


class CmcAbcActivity(models.Model):
    _name = "cmc.abc.activity"
    _inherit = ["cmc.attribute.mixin"]
    _description = "ABC Activity"
    _order = "code, name"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True
    )
    driver_id = fields.Many2one(
        "cmc.cost.driver", string="Default Activity Driver", check_company=True,
        help="Cost driver that typically measures this activity's output.",
    )
    level_warning = fields.Char(string="Driver Level Advice", compute="_compute_level_warning")
    level_confirmed = fields.Boolean(string="Level Confirmed", help="Confirmed anyway: the driver measures another level.")
    measure_line_ids = fields.One2many("cmc.abc.activity.measure", "activity_id", string="Performance Measures", copy=True)
    node_type = fields.Selection(
        [("process", "Process"), ("activity", "Activity"), ("task", "Task")],
        required=True, default="activity", index=True,
        help="Process > activity > task. Only activities carry cost: a process is the roll-up of its activities.",
    )
    parent_id = fields.Many2one("cmc.abc.activity", string="Parent Node", index=True, check_company=True, ondelete="restrict")
    child_ids = fields.One2many("cmc.abc.activity", "parent_id", string="Children")
    cost_level = fields.Selection(LEVELS, help="Cost hierarchy level (Kaplan & Cooper).")
    owner_id = fields.Many2one("res.users", string="Owner")
    is_sustaining = fields.Boolean(
        compute="_compute_is_sustaining", store=True, readonly=False, string="Business-sustaining",
        help="Its cost goes to the business-sustaining object, never to products or customers. "
             "Follows the cost level (Facility) by default; you can change it by hand.",
    )

    # ---- model version (spec 04): the rules below apply to the activities of a version only (DL-366)
    model_id = fields.Many2one("cmc.abc.model", string="Model Version", index=True, check_company=True, ondelete="cascade")
    origin_id = fields.Many2one(
        "cmc.abc.activity", string="Previous Version", readonly=True, copy=False, index=True, ondelete="set null",
        help="The same activity in the version this one was copied from.",
    )
    description = fields.Text(string="Tasks")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", index=True, check_company=True)
    process_id = fields.Many2one(
        "cmc.abc.activity", string="Process", compute="_compute_process_id", store=True, readonly=False, copy=False, index=True,
        domain="[('node_type', '=', 'process'), ('model_id', '=', model_id)]",
    )
    macro_id = fields.Many2one(
        "cmc.abc.macro", string="Macro-activity", index=True, check_company=True, domain="[('model_id', '=', model_id)]",
    )
    activity_type = fields.Selection([("primary", "Primary"), ("secondary", "Secondary")], required=True, default="primary")
    reassign_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Reassignment Basis", check_company=True, help="How a secondary activity reaches the primary ones.",
    )
    ideal_object_code = fields.Selection(
        [("A", "A - Suppliers"), ("B", "B - Products and services"), ("C", "C - Customers"), ("D", "D - Business sustaining"),
         ("E", "E - Intermediate")],
    )
    cost_cause = fields.Text(string="Cost Drivers", help="Causes of the workload, in words.")
    mission_role = fields.Selection([("core", "Core"), ("enabling", "Enabling")], default="core", help="Enabling: it supports the mission without being part of it.")
    attribute_log_ids = fields.One2many("cmc.abc.attribute.log", "activity_id", string="Attribute History")
    dictionary_warning = fields.Text(compute="_compute_dictionary_warning")

    _code_free_uniq = models.UniqueIndex("(code, company_id) WHERE model_id IS NULL", "Activity code must be unique per company.")
    _code_version_uniq = models.UniqueIndex(
        "(model_id, code) WHERE model_id IS NOT NULL", "The activity code must be unique in the model version.")

    @api.depends("parent_id.node_type")
    def _compute_process_id(self):
        for activity in self:
            activity.process_id = activity.parent_id if activity.parent_id.node_type == "process" else False

    @api.model
    def _cmc_name_is_verb_object(self, name, lang):
        words = (name or "").lower().split()
        if len(words) < 2:
            return False
        # why: only Italian lets the infinitive be told from the ending; elsewhere two words are enough
        return words[0].endswith(("are", "ere", "ire", "rre", "arsi", "ersi", "irsi")) if (lang or "").startswith("it") else True

    @api.model
    def _cmc_prototype_advice(self, name):
        name = (name or "").lower()
        if name.startswith("supervis") or "meeting" in name or "riunion" in name:
            return self.env._(
                "In the prototype describe the work that serves an object: meetings and supervision belong to the activities they serve.")
        return False

    @api.depends("name", "model_id.kind", "node_type")
    @api.depends_context("lang")
    def _compute_dictionary_warning(self):
        for activity in self:
            advice = []
            if activity.model_id and activity.node_type == "activity":
                if activity.model_id.kind == "prototype" and self._cmc_prototype_advice(activity.name):
                    advice.append(self._cmc_prototype_advice(activity.name))
                if not self._cmc_name_is_verb_object(activity.name, self.env.lang):
                    advice.append(self.env._('Use the form verb + object (e.g. "Set up the machine").'))
            activity.dictionary_warning = "\n".join(advice) or False

    @api.depends("cost_level", "driver_id.cmc_abc_level")
    @api.depends_context("lang")
    def _compute_level_warning(self):
        for activity in self:
            activity.level_warning = activity._cmc_level_message() if activity.model_id and activity._cmc_level_differs() else False

    def _cmc_level_differs(self):
        level, driver_level = self.cost_level, self.driver_id.cmc_abc_level
        return bool(level and driver_level and level != driver_level and level != "facility")

    def _cmc_level_message(self):
        labels = dict(self._fields["cost_level"]._description_selection(self.env))
        return self.env._(
            "Driver of level %(driver_level)s on an activity of level %(activity_level)s: risk of distortion.",
            driver_level=labels[self.driver_id.cmc_abc_level].lower(), activity_level=labels[self.cost_level].lower(),
        )

    @api.depends("cost_level")
    def _compute_is_sustaining(self):
        for activity in self:
            activity.is_sustaining = activity.cost_level == "facility"

    @api.constrains("node_type", "parent_id")
    def _check_hierarchy(self):
        # the children are checked too: changing the type of a node can orphan them
        for activity in self | self.child_ids:
            parent_type = activity.parent_id.node_type
            if (
                (activity.node_type == "process" and activity.parent_id and not (activity.model_id and parent_type == "process"))
                or (activity.node_type == "activity" and activity.parent_id and parent_type != "process")
                or (activity.node_type == "task" and parent_type != "activity")
            ):
                raise ValidationError(
                    self.env._(
                        "%(name)s: a process has no parent, an activity sits under a process and a task under an activity.",
                        name=activity.display_name,
                    )
                )

    @api.constrains("parent_id")
    def _check_no_loop(self):
        if self._has_cycle():
            raise ValidationError(self.env._("A process cannot be placed under itself."))

    @api.constrains("model_id", "company_id", "parent_id", "macro_id")
    def _check_version_links(self):
        for activity in self | self.child_ids:
            if activity.model_id and activity.company_id != activity.model_id.company_id:
                raise ValidationError(self.env._("%s: an activity belongs to the company of its model version.", activity.display_name))
            if (activity.parent_id and activity.parent_id.model_id != activity.model_id) or (
                activity.macro_id and activity.macro_id.model_id != activity.model_id
            ):
                raise ValidationError(self.env._(
                    "%s: process, parent and macro-activity must belong to the same model version.", activity.display_name))

    @api.constrains("model_id", "node_type", "cost_level", "activity_type", "reassign_driver_id", "driver_id")
    def _check_dictionary(self):
        for activity in self.filtered(lambda a: a.model_id and a.node_type == "activity"):
            if not activity.cost_level:
                raise ValidationError(self.env._("Indicate the hierarchy level of the activity (unit, batch, product, customer, facility)."))
            if activity.activity_type == "secondary" and not activity.reassign_driver_id:
                raise ValidationError(self.env._("A secondary activity must indicate the basis that charges it to the primary ones."))
            if activity.cost_level == "facility" and activity.driver_id:
                raise ValidationError(self.env._("Facility-level activities are not charged to products and customers."))

    @api.constrains("macro_id", "cost_level", "driver_id")
    def _check_macro(self):
        for macro in self.macro_id:
            if len({(member.cost_level, member.driver_id.id) for member in macro.activity_ids}) > 1:
                raise ValidationError(self.env._("Only activities with the same level and the same driver can be grouped."))

    @api.constrains("driver_id", "cost_level", "level_confirmed")
    def _check_driver(self):
        for activity in self.filtered("driver_id"):
            driver = activity.driver_id
            if driver.measure_kind == "statistical":
                raise ValidationError(
                    self.env._(
                        "%(name)s: a statistical measure cannot allocate cost; use an allocation driver.",
                        name=activity.display_name,
                    )
                )
            # a facility activity of a version takes no driver at all: _check_dictionary says so
            if activity.model_id:
                if activity._cmc_level_differs() and not activity.level_confirmed:
                    raise ValidationError(activity._cmc_level_message())
                continue
            if activity.cost_level and driver.cmc_abc_level and activity.cost_level != driver.cmc_abc_level:
                raise ValidationError(
                    self.env._(
                        "%(name)s is a %(level)s-level activity: its driver must measure the same level.",
                        name=activity.display_name,
                        level=activity.cost_level,
                    )
                )

    # ---- CRUD ---------------------------------------------------------------

    def _cmc_copying(self):
        return self.env.context.get("cmc_abc_copy") is ABC_COPY

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(vals) for vals in vals_list]
        for vals in vals_list:
            # the process of an activity is its parent node
            if process := vals.pop("process_id", False):
                vals["parent_id"] = process
        activities = super().create(vals_list)
        if not self._cmc_copying():
            activities.model_id._cmc_check_editable()
            activities._cmc_log_attributes({})
        return activities

    def write(self, vals):
        if "process_id" in vals:
            vals = dict(vals)
            process = vals.pop("process_id")
            if process or ("parent_id" not in vals and all(a.node_type != "task" for a in self)):
                vals["parent_id"] = process
        if self._cmc_copying():
            return super().write(vals)
        # archiving stays possible on a version in use
        if vals.keys() != {"last_study_date"} and (vals.keys() != {"active"} or vals["active"]):
            self.model_id._cmc_check_editable()
        if "model_id" in vals:
            self._cmc_check_model_change(vals["model_id"])
        # a confirmation covers the pair it was given for
        stale = self.browse()
        if "level_confirmed" not in vals:
            stale = self.filtered(lambda a: a.level_confirmed and any(
                name in vals and vals[name] != (a[name].id if name == "driver_id" else a[name]) for name in ("driver_id", "cost_level")))
        if stale:
            super(CmcAbcActivity, stale).write({"level_confirmed": False})
        versioned = self.filtered("model_id")
        drivers = {a.id: a.driver_id for a in versioned} if "driver_id" in vals else {}
        values = {a.id: a.cmc_attribute_value_ids for a in versioned} if "cmc_attribute_value_ids" in vals else None
        judged = self.browse()
        if values is not None and not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            judged = versioned.filtered(lambda a: "open" in a.model_id.campaign_ids.mapped("state"))
        judgements = {a.id: a._cmc_judgements() for a in judged}
        res = super().write(vals)
        if any(a._cmc_judgements() != judgements[a.id] for a in judged):
            raise AccessError(self.env._("While a campaign is open, only the Controller writes the judgements of an activity directly."))
        if "model_id" in vals:
            self.model_id._cmc_check_editable()
            # why again: the record rule of the drafts must hold on the version the activity moves to
            self.check_access("write")
        for activity in versioned:
            if activity.id in drivers and drivers[activity.id] != activity.driver_id:
                activity.model_id._cmc_log("driver", self.env._(
                    "%(activity)s: driver changed: %(old)s → %(new)s", activity=activity.name,
                    old=self._cmc_driver_nature(drivers[activity.id]), new=self._cmc_driver_nature(activity.driver_id),
                ))
        if values is not None:
            versioned._cmc_log_attributes(values)
        return res

    def unlink(self):
        # why sudo: a confirmed run of anybody keeps its activities
        confirmed = ("run_id.cmc_confirmed", "=", True)
        ids = self.ids
        if (
            self.env["cmc.abc.activity.cost"].sudo().search_count([confirmed, ("activity_id", "in", ids)], limit=1)
            or self.env["cmc.abc.resource.line"].sudo().search_count([confirmed, ("activity_id", "in", ids)], limit=1)
            or self.env["cmc.abc.line"].sudo().search_count(
                [confirmed, "|", ("activity_id", "in", ids), ("target_activity_id", "in", ids)], limit=1)
        ):
            raise UserError(self.env._("Activity used in confirmed runs: you can only archive it."))
        self.model_id._cmc_check_editable()
        # the next version keeps reaching the older ones through the deleted link (DL-376)
        successors = self.with_context(active_test=False).search([("origin_id", "in", ids), ("id", "not in", ids)])
        for successor in successors:
            successor.with_context(cmc_abc_copy=ABC_COPY).origin_id = successor.origin_id.origin_id
        return super().unlink()

    def _cmc_check_model_change(self, model_id):
        moved = self.filtered(lambda a: a.model_id.id != model_id)
        if moved and (
            self.env["cmc.abc.resource.line"].sudo().search_count([("activity_id", "in", moved.ids)], limit=1)
            or self.env["cmc.abc.line"].sudo().search_count(
                ["|", ("activity_id", "in", moved.ids), ("target_activity_id", "in", moved.ids)], limit=1)
            or self.env["cmc.abc.capacity"].sudo().search_count([("activity_id", "in", moved.ids)], limit=1)
        ):
            raise UserError(self.env._("An activity used in runs cannot move to another model version."))

    def _cmc_driver_nature(self, driver):
        if not driver.measure_type:
            return self.env._("none")
        return dict(driver._fields["measure_type"]._description_selection(self.env))[driver.measure_type].lower()

    def _cmc_judgements(self):
        return self.cmc_attribute_value_ids.filtered(lambda v: v.attribute_id.code in JUDGEMENTS.values())

    def _cmc_log_attributes(self, before):
        """One history row per attribute of a versioned activity whose value differs from ``before`` {activity id: values}."""
        today = fields.Date.context_today(self)
        empty = self.env["cmc.attribute.value"]
        rows = []
        for activity in self.filtered("model_id"):
            old = {value.attribute_id.id: value.id for value in before.get(activity.id, empty)}
            new = {value.attribute_id.id: value.id for value in activity.cmc_attribute_value_ids}
            rows += [
                {"activity_id": activity.id, "attribute_id": attribute, "value_id": new.get(attribute, False),
                 "user_id": self.env.uid, "date": today}
                for attribute in {**old, **new} if old.get(attribute) != new.get(attribute)
            ]
        if rows:
            # why sudo: the history is written by the system, users only read it
            self.env["cmc.abc.attribute.log"].sudo().create(rows)


class CmcAbcRun(models.Model):
    _name = "cmc.abc.run"
    _inherit = ["cmc.run.mixin", "cmc.reclass.mixin"]
    _description = "ABC Costing Run"
    _check_company_auto = True

    name = fields.Char(
        required=True, default=lambda self: self.env._("ABC Run")
    )
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True,
        required=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    model_id = fields.Many2one(
        "cmc.abc.model", string="Model Version", index=True, check_company=True, ondelete="restrict",
        help="Empty: the run reads the activities and resources that belong to no version.",
    )
    date_from = fields.Date()
    date_to = fields.Date()
    # ---- inputs
    resource_line_ids = fields.One2many("cmc.abc.resource.line", "run_id", string="Resource Drivers")
    line_ids = fields.One2many("cmc.abc.line", "run_id", string="Network Edges")
    capacity_line_ids = fields.One2many("cmc.abc.capacity", "run_id", string="Practical Capacity")
    trace_direct = fields.Boolean(
        string="Trace Direct Costs",
        help="Costs stamped direct on a cost object go straight to it, bypassing the activities.",
    )
    output_measure_id = fields.Many2one(
        "cmc.cost.driver", string="Output Measure", check_company=True,
        domain="[('measure_kind', '=', 'statistical')]",
        help="Statistical measure of the output units of each cost object (unit cost = cost / units).",
    )
    defect_measure_id = fields.Many2one(
        "cmc.cost.driver", string="Defect Measure", check_company=True,
        domain="[('measure_kind', '=', 'statistical')]",
        help="Statistical measure of the defective units of each cost object (cost of poor quality = defects x unit cost).",
    )
    traditional_basis = fields.Selection(
        [("volume", "Volume driver"), ("rate", "Approved rates")], string="Compare With",
        help="Traditional costing to compare the ABC cost with.",
    )
    traditional_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Volume Driver", check_company=True,
        domain="[('measure_kind', '=', 'statistical')]",
    )
    traditional_version_id = fields.Many2one(
        "cmc.plan.version", string="Rate Version", check_company=True, domain="[('state', '=', 'done')]",
    )
    compute_burdens = fields.Boolean(
        help="Load idle capacity and business-sustaining cost on the objects as burdens (a view: the ABC cost is unchanged)."
    )
    rate_type = fields.Selection(
        [("practical", "Practical capacity"), ("budget", "Budget"), ("historical", "Historical")], required=True, default="practical",
        help="Rate of the activities with a capacity sheet.",
    )
    upper_levels = fields.Selection(
        [("keep", "Stay at their level"), ("descend", "Go down to the objects with cost-object drivers")],
        required=True, default="keep", help="Model version only: what a market or a customer passes to the objects below it.",
    )
    # ---- outputs
    result_ids = fields.One2many("cmc.abc.result", "run_id")
    activity_result_ids = fields.One2many("cmc.abc.activity.result", "run_id")
    activity_cost_ids = fields.One2many("cmc.abc.activity.cost", "run_id")
    performance_ids = fields.One2many("cmc.abc.activity.performance", "run_id")
    check_ids = fields.One2many("cmc.abc.check", "run_id", string="Checks")
    bill_line_ids = fields.One2many("cmc.abc.bill.line", "run_id")
    # DL-499: the company totals of the header, in figures or in words, are for the Direction and above
    spending_variance = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Reference spending minus actual cost: positive is favourable.")
    volume_variance = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Charged minus reference spending: positive is favourable.")
    segment_capacity_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Peak capacity held for customers or segments and not used.")
    rate_note = fields.Char(readonly=True, copy=False)  # a fixed sentence, no figure: the Responsible reads it on his activity costs
    recompute_summary = fields.Text(readonly=True, copy=False, string="Changes since the Previous Compute", groups="cmc_base.group_cmc_direction")
    cmc_last_figures = fields.Json(readonly=True, copy=False, groups="cmc_base.group_cmc_direction")
    cmc_input_delta = fields.Float(groups="cmc_base.group_cmc_direction")
    cmc_reclass_json = fields.Json(groups="cmc_base.group_cmc_direction")
    flow_ids = fields.One2many("cmc.abc.flow", "run_id")
    total_resource_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Resource pools and activity tags entering the model.")
    total_activity_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Sum of the stage-1 cost of the activities.")
    total_traced_cost = fields.Monetary(readonly=True, copy=False, groups="cmc_base.group_cmc_direction")
    total_object_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Cost that rests on the final cost objects.")
    unused_capacity_cost = fields.Monetary(readonly=True, copy=False, groups="cmc_base.group_cmc_direction")
    sustaining_cost = fields.Monetary(readonly=True, copy=False, groups="cmc_base.group_cmc_direction")
    copq_total = fields.Monetary(
        readonly=True, copy=False, string="Cost of Poor Quality", groups="cmc_base.group_cmc_direction",
        help="Defect units x ABC unit cost of the objects.")
    in_scope_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction", help="Cost base of the resource centers in the period.")
    unassigned_cost = fields.Monetary(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction",
        help="In-scope cost that no resource or direct trace picked up: reported, never charged.",
    )
    idle_burden_rate = fields.Float(readonly=True, copy=False, digits=(16, 4), groups="cmc_base.group_cmc_direction", aggregator=None)
    sustaining_burden_rate = fields.Float(readonly=True, copy=False, digits=(16, 4), groups="cmc_base.group_cmc_direction", aggregator=None)
    sustaining_object_id = fields.Many2one("cmc.cost.object", readonly=True, copy=False)
    compute_warning = fields.Text(
        readonly=True, copy=False, groups="cmc_base.group_cmc_direction",
        help="Warnings of the last Compute: costs or edges the model could not treat as the data suggests.",
    )
    unallocated_amount = fields.Monetary(
        compute="_compute_unallocated_amount",
        string="Unallocated Activity Cost",
        groups="cmc_base.group_cmc_direction",
        help="Cost tagged to activities the run has no driver line for. It is "
             "NOT part of the ABC cost of any object.",
    )

    _cmc_input_fields = (
        "company_id", "model_id", "date_from", "date_to", "line_ids", "resource_line_ids", "capacity_line_ids", "trace_direct",
        "output_measure_id", "defect_measure_id", "traditional_basis", "traditional_driver_id", "traditional_version_id", "compute_burdens",
        "rate_type", "upper_levels",
    )
    _cmc_result_fields = (
        "result_ids", "activity_result_ids", "activity_cost_ids", "flow_ids", "performance_ids", "check_ids", "bill_line_ids", "process_cost_ids",
        "branch_cost_ids")
    _cmc_output_fields = (
        "total_resource_cost", "total_activity_cost", "total_traced_cost", "total_object_cost", "unused_capacity_cost", "sustaining_cost",
        "copq_total", "in_scope_cost", "unassigned_cost", "idle_burden_rate", "sustaining_burden_rate", "sustaining_object_id", "compute_warning",
        "spending_variance", "volume_variance", "segment_capacity_cost", "rate_note", "recompute_summary", "cmc_last_figures",
    )

    @api.constrains("date_from", "date_to")
    def _check_whole_months(self):
        # costs are read at the exact date, facts and rates by month: a mid-month run would cover different spans (AD-127)
        for run in self.filtered(lambda r: r.date_from and r.date_to):
            if not is_whole_months(run.date_from, run.date_to):
                raise ValidationError(self.env._("%s: an ABC run covers whole months (from the 1st to the last day of a month).", run.display_name))

    @api.depends("activity_result_ids.amount", "activity_result_ids.unallocated")
    def _compute_unallocated_amount(self):
        for run in self:
            run.unallocated_amount = sum(
                run.activity_result_ids.filtered("unallocated").mapped("amount")
            )

    def _cmc_reset_values(self):
        values = super()._cmc_reset_values()
        # why: the next compute says what moved since this one
        values.pop("recompute_summary", None)
        values.pop("cmc_last_figures", None)
        return values

    # ---- prefill ----------------------------------------------------------

    def _cmc_fact_domain(self, extra=()):
        # facts are monthly buckets (AD-105): the first month starts before date_from
        return Domain([
            ("version_id", "=", False),
            ("company_id", "=", self.company_id.id),
            ("date", ">=", month_start(self.date_from)),
            ("date", "<=", self.date_to),
        ]) & Domain(list(extra))

    def _cmc_driver_activities(self):
        """The activities of the version whose cost follows an activity driver."""
        return self.env["cmc.abc.activity"].search([
            ("company_id", "in", [False] + self.company_id.ids), ("node_type", "=", "activity"), ("model_id", "=", self.model_id.id),
            ("is_sustaining", "=", False), ("driver_id.measure_kind", "=", "allocation"),
        ])

    def action_cmc_prefill_lines(self):
        """A->CO edges from the actual facts of the activity drivers (index drivers: sum weight x component)."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("Edges can only be prefilled on a draft run."))
        if not (self.date_from and self.date_to):
            raise UserError(self.env._("Set the period of the run to prefill its edges from the measure facts."))
        # why sudo: engine; feeders and facts of the run company are not the user's business
        Fact = self.env["cmc.measure.quantity"].sudo()
        Fact._cmc_refresh_feeders(self.date_from, self.date_to, company=self.company_id)
        activities = self._cmc_driver_activities()
        # Compute refreshes the edges read from the quantities and leaves those the user touched
        auto = self.env.context.get("cmc_prefill_auto")
        typed = self.line_ids.filtered(lambda ln: auto and not ln.prefilled).activity_id
        measured = self._cmc_prefill_activities(activities) - typed
        facts = self._cmc_edge_quantities(measured.driver_id)
        qty_step = qty_rounding(self.env)
        lines = []
        for activity in measured:
            driver = activity.driver_id._cmc_effective_driver()
            lines += [
                {"activity_id": activity.id, "cost_object_id": obj, "driver_id": driver.id, "driver_qty": qty, "prefilled": True}
                for obj, qty in facts[activity.driver_id.id].items() if float_compare(qty, 0.0, precision_rounding=qty_step) > 0
            ]
        if not lines and measured and not auto:
            raise UserError(self.env._(
                "There are no driver quantities of the activities for the period of this run: "
                "enter them in Cost Base > Driver Quantities, then prefill again. The current edges are unchanged."
            ))
        replaced = self.line_ids.filtered(lambda ln: ln.activity_id and ln.cost_object_id and (
            ln.prefilled and ln.activity_id not in typed if auto else ln.activity_id in activities))
        self.with_context(cmc_edges_from_facts=True).line_ids = [Command.delete(ln.id) for ln in replaced] + [Command.create(vals) for vals in lines]
        return True

    def _cmc_edge_quantities(self, drivers):
        """{driver id: {cost object id: actual quantity of the period}}, through the substitute of a wish-list driver."""
        effective = {driver.id: driver._cmc_effective_driver() for driver in drivers}
        used = self.env["cmc.cost.driver"].union(*effective.values())
        measured = used.filtered(lambda d: not d.cmc_component_ids) | used.cmc_component_ids.component_driver_id
        facts = defaultdict(dict)  # driver id -> {cost object id: quantity}
        # why sudo: engine; facts of the run company are not the user's business
        for driver, obj, qty in self.env["cmc.measure.quantity"].sudo()._read_group(
            self._cmc_fact_domain([("driver_id", "in", measured.ids), ("cost_object_id", "!=", False)]),
            ["driver_id", "cost_object_id"], ["quantity:sum"],
        ):
            facts[driver.id][obj.id] = qty
        quantities = defaultdict(dict)
        for driver_id, driver in effective.items():
            if not driver.cmc_component_ids:
                quantities[driver_id] = facts[driver.id]
                continue
            total = defaultdict(float)
            for comp in driver.cmc_component_ids:
                for obj, qty in facts[comp.component_driver_id.id].items():
                    total[obj] += comp.weight * qty
            quantities[driver_id] = total
        return quantities

    # ---- drill-back -------------------------------------------------------

    def _cmc_bill_of_activities(self, cost_object):
        """What a cost object consumed: [{kind trace|activity|object, activity, source_object, driver_qty, rate, amount}]."""
        self.ensure_one()
        rates = {cost.activity_id: cost.rate for cost in self.activity_cost_ids}
        return [
            {
                "kind": "trace" if flow.stage == "trace" else "activity" if flow.source_activity_id else "object",
                "activity": flow.source_activity_id,
                "source_object": flow.source_object_id,
                "driver_qty": flow.driver_qty,
                "rate": rates.get(flow.source_activity_id, flow.rate),
                "amount": flow.amount,
            }
            for flow in self.flow_ids.filtered(lambda f: f.target_object_id == cost_object and f.stage in ("trace", "object"))
        ]

    def _cmc_bill_of_costs(self, activity):
        """Where the cost of an activity comes from: [{kind resource|tag|activity, resource, cost_element, source_activity, ...}]."""
        self.ensure_one()
        return [
            {
                "kind": flow.stage,
                "resource": flow.source_resource_id,
                "cost_element": flow.cost_element_id,
                "source_activity": flow.source_activity_id,
                "amount": flow.amount,
                "fixed_amount": flow.fixed_amount,
                "variable_amount": flow.variable_amount,
            }
            for flow in self.flow_ids.filtered(lambda f: f.target_activity_id == activity and f.stage in ("resource", "tag", "activity"))
        ]

    def _cmc_process_costs(self):
        """{process id (False: no process): stage-1 cost of its activities}; the A->A reassignment is not counted twice."""
        self.ensure_one()
        costs = defaultdict(float)
        for row in self.activity_cost_ids:
            costs[row.process_id.id] += row.resource_cost
        return dict(costs)

    def _cmc_cost_by_level(self):
        """{hierarchy level (False: none): stage-1 cost}."""
        self.ensure_one()
        costs = defaultdict(float)
        for row in self.activity_cost_ids:
            costs[row.cost_level] += row.resource_cost
        return dict(costs)

    def _cmc_activity_cost_by_attribute(self, attribute):
        """{attribute value id (False: none): stage-1 cost of the activities carrying it}."""
        self.ensure_one()
        value_of = self._cmc_activity_values(attribute)
        costs = defaultdict(float)
        for row in self.activity_cost_ids:
            costs[value_of.get(row.activity_id.id, False)] += row.resource_cost
        return dict(costs)

    # ---- reclassified (transposed) report ---------------------------------

    @staticmethod
    def _cmc_column_key(product, cost_object):
        return "p%s" % product.id if product else "o%s" % cost_object.id

    def _cmc_reclass(self):
        """Transposed report. Reads ONLY data frozen at compute time: querying
        the analytic lines again here would mix live pools with stored results,
        so tagging a line after the run would print activity rows that do not
        sum to the subtotal."""
        self.ensure_one()
        if self.state != "done":
            return False
        res = self.result_ids
        key = self._cmc_column_key
        cols = [{"key": key(r.product_id, r.cost_object_id), "label": r.cost_object_id.display_name} for r in res]
        zero = {col["key"]: 0.0 for col in cols}
        by_activity = defaultdict(dict)
        totals = defaultdict(float)
        unallocated = []
        for ares in self.activity_result_ids:
            if ares.unallocated:
                unallocated.append(ares)
                continue
            col = key(ares.product_id, ares.cost_object_id)
            by_activity[ares.activity_id][col] = by_activity[ares.activity_id].get(col, 0.0) + ares.amount
            totals[ares.activity_id] += ares.amount
        rows = [
            {"label": activity.display_name, "kind": "plain", "values": dict(zero, **values), "total": totals[activity]}
            for activity, values in by_activity.items()
        ]
        for label, field in ((self.env._("Direct trace"), "traced_cost"), (self.env._("From other objects"), "object_cost"),
                             (self.env._("Peak capacity held"), "capacity_cost")):
            if any(res.mapped(field)):
                rows.append({
                    "label": label, "kind": "plain", "total": sum(res.mapped(field)),
                    "values": {key(r.product_id, r.cost_object_id): r[field] for r in res},
                })
        if any(res.mapped("forwarded_amount")):
            # the cost an object passes on is counted again by the receiver: the subtotal is what each object keeps (F10)
            rows.append({
                "label": self.env._("Passed on to other objects"), "kind": "subtract", "total": sum(res.mapped("forwarded_amount")),
                "values": {key(r.product_id, r.cost_object_id): r.forwarded_amount for r in res},
            })
        rows.append({"label": self.env._("Total ABC cost"), "kind": "subtotal",
                     "values": {key(r.product_id, r.cost_object_id): r.amount - r.forwarded_amount for r in res},
                     "total": sum(res.mapped("amount")) - sum(res.mapped("forwarded_amount"))})
        for ares in unallocated:
            rows.append({
                "label": self.env._(
                    "Unallocated · %(activity)s",
                    activity=ares.activity_id.display_name,
                ),
                "kind": "plain", "values": dict(zero), "total": ares.amount,
            })
        report = self._reclass_payload(self.env._("Cost per activity (ABC)"), cols, rows)
        if self.rate_note:
            report["subtitle"] = "%s · %s" % (report["subtitle"], self.rate_note)
        return report


class CmcAbcLine(models.Model):
    _name = "cmc.abc.line"
    _inherit = ["cmc.run.line.mixin"]
    _description = "ABC Network Edge (activity driver consumption)"
    _order = "run_id, id"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.abc.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    activity_id = fields.Many2one(
        "cmc.abc.activity", string="From Activity", check_company=True, index=True
    )
    source_object_id = fields.Many2one("cmc.cost.object", string="From Object", check_company=True, index=True)
    target_activity_id = fields.Many2one("cmc.abc.activity", string="To Activity", check_company=True)
    cost_object_id = fields.Many2one("cmc.cost.object", string="To Object", check_company=True, index=True)
    product_id = fields.Many2one(
        "product.product", string="Product", index=True, check_company=True,
        help="Shortcut for the cost object of a product (v1 input).",
    )
    driver_id = fields.Many2one("cmc.cost.driver", check_company=True)
    output_units = fields.Float(help="Units of output of the receiver; with the batch size gives the driver quantity.", aggregator=None)
    batch_size = fields.Float(aggregator=None)
    driver_qty = fields.Float(
        string="Driver Quantity", required=True, compute="_compute_driver_qty", store=True, readonly=False,
        help="Amount of the activity driver consumed by the receiver.", aggregator=None)
    prefilled = fields.Boolean(
        string="From Quantities", readonly=True, copy=False,
        help="Read from the driver quantities of the period: Compute reads it again until someone changes the edge.")

    _edge_uniq = models.UniqueIndex(
        "(run_id, COALESCE(activity_id, 0), COALESCE(source_object_id, 0),"
        " COALESCE(target_activity_id, 0), COALESCE(cost_object_id, 0))",
        "An edge of the network is entered once per run.",
    )
    _qty_positive = models.Constraint(
        "CHECK(driver_qty > 0)",
        "Driver quantity must be greater than zero.",
    )

    @api.depends("output_units", "batch_size")
    def _compute_driver_qty(self):
        for line in self:
            if line.output_units and line.batch_size > 0:
                line.driver_qty = _batches(line.output_units, line.batch_size)
            else:
                line.driver_qty = line.driver_qty

    @api.constrains("run_id", "activity_id", "target_activity_id")
    def _check_version(self):
        self.run_id._cmc_check_version()

    @api.constrains("activity_id", "source_object_id", "target_activity_id", "cost_object_id")
    def _check_edge(self):
        for line in self:
            if bool(line.activity_id) + bool(line.source_object_id) != 1 or bool(line.target_activity_id) + bool(line.cost_object_id) != 1:
                raise ValidationError(
                    self.env._("An edge goes from exactly one activity or object to exactly one activity or object.")
                )

    def _cmc_complete_vals(self, vals_list):
        """vals with the cost object of their product (v1 lines name a product, the network speaks cost objects)
        and the batch count: a stored compute is not yet there for the NOT NULL insert."""
        vals_list = [dict(vals) for vals in vals_list]
        for vals in vals_list:
            if "driver_qty" not in vals and vals.get("output_units") and vals.get("batch_size", 0) > 0:
                vals["driver_qty"] = _batches(vals["output_units"], vals["batch_size"])
        pending = [vals for vals in vals_list if vals.get("product_id") and not vals.get("cost_object_id")]
        if pending:
            # why sudo: the run is read only to know its company
            runs = self.env["cmc.abc.run"].sudo().browse({vals["run_id"] for vals in pending if vals.get("run_id")})
            company_of = {run.id: run.company_id for run in runs}
            by_company = defaultdict(list)
            for vals in pending:
                by_company[company_of.get(vals.get("run_id"), self.env.company)].append(vals)
            for company, group in by_company.items():
                products = self.env["product.product"].browse([vals["product_id"] for vals in group])
                for vals, obj in zip(group, self.env["cmc.cost.object"]._cmc_ensure_objects(products, company=company)):
                    vals["cost_object_id"] = obj.id
        return vals_list

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(self._cmc_complete_vals(vals_list))
        lines.filtered(lambda ln: not ln.prefilled)._cmc_take_over()
        return lines

    def _cmc_take_over(self):
        """An edge added, changed or deleted by hand: the others of its sender are the user's choice too, Compute leaves them."""
        senders = {(line.run_id, line.activity_id, line.source_object_id) for line in self}
        self.run_id.line_ids.filtered(
            lambda ln: ln.prefilled and (ln.run_id, ln.activity_id, ln.source_object_id) in senders).prefilled = False

    def write(self, vals):
        if TYPED_EDGE_FIELDS & set(vals):
            self._cmc_take_over()
            vals = {**vals, "prefilled": False}
        if vals.get("product_id") and "cost_object_id" not in vals:
            for company, lines in self.grouped(lambda ln: ln.run_id.company_id).items():
                product = self.env["product.product"].browse(vals["product_id"])
                obj = self.env["cmc.cost.object"]._cmc_ensure_objects(product, company=company)
                super(CmcAbcLine, lines).write({**vals, "cost_object_id": obj.id})
            return True
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get("cmc_edges_from_facts"):
            self.filtered("prefilled")._cmc_take_over()
        return super().unlink()


class CmcAbcResult(models.Model):
    _name = "cmc.abc.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Result (cost per object)"
    _order = "cost_object_id, id"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.abc.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    cost_object_id = fields.Many2one("cmc.cost.object", index=True, check_company=True)
    product_id = fields.Many2one("product.product", index=True, check_company=True)
    traced_cost = fields.Monetary(help="Direct costs stamped on the object.")
    activity_cost = fields.Monetary(help="Activities consumed: driver quantity x rate.")
    object_cost = fields.Monetary(help="Cost forwarded by other objects (customers from products, channels from customers).")
    amount = fields.Monetary(string="ABC Cost", help="Traced + activity + object cost.")
    forwarded_amount = fields.Monetary(help="Part of the cost passed on to other objects.")
    fixed_amount = fields.Monetary()
    variable_amount = fields.Monetary()
    quantity = fields.Float(help="Output units of the period (output measure).", aggregator=None)
    unit_cost = fields.Monetary(currency_field="currency_id", help="ABC cost per output unit.", aggregator=None)
    traditional_cost = fields.Monetary()
    distortion_percent = fields.Float(digits=(16, 2), help="(ABC - traditional) / traditional x 100.", aggregator=None)
    costing_flag = fields.Selection(
        [("over", "Over-costed"), ("under", "Under-costed"), ("aligned", "Aligned")],
        help="What the traditional costing does to the object compared with ABC.",
    )
    idle_burden = fields.Monetary()
    sustaining_burden = fields.Monetary()
    full_cost = fields.Monetary(help="ABC cost + idle capacity and business-sustaining burdens.")
    capacity_cost = fields.Monetary(help="Peak capacity held for this customer or segment and not used, included in the ABC cost.")
    rate_note = fields.Char(related="run_id.rate_note")
    nva_cost = fields.Monetary(string="NVA Cost", help="Part of the activity cost charged by non-value-added activities (waste).")
    defect_qty = fields.Float(help="Defective units of the period (defect measure).", aggregator=None)
    copq_amount = fields.Monetary(string="Cost of Poor Quality", help="Defect units x ABC unit cost.")


class CmcAbcActivityResult(models.Model):
    _name = "cmc.abc.activity.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Activity Pool Snapshot"
    _order = "activity_id, product_id"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.abc.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    activity_id = fields.Many2one("cmc.abc.activity", required=True, index=True)
    # restrict: deleting a product must not blank a computed result
    product_id = fields.Many2one("product.product", index=True, check_company=True, ondelete="restrict")
    cost_object_id = fields.Many2one("cmc.cost.object", index=True, check_company=True)
    driver_qty = fields.Float(string="Driver Quantity", aggregator=None)
    pool_amount = fields.Monetary(
        string="Activity Pool", help="Whole cost pool of the activity, as frozen "
                                     "when the run was computed."
    )
    amount = fields.Monetary(string="Allocated Cost")
    unallocated = fields.Boolean(
        help="Set when the activity carries cost but the run has no driver line "
             "for it: the pool could not be allocated to any cost object."
    )
