from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_date, formatLang

from odoo.addons.cmc_base.models.cmc_utils import month_start

ASSIGNMENT_MODES = [("traced", "Traced"), ("allocated", "Allocated")]
# the flows an activity is made of (its bill of costs)
BILL_STAGES = ("resource", "tag", "activity")


class CmcAbcResource(models.Model):
    _name = "cmc.abc.resource"
    _description = "ABC Resource"
    _order = "code, id"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", required=True, check_company=True, index=True)
    cost_element_ids = fields.Many2many(
        "cmc.cost.element", "cmc_abc_resource_element_rel", "resource_id", "element_id", string="Cost Elements",
        check_company=True, help="Empty: every cost element of the center.",
    )
    driver_basis = fields.Selection(
        [("percent", "Percent (survey)"), ("quantity", "Quantity (measured usage)"), ("timesheet", "Timesheet hours"),
         ("allocation", "Declared allocation")],
        required=True, default="percent", string="Driver Basis",
    )
    cost_type = fields.Selection(
        [("effort", "Effort (people)"), ("non_effort", "Non-effort (space, machines, goods)"), ("superfringe", "Superfringe")],
        required=True, default="effort",
    )
    headcount = fields.Float(help="People or units of the group; superfringe is charged to the groups in proportion.")
    origin_ids = fields.One2many("cmc.abc.resource.origin", "resource_id", string="Further Origins", copy=True)
    paid_hours_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Paid Hours", check_company=True,
        help="Measure whose actual quantities on the center are the paid hours of the period.",
    )
    period_cost = fields.Monetary(compute="_compute_period_cost", help="Ledger cost of the origin over the validity of the model version.")
    currency_id = fields.Many2one(related="company_id.currency_id")
    resource_warning = fields.Text(compute="_compute_resource_warning")
    cmc_readonly = fields.Boolean(compute="_compute_cmc_readonly")
    driver_id = fields.Many2one("cmc.cost.driver", string="Unit", check_company=True)

    model_id = fields.Many2one("cmc.abc.model", string="Model Version", index=True, check_company=True, ondelete="cascade")

    _code_free_uniq = models.UniqueIndex("(code, company_id) WHERE model_id IS NULL", "Resource code must be unique per company.")
    _code_version_uniq = models.UniqueIndex("(model_id, code) WHERE model_id IS NOT NULL", "The resource code must be unique in the model version.")

    @api.depends("center_id", "cost_element_ids", "origin_ids.center_id", "origin_ids.cost_element_ids", "model_id.date_from", "model_id.date_to")
    def _compute_period_cost(self):
        for (date_from, date_to), resources in self.grouped(lambda r: (r.model_id.date_from, r.model_id.date_to)).items():
            cost = resources._cmc_period_cost(date_from, date_to) if date_from else {}
            for resource in resources:
                resource.period_cost = cost.get(resource.id, 0.0)

    @api.depends("model_id.state")
    @api.depends_context("uid")
    def _compute_cmc_readonly(self):
        manager = self.env.user.has_group("cmc_base.group_cmc_manager")
        for resource in self:
            state = resource.model_id.state
            resource.cmc_readonly = state == "archived" if manager else bool(resource._origin) and state != "draft"

    @api.depends("model_id", "cost_type", "driver_basis", "center_id")
    def _compute_resource_warning(self):
        allocated = self.filtered(lambda r: r.model_id and r.driver_basis == "allocation")
        measured = defaultdict(list)  # (center id, company id) -> days of a traced resource measure
        if allocated:
            for center, company, day in self.env["cmc.measure.quantity"]._read_group([
                ("center_id", "in", allocated.center_id.ids), ("version_id", "=", False),
                ("driver_id.assignment", "=", "traced"), ("driver_id.use_resource_driver", "=", True),
            ], ["center_id", "company_id", "date:day"]):
                measured[(center.id, company.id)].append(fields.Date.to_date(day))
        for resource in self:
            advice = []
            if resource.model_id and resource.cost_type == "non_effort" and resource.driver_basis == "percent":
                advice.append(self.env._("Space does not follow people's time: use a measure (m², machine hours)."))
            if resource in allocated and any(
                month_start(resource.model_id.date_from) <= day <= resource.model_id.date_to
                for day in measured[(resource.center_id.id, resource.company_id.id)]
            ):
                advice.append(self.env._("A direct measure exists for this resource: prefer it to the allocation."))
            resource.resource_warning = "\n".join(advice) or False

    def _cmc_coverage(self):
        """{center id: {resource id: cost element ids, None = every element}} of the main and further origins."""
        cover = defaultdict(dict)
        for resource in self:
            for origin in (resource, *resource.origin_ids):
                if not origin.center_id:  # a form still being filled in
                    continue
                found = cover[origin.center_id._origin.id]
                elements = set(origin.cost_element_ids.ids)
                previous = found.get(resource.id, set())
                found[resource.id] = previous | elements if elements and previous is not None else None
        return cover

    def _cmc_period_cost(self, date_from, date_to):
        """{resource id: cost of its origins in the ledger between the two dates}."""
        # why sudo: the same cost the engine reads, whatever the user's share of the ledger
        Line = self.env["account.analytic.line"].sudo()
        result = dict.fromkeys(self.ids, 0.0)
        for versioned, resources in self.grouped(lambda r: bool(r.model_id)).items():
            base = Domain(Line._cmc_cost_base_domain()) & Domain([
                ("company_id", "in", resources.company_id.ids), ("date", ">=", date_from), ("date", "<=", date_to),
                ("cmc_activity_id", "=", False),
            ])
            if versioned:
                base &= ~Line._cmc_hour_domain()
            coverage = {resource: resource._cmc_coverage() for resource in resources}
            centers = self.env["account.analytic.account"].sudo().browse({center for cover in coverage.values() for center in cover})
            cost = defaultdict(list)  # (center id, company id) -> [(element id, cost)]
            for plan, plan_centers in centers.grouped("plan_id").items():
                col = plan._column_name()
                scope = base & Domain(col, "in", plan_centers.ids) & Line._cmc_first_center_domain(col)
                for center, element, company, amount in Line._cmc_cost_read_group(scope, [col, "cmc_cost_element_id", "company_id"]):
                    cost[(center.id, company.id)].append((element.id, amount))
            for resource, cover in coverage.items():
                result[resource.id] = sum(
                    amount
                    for center, by_resource in cover.items()
                    for element, amount in cost[(center, resource.company_id.id)]
                    if by_resource[resource.id] is None or element in by_resource[resource.id]
                )
        return result

    @api.constrains("model_id", "company_id")
    def _check_version_company(self):
        for resource in self:
            if resource.model_id and resource.company_id != resource.model_id.company_id:
                raise ValidationError(self.env._("%s: a resource belongs to the company of its model version.", resource.display_name))

    @api.constrains("model_id", "driver_basis", "driver_id")
    def _check_measure(self):
        for resource in self:
            if resource.model_id and resource.driver_basis in ("quantity", "allocation") and not resource.driver_id:
                raise ValidationError(self.env._("%s: a direct measure or an allocation needs its unit.", resource.display_name))

    @api.model_create_multi
    def create(self, vals_list):
        resources = super().create(vals_list)
        resources.model_id._cmc_check_editable()
        return resources

    def write(self, vals):
        # a study date enters no figure
        if vals.keys() != {"last_study_date"}:
            self.model_id._cmc_check_editable()
        # why sudo: a run of anybody keeps its resources, whatever the user's rules show
        if "model_id" in vals and self.filtered(lambda r: r.model_id.id != vals["model_id"]) and self.env[
            "cmc.abc.resource.line"
        ].sudo().search_count([("resource_id", "in", self.ids)], limit=1):
            raise UserError(self.env._("A resource used in runs cannot move to another model version."))
        res = super().write(vals)
        if "model_id" in vals:
            self.model_id._cmc_check_editable()
            # why again: the record rule of the drafts must hold on the version the resource moves to
            self.check_access("write")
        return res

    def unlink(self):
        self.model_id._cmc_check_editable()
        return super().unlink()

    def _cmc_ledger_elements(self, centers):
        """{center id: cost element ids that have cost on it}: what 'every element' means today."""
        elements = defaultdict(set)
        # why sudo: the overlap rule must see the whole ledger, not the user's share of it
        Line = self.env["account.analytic.line"].sudo()
        for plan, accounts in centers.sudo().grouped("plan_id").items():
            col = plan._column_name()
            domain = Domain([(col, "in", accounts.ids), ("cmc_excluded", "=", False)]) & Line._cmc_first_center_domain(col)
            for center, element in Line._read_group(domain, [col, "cmc_cost_element_id"]):
                elements[center.id].add(element.id)
        return elements

    @api.constrains("center_id", "cost_element_ids", "origin_ids", "active", "company_id", "model_id")
    def _check_no_overlap(self):
        """One cost, one resource: two active resources of a center sharing an element would count it twice."""
        active = self.filtered("active")
        peers = self.search([
            ("active", "=", True), ("company_id", "in", active.company_id.ids), ("model_id", "in", [*active.model_id.ids, False]),
        ])
        coverage = {resource: resource._cmc_coverage() for resource in peers | active}
        ledger = self._cmc_ledger_elements(
            self.env["account.analytic.account"].browse({center for resource in active for center in coverage[resource]}))

        for resource in active:
            for peer in peers - resource:
                if (peer.company_id, peer.model_id) != (resource.company_id, resource.model_id):
                    continue
                for center in coverage[resource].keys() & coverage[peer].keys():
                    mine, theirs = coverage[resource][center][resource.id], coverage[peer][center][peer.id]
                    if not (mine is None and theirs is None) and not (
                        (ledger[center] if mine is None else mine) & (ledger[center] if theirs is None else theirs)
                    ):
                        continue
                    if resource.model_id:
                        raise ValidationError(self.env._(
                            "The cost element/the center is already in another resource: the cost would be counted twice."))
                    raise ValidationError(
                        self.env._(
                            "Resources %(a)s and %(b)s both cover cost of %(center)s: the same cost would be counted twice.",
                            a=resource.name, b=peer.name, center=self.env["account.analytic.account"].browse(center).display_name,
                        )
                    )


class CmcAbcResourceOrigin(models.Model):
    _name = "cmc.abc.resource.origin"
    _description = "ABC Resource Further Origin"
    _check_company_auto = True

    resource_id = fields.Many2one("cmc.abc.resource", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="resource_id.company_id", store=True, index=True)
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", required=True, check_company=True)
    cost_element_ids = fields.Many2many(
        "cmc.cost.element", "cmc_abc_resource_origin_element_rel", "origin_id", "element_id", string="Cost Elements",
        check_company=True, help="Empty: every cost element of the center.",
    )

    @api.constrains("resource_id", "center_id", "cost_element_ids")
    def _check_no_overlap(self):
        self.resource_id._check_no_overlap()

    @api.model_create_multi
    def create(self, vals_list):
        origins = super().create(vals_list)
        origins.resource_id.model_id._cmc_check_editable()
        return origins

    def write(self, vals):
        self.resource_id.model_id._cmc_check_editable()
        res = super().write(vals)
        self.resource_id.model_id._cmc_check_editable()
        if "resource_id" in vals:
            self.check_access("write")
        return res

    def unlink(self):
        self.resource_id.model_id._cmc_check_editable()
        return super().unlink()


class CmcAbcResourceLine(models.Model):
    _name = "cmc.abc.resource.line"
    _inherit = ["cmc.run.line.mixin"]
    _description = "ABC Resource Driver (resource -> activity)"
    _order = "run_id, resource_id, id"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    resource_id = fields.Many2one("cmc.abc.resource", required=True, check_company=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, check_company=True, index=True)
    percent = fields.Float(help="Share of the resource used by the activity (percent-basis resources).", aggregator=None)
    quantity = fields.Float(help="Measured usage of the resource by the activity (quantity-basis resources).", aggregator=None)
    assignment_mode = fields.Selection(
        ASSIGNMENT_MODES, compute="_compute_assignment_mode", store=True, readonly=False, precompute=True,
        help="Traced: a measure of the use. Allocated: a conventional share, which does not fall if the activity goes.",
    )

    _weight_positive = models.Constraint(
        "CHECK(percent >= 0 AND quantity >= 0)", "Resource drivers cannot be negative."
    )

    # why resource only: a later change of the resource must not rewrite the lines of past runs
    @api.depends("resource_id")
    def _compute_assignment_mode(self):
        for line in self:
            line.assignment_mode = self.env["cmc.abc.run"]._cmc_assignment_mode(line.resource_id) if line.resource_id else False

    @api.constrains("run_id", "resource_id", "activity_id")
    def _check_version(self):
        self.run_id._cmc_check_version()

    @api.constrains("activity_id")
    def _check_activity_node(self):
        if any(line.activity_id.node_type != "activity" for line in self):
            raise ValidationError(self.env._("Resources are assigned to activities: a process or a task carries no cost."))


class CmcAbcCapacity(models.Model):
    _name = "cmc.abc.capacity"
    _inherit = ["cmc.run.line.mixin"]
    _description = "ABC Practical Capacity"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, check_company=True)
    practical_capacity = fields.Float(required=True, help="Driver units the activity can supply in the period.", aggregator=None)

    _activity_uniq = models.Constraint(
        "UNIQUE(run_id, activity_id)", "An activity has one practical capacity per run."
    )
    _capacity_positive = models.Constraint(
        "CHECK(practical_capacity > 0)", "Practical capacity must be greater than zero."
    )

    @api.constrains("run_id", "activity_id")
    def _check_version(self):
        self.run_id._cmc_check_version()


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="Activity Account", index="btree_not_null", check_company=True,
        help="Entry of an analytic plan of activities: a line that carries it is charged to this activity.",
    )

    @api.constrains("analytic_account_id", "model_id")
    def _check_analytic_account(self):
        marked = self.filtered("analytic_account_id")
        if not marked:
            return
        counts = {
            (account.id, model.id, company.id): count for account, model, company, count in self._read_group(
                [("analytic_account_id", "in", marked.analytic_account_id.ids)], ["analytic_account_id", "model_id", "company_id"], ["__count"])
        }
        for activity in marked:
            if counts.get((activity.analytic_account_id.id, activity.model_id.id, activity.company_id.id), 0) > 1:
                raise ValidationError(self.env._(
                    "%s: this account already marks another activity of the version.", activity.display_name))


class CmcAbcActivityCost(models.Model):
    _inherit = "cmc.abc.activity.cost"

    def action_cmc_bill_of_costs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Bill of Costs: %s", self.activity_id.display_name),
            "res_model": "cmc.abc.flow", "view_mode": "list,pivot",
            "views": [(self.env.ref("cmc_abc.view_cmc_abc_flow_list_bill").id, "list"), (False, "pivot")],
            "domain": [("run_id", "=", self.run_id.id), ("target_activity_id", "=", self.activity_id.id), ("stage", "in", BILL_STAGES)],
        }


class CmcAbcFlow(models.Model):
    _inherit = "cmc.abc.flow"

    stage = fields.Selection(
        selection_add=[("unassigned", "Not assigned"), ("unclassified", "Hours to classify")],
        ondelete={"unassigned": "cascade", "unclassified": "cascade"},
    )
    assignment_mode = fields.Selection(ASSIGNMENT_MODES)
    source_note = fields.Char(string="Source")
    group_resource_id = fields.Many2one("cmc.abc.resource", string="Through Group", help="Group of people a superfringe went through.")
    bill_share = fields.Float(string="Share (%)", compute="_compute_bill_share", digits=(16, 2), aggregator=None)

    @api.depends("run_id", "target_activity_id", "amount")
    def _compute_bill_share(self):
        totals = {
            (run.id, activity.id): total for run, activity, total in self._read_group(
                [("run_id", "in", self.run_id.ids), ("target_activity_id", "in", self.target_activity_id.ids), ("stage", "in", BILL_STAGES)],
                ["run_id", "target_activity_id"], ["amount:sum"])
        }
        for flow in self:
            total = totals.get((flow.run_id.id, flow.target_activity_id.id))
            flow.bill_share = flow.amount / total * 100.0 if total and flow.stage in BILL_STAGES else 0.0

    def action_cmc_open_lines(self):
        """The ledger lines behind a pool row."""
        self.ensure_one()
        run = self.run_id
        # why sudo: the engine read the ledger whole; the action below opens it under the user's own rules
        Line = self.env["account.analytic.line"].sudo()
        base, stamped = run._cmc_ledger_domains()
        col = self.center_id.sudo().plan_id._column_name()
        domain = base & Domain(col, "=", self.center_id.id) & Line._cmc_first_center_domain(col)
        domain &= Domain("cmc_cost_element_id", "=", self.cost_element_id.id)
        if self.stage == "tag":
            domain &= Domain("cmc_activity_id", "!=", False)
        else:
            domain &= Domain("cmc_activity_id", "=", False) & ~stamped
        if run.model_id:
            domain &= ~Line._cmc_hour_domain()
        title = self.env._("Ledger lines")
        return Line.with_env(self.env)._cmc_open_lines_action(title, [("id", "in", Line.search(domain).ids)])


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    survey_step_pct = fields.Float(string="Survey Step (%)", default=5.0, aggregator=None)
    survey_max_pct = fields.Float(string="Maximum Share per Activity (%)", default=80.0, help="A share at this value or more is refused.", aggregator=None)
    coverage_min_pct = fields.Float(
        string="Minimum Timesheet Coverage (%)", default=90.0, help="Below it the hours not recorded stay not assigned.", aggregator=None)

    cmc_readonly = fields.Boolean(compute="_compute_cmc_readonly")

    @api.depends("state")
    @api.depends_context("uid")
    def _compute_cmc_readonly(self):
        manager = self.env.user.has_group("cmc_base.group_cmc_manager")
        for model in self:
            model.cmc_readonly = model.state == "archived" or (model.state != "draft" and not manager)

    def copy(self, default=None):
        self._cmc_check_controller()
        return super().copy(default)

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        target.write({name: self[name] for name in ("survey_step_pct", "survey_max_pct", "coverage_min_pct")})


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    survey_ids = fields.Many2many("cmc.abc.survey", string="Time Surveys Read", readonly=True, copy=False)
    matrix_gap_cost = fields.Monetary(
        string="Resource Matrix Gap", readonly=True, copy=False, groups="cmc_base.group_cmc_direction",
        help="Cost left out (positive) or counted over (negative) by resource lines that do not add up to 100%.",
    )

    _cmc_output_fields = ("survey_ids", "matrix_gap_cost")

    @api.model
    def _cmc_assignment_mode(self, resource):
        """``resource``: a record or its read() values."""
        return "allocated" if resource["driver_basis"] == "allocation" or resource["cost_type"] == "superfringe" else "traced"

    def _cmc_checks(self):
        checks = super()._cmc_checks()
        if self.model_id:
            expected = self.total_resource_cost + self.unassigned_cost
            checks.append({
                "code": "resources", "label": self.env._("Resources = activity pools + not assigned"),
                "expected": expected, "actual": expected - self.matrix_gap_cost, "difference": -self.matrix_gap_cost,
                "status": "error" if self.matrix_gap_cost else "ok",
            })
            checks += self._cmc_coverage_check()
        return checks

    def _cmc_coverage_check(self):
        """The cost of the centers no resource of the version takes: amber, a center may stay out on purpose."""
        # why sudo: the same cost the engine reads, whatever the user's share of the ledger
        Line = self.env["account.analytic.line"].sudo()
        base, stamped = self._cmc_ledger_domains()
        cover = (self.resource_line_ids.resource_id | self.model_id.resource_ids)._cmc_coverage()
        rows = Line._cmc_cost_by_center(
            base & ~Line._cmc_hour_domain() & ~stamped & Line._cmc_center_domain() & Domain("cmc_activity_id", "=", False), ["cmc_center_id"])
        outside = [(center, cost) for center, cost in rows if center.id not in cover and not self.currency_id.is_zero(cost)]
        if not outside:
            return []
        missing = self.currency_id.round(sum(cost for _center, cost in outside))
        return [{
            "code": "coverage", "label": self.env._("Cost centers taken by the model"), "status": "warning",
            "expected": self.in_scope_cost + missing, "actual": self.in_scope_cost, "difference": missing,
            "message": self.env._("Centers with costs and no resource in the model: %s.", ", ".join(center.name for center, _cost in outside)),
        }]

    def _cmc_driver_shares(self, resources):
        """(shares, quantities, notes, warnings) of the resources the run has no lines for: time survey or recorded hours.

        shares / quantities: {resource id: {(stage, activity id): weight / hours}}."""
        shares, quantities, notes, warnings = {}, {}, {}, []
        period = self.env._(
            "%(date_from)s - %(date_to)s", date_from=format_date(self.env, self.date_from), date_to=format_date(self.env, self.date_to),
        )
        surveys = self.env["cmc.abc.survey"]
        percent = resources.filtered(lambda r: r.driver_basis == "percent")
        if percent and self.date_from and self.date_to:
            for survey in surveys.search([
                ("resource_id", "in", percent.ids), ("model_id", "=", self.model_id.id), ("state", "in", ("filled", "approved")),
                ("date_from", "<=", self.date_from), ("date_to", ">=", self.date_to),
            ], order="date_from desc, id desc"):
                res_id = survey.resource_id.id
                if res_id in shares:
                    continue
                surveys |= survey
                shares[res_id] = {("resource", line.activity_id.id): line.percent for line in survey.line_ids if line.percent}
                notes[res_id] = self.env._("Time survey %s", period)
        self.survey_ids = surveys
        timed = resources.filtered(lambda r: r.driver_basis == "timesheet")
        if not timed:
            return shares, quantities, notes, warnings
        hours, _lines = self._cmc_group_hours(timed.center_id)
        paid = {}
        if timed.paid_hours_driver_id and self.date_from and self.date_to:
            # why sudo: facts of the run company are engine input, whoever presses Compute
            paid = {
                (driver.id, center.id): quantity for driver, center, quantity in self.env["cmc.measure.quantity"].sudo()._read_group(
                    self._cmc_fact_domain([("driver_id", "in", timed.paid_hours_driver_id.ids), ("center_id", "in", timed.center_id.ids)]),
                    ["driver_id", "center_id"], ["quantity:sum"])
            }
        for resource in timed:
            found = hours.get(resource.center_id.id, {})
            recorded = sum(found.values())
            if recorded <= 0:
                continue
            weights = {("resource", act_id) if act_id else ("unclassified", False): qty for act_id, qty in found.items()}
            expected = paid.get((resource.paid_hours_driver_id.id, resource.center_id.id), 0.0)
            coverage = recorded / expected * 100.0 if expected > 0 else 100.0
            if coverage < self.model_id.coverage_min_pct:
                weights[("unassigned", False)] = expected - recorded
                warnings.append(self.env._(
                    "The recorded hours cover %(coverage)s%% of the paid hours: the part not recorded stays to be assigned.",
                    coverage=formatLang(self.env, coverage, digits=1),
                ))
            shares[resource.id] = quantities[resource.id] = weights
            notes[resource.id] = self.env._("Timesheet %s", period)
        return shares, quantities, notes, warnings

    def _cmc_group_hours(self, centers):
        """({center id: {activity id of the version, False = none: hours}}, unclassified lines) of the period."""
        # why sudo: the hours of every employee are engine input; only totals per group leave this method
        Line = self.env["account.analytic.line"].sudo()
        domain = Domain("company_id", "=", self.company_id.id) & Domain("cmc_excluded", "=", False) & Line._cmc_hour_domain()
        if self.date_from:
            domain &= Domain("date", ">=", self.date_from)
        if self.date_to:
            domain &= Domain("date", "<=", self.date_to)
        lines = Line.search(domain & Line._cmc_group_center_domain(centers))
        center_of = lines._cmc_group_center()
        hour = self.env.ref("uom.product_uom_hour")
        target_of = self._cmc_tag_targets(list(lines.cmc_activity_id))
        hours = defaultdict(lambda: defaultdict(float))
        unclassified = []
        for line in lines:
            center = center_of[line.id]
            if center not in centers:
                continue
            activity = target_of.get(line.cmc_activity_id.id, False)
            hours[center.id][activity] += line.unit_amount * line.product_uom_id.factor / hour.factor
            if not activity:
                unclassified.append(line.id)
        return hours, Line.browse(unclassified)

    def action_cmc_unclassified_hours(self):
        self.ensure_one()
        timed = self.model_id.resource_ids.filtered(lambda r: r.driver_basis == "timesheet")
        _hours, lines = self._cmc_group_hours(timed.center_id)
        title = self.env._("Hours to classify")
        action = self.env["account.analytic.line"]._cmc_open_lines_action(title, [("id", "in", lines.ids)])
        action["views"][0] = (self.env.ref("cmc_abc.view_cmc_abc_hours_list").id, "list")
        action["help"] = Markup("<p>%s</p>") % self.env._("All the hours of the groups of this version have an activity: nothing to classify.")
        return action

    def _cmc_bill_of_costs(self, activity):
        rows = super()._cmc_bill_of_costs(activity)
        total = sum(row["amount"] for row in rows)
        for row in rows:
            row["share"] = round(row["amount"] / total * 100.0, 2) if total else 0.0
        return rows
