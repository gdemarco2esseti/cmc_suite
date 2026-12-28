from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_date, formatLang

from . import cmc_utils

# what an approved function freezes: a new function is proposed instead (FS-0102 US-06)
LOCKED_FIELDS = {
    "fixed_amount", "variable_rate", "range_min", "range_max", "behavior", "driver_id", "center_id", "element_id", "method",
    "valid_from", "step_ids",
}
SYSTEM_FIELDS = {"number", "state", "approved_by_id", "approved_on", "valid_to"}


class CmcCostFunction(models.Model):
    _name = "cmc.cost.function"
    _description = "Cost Function (K + v*Q)"
    _order = "center_id, name"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    _number_unique = models.Constraint("UNIQUE(company_id, number)", "The cost function number must be unique per company.")

    name = fields.Char(required=True)
    number = fields.Char(readonly=True, copy=False, index=True)
    state = fields.Selection(
        selection=[("draft", "Proposed"), ("approved", "Approved"), ("superseded", "Superseded")],
        required=True, default="draft", readonly=True, copy=False, index=True,
    )
    valid_from = fields.Date(help="Empty = since ever.", copy=False)
    valid_to = fields.Date(readonly=True, copy=False, help="Empty = still open.")
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    approved_on = fields.Datetime(readonly=True, copy=False)
    origin = fields.Selection(
        selection=[("manual", "Entered by hand"), ("estimated", "Estimated")], compute="_compute_origin", store=True,
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", required=True, index=True, check_company=True)
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", check_company=True)
    driver_id = fields.Many2one("cmc.cost.driver", required=True, check_company=True)
    behavior = fields.Selection(
        selection=[("fixed", "Fixed"), ("variable", "Variable"), ("semi_variable", "Semi-variable"), ("step", "Step")],
        required=True,
        default="semi_variable",
    )
    fixed_amount = fields.Monetary(string="Fixed Cost per Month (K)")
    variable_rate = fields.Float(string="Variable Rate (v)", digits=(16, 6))
    range_min = fields.Float(string="Relevant Range Min", help="0 = no bound.")
    range_max = fields.Float(string="Relevant Range Max", help="0 = no bound.")
    method = fields.Selection(
        selection=[("manual", "Manual"), ("high_low", "High-low"), ("ols", "Least squares")],
        required=True,
        default="manual",
    )
    r2 = fields.Float(string="R2", readonly=True)
    r2_warning = fields.Char(compute="_compute_r2_warning")
    date_from = fields.Date(string="History From")
    date_to = fields.Date(string="History To")
    step_ids = fields.One2many("cmc.cost.function.step", "function_id", string="Steps")
    observation_ids = fields.One2many("cmc.cost.function.observation", "function_id", string="Observation Months")
    point_count = fields.Integer(string="Months Used", readonly=True)
    data_range_min = fields.Float(string="Observed Minimum", readonly=True)
    data_range_max = fields.Float(string="Observed Maximum", readonly=True)
    alt_fixed_amount = fields.Monetary(string="Other Method: K", readonly=True)
    alt_variable_rate = fields.Float(string="Other Method: v", digits=(16, 6), readonly=True)

    # ---- compute -----------------------------------------------------------------------------------

    @api.depends("method")
    def _compute_origin(self):
        for fn in self:
            fn.origin = "manual" if fn.method == "manual" else "estimated"

    @api.depends("origin", "r2", "company_id.cmc_cost_function_r2_threshold")
    def _compute_r2_warning(self):
        for fn in self:
            weak = fn.origin == "estimated" and fn.point_count and fn.r2 < fn.company_id.cmc_cost_function_r2_threshold
            fn.r2_warning = weak and self.env._(
                "The driver explains only %(percent)s of the cost variation: check the driver or the abnormal months before approving.",
                percent="%d%%" % round(fn.r2 * 100),
            ) or False

    # ---- constraints -------------------------------------------------------------------------------

    @api.constrains("range_min", "range_max")
    def _check_range_ordered(self):
        for fn in self:
            if fn.range_max and fn.range_max < fn.range_min:
                raise ValidationError(self.env._("The relevant range maximum cannot be below its minimum."))

    @api.constrains("range_min", "range_max", "data_range_min", "data_range_max")
    def _check_range_narrowed(self):
        for fn in self.filtered("data_range_max"):
            if (fn.range_min and fn.range_min < fn.data_range_min) or (fn.range_max and fn.range_max > fn.data_range_max):
                raise ValidationError(self.env._(
                    "The relevant range cannot exceed the observed volumes (%(low)s-%(high)s).",
                    low=formatLang(self.env, fn.data_range_min, digits=0), high=formatLang(self.env, fn.data_range_max, digits=0),
                ))

    @api.constrains("step_ids")
    def _check_steps_not_overlapping(self):
        for fn in self:
            steps = fn.step_ids.sorted("qty_from")
            for prev, step in zip(steps, steps[1:]):
                if step.qty_from < prev.qty_to:
                    raise ValidationError(
                        self.env._("Steps of %(name)s overlap: a quantity must fall in one step only.", name=fn.name)
                    )

    # ---- CRUD --------------------------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(SYSTEM_FIELDS & vals.keys() for vals in vals_list):
            raise AccessError(self.env._("The number, state, approval and end date of a cost function are set by the system only."))
        for vals in vals_list:
            company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
            vals["number"] = vals.get("number") or self.env["ir.sequence"].with_company(company).next_by_code("cmc.cost.function")
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if SYSTEM_FIELDS & vals.keys():
                raise AccessError(self.env._("The number, state, approval and end date of a cost function are set by the system only."))
            if LOCKED_FIELDS & vals.keys():
                self._cmc_check_unlocked()
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            self._cmc_check_unlocked()
        return super().unlink()

    def _cmc_check_unlocked(self):
        for fn in self.filtered(lambda rec: rec.state != "draft"):
            raise UserError(self.env._("%(number)s is approved: propose a new cost function instead of changing it.", number=fn.number))

    # ---- validity: what feeds a run ----------------------------------------------------------------

    @api.model
    def _cmc_feeding_domain(self, day=None):
        """Not Proposed and valid at `day` (any day when None): a Proposed function feeds nothing."""
        domain = Domain("state", "!=", "draft")
        if day:
            domain &= (Domain("valid_from", "=", False) | Domain("valid_from", "<=", day)) & (Domain("valid_to", "=", False) | Domain("valid_to", ">=", day))
        return domain

    @api.model
    def _cmc_pick(self, functions, company, center, element, day):
        """The one of `functions` that feeds (company, center, nature) at `day`: the one of the nature first, then the generic one."""
        valid = functions.filtered(lambda fn: fn.company_id == company and fn.center_id == center and fn._cmc_valid_on(day))
        return valid.filtered(lambda fn: fn.element_id == element)[:1] or valid.filtered(lambda fn: not fn.element_id)[:1]

    def _cmc_valid_on(self, day):
        self.ensure_one()
        return (not self.valid_from or self.valid_from <= day) and (not self.valid_to or day <= self.valid_to)

    def _cmc_evaluate(self, quantity):
        self.ensure_one()
        if self.behavior == "step":
            for step in self.step_ids:
                if step.qty_from <= quantity < step.qty_to:
                    return step.amount
            raise UserError(self.env._("No step of %(name)s covers the quantity %(qty)s.", name=self.name, qty=quantity))
        fixed = self.fixed_amount if self.behavior in ("fixed", "semi_variable") else 0.0
        variable = self.variable_rate * quantity if self.behavior in ("variable", "semi_variable") else 0.0
        return fixed + variable

    def _cmc_out_of_range(self, quantity):
        self.ensure_one()
        return bool((self.range_min and quantity < self.range_min) or (self.range_max and quantity > self.range_max))

    def _cmc_range_warning(self, quantity):
        self.ensure_one()
        if self._cmc_out_of_range(quantity):
            return self.env._(
                "Quantity %(qty)s is outside the relevant range of %(name)s (%(low)s - %(high)s).",
                qty=quantity, name=self.name, low=self.range_min, high=self.range_max,
            )
        return False

    def _cmc_out_of_range_text(self, element, center, quantity):
        """The AC-09 warning of a quantity outside the relevant range, False when inside."""
        self.ensure_one()
        if not self._cmc_out_of_range(quantity):
            return False
        return self.env._(
            "%(nature)s — %(center)s: %(quantity)s %(unit)s are outside the relevant range %(low)s-%(high)s of the cost function %(number)s: the result is not reliable.",
            nature=element.name or self.env._("all natures"), center=center.code or center.name,
            quantity=formatLang(self.env, quantity, digits=0), unit=self.driver_id.uom_id.name or self.driver_id.name,
            low=formatLang(self.env, self.range_min, digits=0), high=formatLang(self.env, self.range_max, digits=0), number=self.number,
        )

    def _cmc_history(self):
        """[(quantity, cost)] of the months having both."""
        return [(qty, cost) for _month, qty, cost in self._cmc_history_months()]

    def _cmc_history_months(self):
        """[(month, quantity, cost)] of the months having both, in two grouped reads."""
        self.ensure_one()
        if not (self.date_from and self.date_to):
            raise UserError(self.env._("Set the history span of %(name)s before estimating.", name=self.name))
        col = self.center_id.plan_id._column_name()
        # why sudo: the estimate reads the cost base of the company whatever the caller's
        # line rules show (same scope as _cmc_cost_groups)
        costs = self.env["account.analytic.line"].sudo()._cmc_cost_read_group(
            Domain(col, "=", self.center_id.id) & self.env["account.analytic.line"]._cmc_first_center_domain(col)
            & Domain(self.env["account.analytic.line"]._cmc_cost_base_domain())
            # why: relocation postings move cost between centers, they are not behavior evidence
            & self.env["account.analytic.line"]._cmc_relocation_domain(include=False)
            & Domain("company_id", "in", [False, self.company_id.id])
            & Domain("date", ">=", cmc_utils.month_start(self.date_from)) & Domain("date", "<=", self.date_to)
            & (Domain("cmc_cost_element_id", "=", self.element_id.id) if self.element_id else Domain.TRUE),
            groupby=["date:month"],
        )
        quantities = self.env["cmc.measure.quantity"]._read_group(
            Domain("version_id", "=", False) & Domain("driver_id", "=", self.driver_id.id)
            & Domain("center_id", "=", self.center_id.id) & Domain("company_id", "=", self.company_id.id)
            & Domain("date", ">=", cmc_utils.month_start(self.date_from)) & Domain("date", "<=", self.date_to),
            groupby=["date:month"],
            aggregates=["quantity:sum"],
        )
        cost_by_month = dict(costs)
        return [(month, qty, cost_by_month[month]) for month, qty in quantities if month in cost_by_month]

    @api.model
    def _cmc_split_semi_variable(self, rows, company):
        """Split semi-variable costs `(center, element, month, cost)` into fixed + variable (AD-126):
        {"split": {(center_id, element_id, month): {"fixed", "variable", "driver_id"}}, "warning": str | False,
        "functions": the functions used, "assumptions": [the functions used and the months outside their range],
        "center_assumptions": {center_id: the same, of that center only}}.
        The function is the approved one valid on the 1st of the month. The sum fixed + variable is always the cost:
        a step function leaves the rest as variable, unclipped."""
        rows = list(rows)
        centers = self.env["account.analytic.account"].union(*(row[0] for row in rows))
        names = {center.id: center.name for center in centers}
        functions = self.search(
            self._cmc_feeding_domain() & Domain("center_id", "in", centers.ids) & Domain("company_id", "in", company.ids)
        )
        quantity = {
            (center.id, driver.id, month): qty
            for center, driver, month, qty in self.env["cmc.measure.quantity"]._read_group(
                Domain("version_id", "=", False) & Domain("company_id", "=", company.id)
                & Domain("center_id", "in", centers.ids) & Domain("driver_id", "in", functions.driver_id.ids)
                & Domain("date", "in", sorted({month for _c, _e, month, _k in rows})),
                groupby=["center_id", "driver_id", "date:month"],
                aggregates=["quantity:sum"],
            )
        }
        split, unmatched, used, out_of_range = {}, set(), {}, []
        by_center = defaultdict(lambda: ({}, []))
        for center, element, month, cost in rows:
            fn = self._cmc_pick(functions, company, center, element, month)
            qty = quantity.get((center.id, fn.driver_id.id, month), 0.0) if fn else 0.0
            part = fn and fn._cmc_split_row(cost, qty)
            if part:
                used[fn.id] = by_center[center.id][0][fn.id] = fn
                text = fn._cmc_out_of_range_text(element, center, qty)
                out_of_range.append(text)
                by_center[center.id][1].append(text)
            else:
                unmatched.add(center.id)
                part = {"fixed": cost, "variable": 0.0, "driver_id": False}
            split[(center.id, element.id or False, month)] = part
        warning = unmatched and self.env._(
            "Semi-variable costs without a cost function are treated as fixed: %s", ", ".join(names[cid] for cid in sorted(unmatched))
        )
        declared = {fn_id: fn._cmc_assumption_text() for fn_id, fn in used.items()}

        def texts(fn_ids, warnings):
            return list(dict.fromkeys([*(declared[fn_id] for fn_id in fn_ids), *filter(None, warnings)]))

        return {
            "split": split, "warning": warning or False, "functions": self.browse(list(used)),
            "assumptions": texts(declared, out_of_range),
            "center_assumptions": {center_id: texts(*found) for center_id, found in by_center.items()},
        }

    def _cmc_assumption_text(self):
        self.ensure_one()
        return self.env._(
            "Cost function %(number)s (%(nature)s — %(center)s): K %(fixed)s, v %(rate)s, range %(low)s-%(high)s",
            number=self.number, nature=self.element_id.name or self.env._("all natures"), center=self.center_id.code or self.center_id.name,
            fixed=formatLang(self.env, self.fixed_amount, digits=2), rate=formatLang(self.env, self.variable_rate, digits=4),
            low=formatLang(self.env, self.range_min, digits=0), high=formatLang(self.env, self.range_max, digits=0),
        )

    @api.model
    def _cmc_cost_at(self, company, element, center, quantity, day):
        """{"amount", "function", "warning"}: the cost at `quantity` by the function valid on `day` (AC-08/09)."""
        candidates = self.search(
            self._cmc_feeding_domain(day) & Domain("company_id", "=", company.id) & Domain("center_id", "=", center.id)
            & Domain("element_id", "in", [element.id, False])
        )
        fn = self._cmc_pick(candidates, company, center, element, day)
        if not fn:
            raise UserError(self.env._(
                "No approved cost function of %(nature)s for %(center)s on %(date)s.",
                nature=element.name, center=center.code or center.name, date=format_date(self.env, day),
            ))
        return {"amount": fn._cmc_evaluate(quantity), "function": fn, "warning": fn._cmc_out_of_range_text(element, center, quantity)}

    def _cmc_split_row(self, cost, qty):
        """{"fixed", "variable", "driver_id"} of one cost at quantity `qty`; None when the function cannot tell."""
        self.ensure_one()
        if self.behavior == "fixed":
            fixed = cost
        elif self.behavior == "step":
            step = self.step_ids.filtered(lambda s: s.qty_from <= qty < s.qty_to)[:1]
            if not step:
                return None
            fixed = step.amount
        else:
            fixed = cost - self.variable_rate * qty
        return {"fixed": fixed, "variable": cost - fixed, "driver_id": self.driver_id.id}

    def action_cmc_evaluate_quantity(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Evaluate quantity"),
            "res_model": "cmc.cost.function.evaluate",
            "view_mode": "form",
            "target": "new",
            "context": {"default_function_id": self.id},
        }

    def action_load_observations(self):
        """One row per month with both cost and measure; a month already there keeps its choice (included, note)."""
        to_create = []
        for fn in self:
            rows = {row.month: row for row in fn.observation_ids}
            for month, qty, cost in fn._cmc_history_months():
                row = rows.get(month)
                if not row:
                    to_create.append({"function_id": fn.id, "month": month, "quantity": qty, "cost": cost})
                elif (row.quantity, row.cost) != (qty, cost):
                    row.write({"quantity": qty, "cost": cost})
        self.env["cmc.cost.function.observation"].create(to_create)
        return True

    def action_estimate(self):
        self.check_access("write")
        for fn in self:
            if fn.method == "manual":
                raise UserError(self.env._("%(name)s is a manual function: there is nothing to estimate.", name=fn.name))
            if not fn.observation_ids:
                fn.action_load_observations()
            rows = fn.observation_ids.filtered("included")
            minimum = fn.company_id.cmc_cost_function_min_months
            if len(rows) < minimum:
                raise UserError(self.env._(
                    "At least %(minimum)s months with cost and measure are needed to estimate a cost function (available: %(count)s).",
                    minimum=minimum, count=len(rows),
                ))
            points = [(row.quantity, row.cost) for row in rows]
            if len({qty for qty, _cost in points}) < 2:
                raise UserError(self.env._("The driver measure does not vary in the chosen months: cost and volume cannot be separated."))
            ols = cmc_utils.ols_fit(points)
            high_low = cmc_utils.high_low(points)
            chosen, other = (ols[:2], high_low) if fn.method == "ols" else (high_low, ols[:2])
            quantities = [qty for qty, _cost in points]
            fn.write({
                "fixed_amount": chosen[0], "variable_rate": chosen[1], "alt_fixed_amount": other[0], "alt_variable_rate": other[1],
                "r2": ols[2], "point_count": len(points), "data_range_min": min(quantities), "data_range_max": max(quantities),
                "range_min": min(quantities), "range_max": max(quantities),
            })
        return True

    def action_approve(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only the Controller can approve a cost function."))
        if any(fn.state != "draft" for fn in self):
            raise UserError(self.env._("Only a proposed cost function can be approved."))
        # the live readers (CVR, budget actual) recompute from the function: a closed month must not change under them
        Period = self.env["cmc.control.period"]
        Period._cmc_check_open_many([(fn.company_id.id, False, fn.valid_from) for fn in self if fn.valid_from])
        for fn in self:
            if fn.variable_rate < 0:
                raise UserError(self.env._(
                    "The estimate gives a negative variable cost (%(rate)s per unit): the driver is not plausible for this cost.",
                    rate=formatLang(self.env, fn.variable_rate, digits=2),
                ))
        open_ones = self.search(
            Domain("state", "=", "approved") & Domain("valid_to", "=", False) & Domain("company_id", "in", self.company_id.ids)
            & Domain("center_id", "in", self.center_id.ids)
        )
        current = {(fn.company_id.id, fn.center_id.id, fn.element_id.id): fn for fn in open_ones}
        for fn in self.sorted(lambda rec: rec.valid_from or fields.Date.from_string("1900-01-01")):
            key = (fn.company_id.id, fn.center_id.id, fn.element_id.id)
            previous = current.get(key)
            if previous and (not fn.valid_from or (previous.valid_from and fn.valid_from <= previous.valid_from)):
                raise UserError(self.env._(
                    "%(number)s must start after %(previous)s, valid from %(date)s.",
                    number=fn.number, previous=previous.number, date=format_date(self.env, previous.valid_from),
                ))
            # why sudo: state and validity are written by the approval only, never by the user
            if previous:
                previous.sudo().write({"state": "superseded", "valid_to": fn.valid_from - timedelta(days=1)})
            fn.sudo().write({"state": "approved", "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now()})
            current[key] = fn
        return True


class CmcCostFunctionStep(models.Model):
    _name = "cmc.cost.function.step"
    _description = "Cost Function Step"
    _order = "function_id, qty_from"

    function_id = fields.Many2one("cmc.cost.function", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="function_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="function_id.currency_id")
    qty_from = fields.Float(string="From (included)", digits="Product Unit")
    qty_to = fields.Float(string="To (excluded)", digits="Product Unit")
    amount = fields.Monetary(string="Cost")

    _qty_ordered = models.Constraint("CHECK(qty_to > qty_from)", "A step must end above its start.")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            self.env["cmc.cost.function"].browse([vals["function_id"] for vals in vals_list if vals.get("function_id")])._cmc_check_unlocked()
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            self.function_id._cmc_check_unlocked()
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            self.function_id._cmc_check_unlocked()
        return super().unlink()


class CmcCostFunctionObservation(models.Model):
    _name = "cmc.cost.function.observation"
    _description = "Cost Function Observation Month"
    _order = "function_id, month"

    function_id = fields.Many2one("cmc.cost.function", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="function_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="function_id.currency_id")
    month = fields.Date(required=True)
    quantity = fields.Float(digits="Product Unit")
    cost = fields.Monetary()
    included = fields.Boolean(default=True)
    note = fields.Char()

    @api.constrains("included", "note")
    def _check_exclusion_note(self):
        if any(not row.included and not (row.note or "").strip() for row in self):
            raise ValidationError(self.env._("Indicate why the month is excluded."))


class CmcCostFunctionEvaluate(models.TransientModel):
    _name = "cmc.cost.function.evaluate"
    _description = "Evaluate a Cost Function"

    function_id = fields.Many2one("cmc.cost.function", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="function_id.currency_id")
    quantity = fields.Float(digits="Product Unit")
    amount = fields.Monetary(compute="_compute_amount")
    range_warning = fields.Char(compute="_compute_amount")

    @api.depends("function_id", "quantity")
    def _compute_amount(self):
        for wiz in self:
            wiz.amount, wiz.range_warning = 0.0, False
            if not wiz.function_id:
                continue
            try:
                wiz.amount = wiz.function_id._cmc_evaluate(wiz.quantity)
                wiz.range_warning = wiz.function_id._cmc_range_warning(wiz.quantity)
            except UserError as err:
                wiz.range_warning = err.args[0]
