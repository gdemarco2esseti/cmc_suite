from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import float_compare, float_round, format_date, formatLang

from odoo.addons.cmc_base.models.cmc_quality_check import month_label
from odoo.addons.cmc_base.models.cmc_utils import month_range, month_start, qty_rounding, spread

from .cmc_abc_extend import ABC_COPY

PEAK_FIELDS = ("peak_qty", "peak_object_ids")
CAM_REASONS = {
    "productive": (),
    "non_productive": ("waiting", "setup", "maintenance", "scrap", "testing", "training"),
    "idle": ("policy", "not_marketable", "marketable"),
}


class CmcAbcCapacitySheet(models.Model):
    _name = "cmc.abc.capacity.sheet"
    _description = "ABC Capacity Sheet"
    _order = "model_id, activity_id, resource_id, id"
    _check_company_auto = True

    model_id = fields.Many2one(
        "cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="model_id.company_id", store=True, precompute=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    activity_id = fields.Many2one("cmc.abc.activity", ondelete="cascade", index=True, check_company=True)
    resource_id = fields.Many2one("cmc.abc.resource", ondelete="cascade", index=True, check_company=True)
    period_months = fields.Integer(string="Months Covered", default=1, required=True, help="Quantities and spending of the sheet cover these months.")
    capacity_theoretical = fields.Float(string="Theoretical Capacity", aggregator=None)
    practical_method = fields.Selection(
        [("percent", "Percent of theoretical"), ("peak", "Peak month"), ("manual", "Manual value")], required=True, default="percent",
    )
    practical_percent = fields.Float(
        string="Practical (%)", compute="_compute_practical_percent", store=True, readonly=False, precompute=True, copy=True, aggregator=None)
    capacity_practical = fields.Float(
        string="Practical Capacity", compute="_compute_capacity_practical", store=True, readonly=False, precompute=True, copy=True, aggregator=None)
    manual_reason = fields.Char(string="Reason of the Manual Value")
    practical_peak_month = fields.Date(compute="_compute_capacity_practical", store=True, precompute=True, string="Peak Month")
    practical_peak_warning = fields.Char(compute="_compute_practical_peak_warning")
    capacity_normal = fields.Float(string="Normal Capacity", aggregator=None)
    budget_version_id = fields.Many2one("cmc.plan.version", string="Budget Version", check_company=True)
    capacity_budget = fields.Float(
        string="Budget Volume", compute="_compute_capacity_budget", store=True, readonly=False, precompute=True, copy=True, aggregator=None)
    budget_cost = fields.Monetary(help="Empty: the reference spending is the actual one.")
    historical_qty = fields.Float(string="Historical Volume", aggregator=None)
    historical_cost = fields.Monetary()
    rate_historical = fields.Float(min_display_digits=2, compute="_compute_rates", digits=(16, 6), aggregator=None)
    rate_budget = fields.Float(min_display_digits=2, compute="_compute_rates", digits=(16, 6), aggregator=None)
    rate_practical = fields.Float(min_display_digits=2, compute="_compute_rates", digits=(16, 6), string="Rate at Practical Capacity", aggregator=None)
    responsibility_id = fields.Many2one("cmc.responsibility.center", string="Owner of the Unused Capacity", check_company=True)
    unused_assignment = fields.Selection(
        [("owner", "To the owner of the capacity"), ("driver", "To the products in proportion to the driver")],
        string="Unused Capacity Goes", required=True, default="owner",
    )
    extra_reason = fields.Selection(
        [("none", "None"), ("indivisible", "Indivisibility"), ("growth", "Growing demand"), ("quality", "Quality of service"),
         ("seasonality", "Seasonality"), ("peak", "Peak / protective")],
        string="Reason of the Extra Capacity", required=True, default="none",
    )
    peak_qty = fields.Float(string="Peak Capacity", aggregator=None)
    peak_object_ids = fields.Many2many(
        "cmc.cost.object", "cmc_abc_capacity_sheet_peak_rel", "sheet_id", "object_id", string="Peak Beneficiaries",
        check_company=True, domain=[("object_type", "in", ["customer", "channel"])],
    )

    _activity_uniq = models.UniqueIndex(
        "(model_id, activity_id) WHERE activity_id IS NOT NULL", "An activity or a resource has one capacity sheet per model version.")
    _resource_uniq = models.UniqueIndex(
        "(model_id, resource_id) WHERE resource_id IS NOT NULL", "An activity or a resource has one capacity sheet per model version.")
    _positive = models.Constraint(
        "CHECK(period_months > 0 AND capacity_theoretical >= 0 AND capacity_practical >= 0 AND capacity_normal >= 0"
        " AND capacity_budget >= 0 AND peak_qty >= 0 AND budget_cost >= 0 AND historical_qty >= 0 AND historical_cost >= 0"
        " AND practical_percent BETWEEN 0 AND 100)",
        "Capacities, volumes and costs cannot be negative; the practical percentage is between 0 and 100.",
    )

    @api.depends("activity_id.name", "resource_id.name")
    def _compute_display_name(self):
        for sheet in self:
            # why sudo: the Responsible reads the sheet of his center, not the resources
            sheet.display_name = sheet.activity_id.name or sheet.resource_id.sudo().name

    @api.depends("company_id")
    def _compute_practical_percent(self):
        for sheet in self:
            sheet.practical_percent = sheet.company_id.cmc_practical_capacity_percent

    def _cmc_driver(self):
        return self.activity_id.driver_id or self.resource_id.driver_id

    def _cmc_peaks(self):
        """{sheet id: (month, quantity)}: the highest monthly actual of the driver before the version starts; one read."""
        windows = {}
        for sheet in self.filtered(lambda s: s._cmc_driver() and s.model_id.date_from):
            end = month_start(sheet.model_id.date_from)
            windows[sheet.id] = (end - relativedelta(months=sheet.company_id.cmc_peak_months), end)
        if not windows:
            return {}
        drivers = self.activity_id.driver_id | self.resource_id.driver_id
        # why sudo: the facts of the sheet company are engine input, whoever saves the sheet
        rows = self.env["cmc.measure.quantity"].sudo()._read_group(
            Domain("company_id", "in", self.company_id.ids) & Domain("version_id", "=", False) & Domain("driver_id", "in", drivers.ids)
            & Domain("date", ">=", min(start for start, _end in windows.values()))
            & Domain("date", "<", max(end for _start, end in windows.values())),
            ["company_id", "driver_id", "date:month"], ["quantity:sum"],
        )
        months = defaultdict(list)
        for company, driver, month, quantity in rows:
            months[(company.id, driver.id)].append((quantity, fields.Date.to_date(month)))
        peaks = {}
        for sheet in self.filtered(lambda s: s.id in windows):
            start, end = windows[sheet.id]
            inside = [(quantity, month) for quantity, month in months[(sheet.company_id.id, sheet._cmc_driver().id)] if start <= month < end]
            if inside:
                quantity, month = max(inside)
                peaks[sheet.id] = (month, quantity)
        return peaks

    @api.depends("practical_method", "practical_percent", "capacity_theoretical", "activity_id", "resource_id", "model_id.date_from")
    def _compute_capacity_practical(self):
        peaks = self.filtered(lambda s: s.practical_method == "peak")._cmc_peaks()
        for sheet in self:
            sheet.practical_peak_month = False
            if sheet.practical_method == "percent":
                sheet.capacity_practical = sheet.capacity_theoretical * sheet.practical_percent / 100.0
            elif sheet.practical_method == "peak":
                sheet.practical_peak_month, sheet.capacity_practical = peaks.get(sheet.id, (False, 0.0))
            else:
                sheet.capacity_practical = sheet.capacity_practical

    @api.depends("practical_peak_month")
    def _compute_practical_peak_warning(self):
        for sheet in self:
            sheet.practical_peak_warning = bool(sheet.practical_peak_month) and self.env._(
                "Peak month %(month)s: confirm it had no overtime nor abnormal delays.", month=month_label(self.env, sheet.practical_peak_month),
            )

    @api.depends("budget_version_id", "period_months", "activity_id", "resource_id")
    def _compute_capacity_budget(self):
        planned = self.filtered(lambda s: s.budget_version_id and s._cmc_driver())
        totals = {}
        if planned:
            # why sudo: the planned quantities are engine input, whoever saves the sheet
            totals = {
                (version.id, driver.id): quantity for version, driver, quantity in self.env["cmc.measure.quantity"].sudo()._read_group(
                    [("version_id", "in", planned.budget_version_id.ids),
                     ("driver_id", "in", (planned.activity_id.driver_id | planned.resource_id.driver_id).ids)],
                    ["version_id", "driver_id"], ["quantity:sum"])
            }
        for sheet in self:
            version = sheet.budget_version_id
            if sheet in planned and version.date_from and version.date_to:
                total = totals.get((version.id, sheet._cmc_driver().id), 0.0)
                sheet.capacity_budget = total / len(month_range(version.date_from, version.date_to)) * sheet.period_months
            else:
                sheet.capacity_budget = sheet.capacity_budget

    @api.depends("budget_cost", "capacity_budget", "historical_cost", "historical_qty", "capacity_practical")
    def _compute_rates(self):
        for sheet in self:
            sheet.rate_historical = sheet.historical_cost / sheet.historical_qty if sheet.historical_qty else 0.0
            sheet.rate_budget = sheet.budget_cost / sheet.capacity_budget if sheet.capacity_budget else 0.0
            cost = sheet.budget_cost or sheet.historical_cost
            sheet.rate_practical = cost / sheet.capacity_practical if sheet.capacity_practical else 0.0

    @api.constrains("model_id", "activity_id", "resource_id")
    def _check_target(self):
        for sheet in self:
            if bool(sheet.activity_id) == bool(sheet.resource_id):
                raise ValidationError(self.env._("A capacity sheet is for one activity or one resource."))
            if (sheet.activity_id or sheet.resource_id).model_id != sheet.model_id:
                raise ValidationError(self.env._("The capacity sheet and what it measures belong to the same model version."))

    @api.constrains("practical_method", "manual_reason")
    def _check_manual_reason(self):
        if any(s.practical_method == "manual" and not (s.manual_reason or "").strip() for s in self):
            raise ValidationError(self.env._("Indicate why the practical capacity is entered by hand."))

    @api.constrains("unused_assignment")
    def _check_unused_assignment(self):
        if any(s.unused_assignment != "owner" for s in self):
            raise ValidationError(self.env._("The unused capacity goes to the owner of the capacity, not to the products."))

    @api.constrains("extra_reason", "peak_qty", "peak_object_ids")
    def _check_peak(self):
        for sheet in self:
            wrong = sheet.peak_object_ids.filtered(lambda o: o.object_type in ("product", "order", "sustaining"))
            if wrong or (sheet.extra_reason == "peak" and not (sheet.peak_qty > 0 and sheet.peak_object_ids)):
                raise ValidationError(self.env._("Indicate the customers or the segments that make the peak capacity necessary."))

    # ---- CRUD ---------------------------------------------------------------

    def _cmc_check_peak_role(self, vals_list):
        if self.env.su or self.env.user.has_group("cmc_base.group_cmc_manager"):
            return
        if any(vals.get("extra_reason") == "peak" or any(vals.get(name) for name in PEAK_FIELDS) for vals in vals_list) or any(
            sheet.extra_reason == "peak" and {"extra_reason", *PEAK_FIELDS} & vals.keys() for sheet in self for vals in vals_list
        ):
            raise AccessError(self.env._("The peak capacity is approved by the Controller."))

    @api.model_create_multi
    def create(self, vals_list):
        # why before the insert: with two targets the unique index of one of them would answer first
        if any(bool(vals.get("activity_id")) == bool(vals.get("resource_id")) for vals in vals_list):
            raise ValidationError(self.env._("A capacity sheet is for one activity or one resource."))
        if self.env.context.get("cmc_abc_copy") is not ABC_COPY:
            self._cmc_check_peak_role(vals_list)
        sheets = super().create(vals_list)
        if self.env.context.get("cmc_abc_copy") is not ABC_COPY:
            sheets.model_id._cmc_check_editable()
        return sheets

    def write(self, vals):
        self._cmc_check_peak_role([vals])
        self.model_id._cmc_check_editable()
        res = super().write(vals)
        if "model_id" in vals:
            self.model_id._cmc_check_editable()
            # why again: the record rule of the drafts must hold on the version the sheet moves to
            self.check_access("write")
        return res

    def unlink(self):
        self.model_id._cmc_check_editable()
        return super().unlink()


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    campaign_ids = fields.One2many("cmc.abc.campaign", "model_id", string="Campaigns")

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        sheets = self.env["cmc.abc.capacity.sheet"].search([("model_id", "=", self.id)])
        if not sheets:
            return
        copy = target.with_context(active_test=False)
        activity_of = {a.origin_id.id: a.id for a in copy.env["cmc.abc.activity"].search([("model_id", "=", target.id)])}
        resource_of = {r.code: r.id for r in copy.env["cmc.abc.resource"].search([("model_id", "=", target.id)])}
        vals_list = sheets.copy_data()
        for sheet, vals in zip(sheets, vals_list):
            vals.update(
                model_id=target.id, activity_id=activity_of.get(sheet.activity_id.id, False),
                resource_id=resource_of.get(sheet.resource_id.code, False), peak_object_ids=[Command.set(sheet.peak_object_ids.ids)],
            )
        target.env["cmc.abc.capacity.sheet"].create(vals_list)


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    def _cmc_check_model_change(self, model_id):
        super()._cmc_check_model_change(model_id)
        # why sudo: a sheet keeps its activity whether or not the user reads it
        if self.env["cmc.abc.capacity.sheet"].sudo().search_count([("activity_id", "in", self.ids), ("model_id", "!=", model_id)], limit=1):
            raise UserError(self.env._("An activity with a capacity sheet cannot move to another model version."))


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    def _cmc_capacity_terms(self, activities, caps):
        """{activity id: capacity data scaled to the months of the run} for the activities with a sheet or a typed line.

        ``activities``: the activity dicts of the run by id; ``caps``: the capacity lines typed on the run."""
        terms = {
            act_id: {"capacity": capacity, "budget": 0.0, "reference": 0.0, "price": None, "by_volume": False, "peak_qty": 0.0,
                     "peak_objects": [], "responsibility_id": False}
            for act_id, capacity in caps.items()
        }
        if not self.model_id:
            return terms
        # why sudo: the sheets of the version are engine input, whoever presses Compute
        sheets = self.env["cmc.abc.capacity.sheet"].sudo().search(
            [("model_id", "=", self.model_id.id), ("activity_id", "in", list(activities))])
        months = len(month_range(self.date_from, self.date_to)) if self.date_from and self.date_to else 0
        by_volume = self.rate_type != "practical"
        for sheet in sheets:
            act_id = sheet.activity_id.id
            info = activities[act_id]
            if info["is_sustaining"]:
                continue
            scale = months / sheet.period_months if months else 1.0
            budget, reference = sheet.capacity_budget * scale, self.currency_id.round(sheet.budget_cost * scale)
            price = None
            capacity = caps.get(act_id, sheet.capacity_practical * scale)
            if self.rate_type == "budget":
                if reference and budget:
                    price = reference / budget
                elif not budget:
                    raise UserError(self.env._("The budget volume of %s is missing.", info["name"]))
            elif self.rate_type == "historical":
                if not (sheet.historical_qty and sheet.historical_cost):
                    raise UserError(self.env._("The historical cost and volume of %s are missing.", info["name"]))
                price = sheet.historical_cost / sheet.historical_qty
            elif not capacity:
                raise UserError(self.env._("The practical capacity of %s is missing.", info["name"]))
            peak = sheet.extra_reason in ("peak", "seasonality") and not by_volume
            terms[act_id] = {
                "capacity": capacity, "budget": budget, "reference": reference, "price": price, "by_volume": by_volume,
                "peak_qty": sheet.peak_qty * scale if peak and sheet.peak_object_ids else 0.0,
                "peak_objects": sheet.peak_object_ids.ids, "responsibility_id": sheet.responsibility_id.id,
            }
        return terms

    def _cmc_split_unused(self, term, used, res, rounding):
        """(cost held for the peak beneficiaries, planned, unplanned) of the unused capacity of an activity."""
        unused = res["unused"]
        if not (term and unused):
            return 0.0, 0.0, 0.0
        rate = res["supplied"] / term["capacity"] if term["reference"] else res["fixed_rate"]
        peak = 0.0
        free = term["capacity"] - used
        held = min(term["peak_qty"], free)
        if held > 0:
            peak = unused if float_compare(held, free, precision_rounding=qty_rounding(self.env)) >= 0 else min(
                unused, float_round(held * rate, precision_rounding=rounding))
        left = float_round(unused - peak, precision_rounding=rounding)
        planned = left
        if term["budget"]:
            foreseen = (term["capacity"] - term["peak_qty"] - term["budget"]) * rate
            planned = max(0.0, min(left, float_round(foreseen, precision_rounding=rounding)))
        return peak, planned, float_round(left - planned, precision_rounding=rounding)

    def _cmc_warnings(self):
        warnings = super()._cmc_warnings()
        if not self.model_id:
            return warnings
        step = qty_rounding(self.env)
        for row in self.activity_cost_ids.filtered(
                lambda r: r.practical_capacity and float_compare(r.used_qty, r.practical_capacity, precision_rounding=step) > 0):
            warnings.append(self.env._(
                "The usage of %(name)s is %(percent)s%% (over 100%%): review the estimate of the practical capacity or of the times.",
                name=row.activity_id.name, percent="%g" % float_round(row.utilization_rate, precision_digits=1),
            ))
        if self.rate_type == "historical" and self.date_from and self.date_to and len(month_range(self.date_from, self.date_to)) == 1:
            warnings.append(self.env._("An actual monthly rate mixes spending, volume and productivity: use it for comparison only."))
        return warnings


class CmcAbcCamReport(models.Model):
    _name = "cmc.abc.cam.report"
    _description = "CAM-I Capacity Report"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    resource_id = fields.Many2one(
        "cmc.abc.resource", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="resource_id.company_id", store=True, precompute=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    capacity_theoretical = fields.Float(string="Theoretical Hours", required=True)
    line_ids = fields.One2many("cmc.abc.cam.line", "report_id", string="Hours by State", copy=True)
    total_cost = fields.Monetary(compute="_compute_total_cost", help="Cost of the resource in the period, read from the ledger.")
    productive_amount = fields.Monetary(compute="_compute_amounts")
    non_productive_amount = fields.Monetary(string="Non-productive Amount", compute="_compute_amounts")
    idle_amount = fields.Monetary(compute="_compute_amounts")
    unclassified_hours = fields.Float(compute="_compute_amounts")
    unclassified_amount = fields.Monetary(compute="_compute_amounts")
    unclassified_label = fields.Char(compute="_compute_amounts")

    _theoretical_positive = models.Constraint("CHECK(capacity_theoretical > 0)", "The theoretical hours must be greater than zero.")
    _dates_ordered = models.Constraint("CHECK(date_from <= date_to)", "The period end date cannot precede its start date.")

    @api.depends("resource_id", "date_from", "date_to")
    def _compute_display_name(self):
        for report in self:
            # why sudo: the Responsible reads the report of his center, not the resources
            report.display_name = "%s (%s - %s)" % (
                report.resource_id.sudo().name, format_date(self.env, report.date_from), format_date(self.env, report.date_to),
            ) if report.resource_id else self.env._("New")

    @api.depends("resource_id", "date_from", "date_to")
    def _compute_total_cost(self):
        # why sudo: the cost of a resource does not depend on who reads the report; the company domain is the scope
        Line = self.env["account.analytic.line"].sudo()
        by_scope = defaultdict(lambda: self.env["cmc.abc.cam.report"])
        for report in self:
            report.total_cost = 0.0
            center = report.resource_id.sudo().center_id
            if center and report.date_from and report.date_to:
                by_scope[(report.company_id.id, report.date_from, report.date_to, center.plan_id)] |= report
        for (company_id, date_from, date_to, plan), reports in by_scope.items():
            col = plan._column_name()
            domain = (Domain(Line._cmc_cost_base_domain()) & Domain("company_id", "in", [False, company_id])
                      & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
                      & Domain(col, "in", reports.resource_id.sudo().center_id.ids) & Line._cmc_first_center_domain(col)
                      & Domain("cmc_activity_id", "=", False)
                      & ~Domain([("cmc_directness", "=", "direct"), ("cmc_cost_object_id", "!=", False)]))
            costs = defaultdict(list)
            for center, element, cost in Line._cmc_cost_read_group(domain, [col, "cmc_cost_element_id"]):
                costs[center.id].append((element.id, cost))
            for report in reports:
                resource = report.resource_id.sudo()
                elements = set(resource.cost_element_ids.ids)
                report.total_cost = sum(cost for element, cost in costs[resource.center_id.id] if not elements or element in elements)

    @api.depends("total_cost", "capacity_theoretical", "line_ids.hours", "line_ids.state")
    def _compute_amounts(self):
        for report in self:
            lines = report.line_ids
            weights = {index: line.hours for index, line in enumerate(lines)}
            left = max(report.capacity_theoretical - sum(weights.values()), 0.0)
            weights[len(lines)] = left
            rounding = report.currency_id.rounding or 0.01
            shares = spread(report.total_cost, weights, rounding) if sum(weights.values()) else dict.fromkeys(weights, 0.0)
            amounts = defaultdict(float)
            for index, line in enumerate(lines):
                amounts[line.state] += shares[index]
            report.productive_amount = amounts["productive"]
            report.non_productive_amount = amounts["non_productive"]
            report.idle_amount = amounts["idle"]
            report.unclassified_hours = left
            report.unclassified_amount = shares[len(lines)]
            report.unclassified_label = bool(left) and self.env._(
                "Unclassified hours: %(hours)s (%(amount)s)", hours="%g" % left,
                amount=formatLang(self.env, shares[len(lines)], currency_obj=report.currency_id),
            )

    @api.constrains("capacity_theoretical", "line_ids")
    def _check_hours(self):
        self.line_ids._check_total_hours()


class CmcAbcCamLine(models.Model):
    _name = "cmc.abc.cam.line"
    _description = "CAM-I Capacity Hours"
    _order = "report_id, state, id"

    report_id = fields.Many2one("cmc.abc.cam.report", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="report_id.company_id", store=True, precompute=True, index=True)
    currency_id = fields.Many2one(related="report_id.currency_id")
    state = fields.Selection(
        [("productive", "Productive"), ("non_productive", "Non-productive"), ("idle", "Idle")], required=True,
    )
    reason = fields.Selection(
        [("waiting", "Waiting"), ("setup", "Setup"), ("maintenance", "Maintenance"), ("scrap", "Scrap and rework"),
         ("testing", "Testing"), ("training", "Training"), ("policy", "Out of use by policy or contract"),
         ("not_marketable", "Excess not marketable"), ("marketable", "Marketable without demand")],
    )
    hours = fields.Float(required=True)
    amount = fields.Monetary(compute="_compute_amount")
    assignment = fields.Selection(
        [("products", "To the products that cause it"), ("customer", "To the customer that imposed it"),
         ("research", "To research and development"), ("management", "To the management")],
        compute="_compute_assignment", store=True, readonly=False, precompute=True,
    )

    _hours_positive = models.Constraint("CHECK(hours >= 0)", "Hours cannot be negative.")

    @api.depends("state")
    def _compute_assignment(self):
        for line in self:
            line.assignment = "management" if line.state == "idle" else "products"

    @api.depends("hours", "report_id.total_cost", "report_id.capacity_theoretical", "report_id.line_ids.hours")
    def _compute_amount(self):
        amounts = {}
        for report in self.report_id:
            lines = report.line_ids
            weights = {line.id: line.hours for line in lines}
            weights[False] = max(report.capacity_theoretical - sum(weights.values()), 0.0)
            if sum(weights.values()):
                amounts.update(spread(report.total_cost, weights, report.currency_id.rounding or 0.01))
        for line in self:
            line.amount = amounts.get(line.id, 0.0)

    @api.constrains("state", "reason")
    def _check_reason(self):
        for line in self:
            allowed = CAM_REASONS[line.state]
            if (line.reason not in allowed) if allowed else line.reason:
                raise ValidationError(self.env._("Non-productive and idle hours take a reason of their own state; productive hours take none."))

    @api.constrains("hours", "report_id")
    def _check_total_hours(self):
        for report in self.report_id:
            if float_compare(sum(report.line_ids.mapped("hours")), report.capacity_theoretical, precision_digits=2) > 0:
                raise ValidationError(self.env._("The hours of the states exceed the theoretical hours."))
