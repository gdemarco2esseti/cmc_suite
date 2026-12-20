from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import is_whole_months, month_end, spread

MOD_XMLID = "cmc_base.cmc_element_mod"
ABSORBED_XMLID = "cmc_hr_timesheet.cmc_element_absorbed_labour"


class CmcLabourTransfer(models.Model):
    _name = "cmc.labour.transfer"
    _inherit = ["cmc.run.mixin"]
    _description = "Labour Transfer from Timesheets"
    _order = "date_to desc, id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    compute_warning = fields.Text(readonly=True, copy=False, help="What the last computation could not transfer cleanly.")
    posted_line_ids = fields.One2many("account.analytic.line", "cmc_labour_transfer_id", string="Posted Lines")

    _cmc_input_fields = ("company_id", "date_from", "date_to")
    _cmc_output_fields = ("compute_warning",)
    _cmc_result_fields = ("posted_line_ids",)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(run.date_to < run.date_from for run in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))

    # ---- compute ------------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        self._cmc_check_period()
        warnings = []
        costs, hours = self._cmc_job_costs(warnings)
        vals_list = self._cmc_job_leg_vals(costs) if costs else []
        # the counter legs relieve exactly what the job legs charged
        relief = defaultdict(float)
        for (_project, center, month), cost in costs.items():
            relief[center, month] += cost
        vals_list += self._cmc_counter_leg_vals(relief, hours, warnings)
        self.env["account.analytic.line"].create(vals_list)
        self.write({"compute_warning": "\n".join(warnings) or False})

    def _cmc_check_closing(self):
        # why: the closing froze the cost of the centers net of this transfer; moving it afterwards would change the
        # gross (and the capacity rate) under a certified figure
        # why sudo: the closing must be seen whatever the user's record rules show
        closing = self.env["cmc.closing.run"].sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "=", "done"),
            ("date_from", "<=", self.date_to), ("date_to", ">=", self.date_from),
        ], limit=1)
        if closing:
            raise UserError(self.env._(
                "The closing run %(closing)s covers this period: reopen it before computing or resetting the labour transfer, "
                "then compute the closing again.",
                closing=closing.name,
            ))

    def _cmc_check_no_dependents(self):
        for run in self:
            run._cmc_check_closing()
        super()._cmc_check_no_dependents()

    def _cmc_check_period(self):
        self._cmc_check_closing()
        if not is_whole_months(self.date_from, self.date_to):
            raise UserError(self.env._("A labour transfer covers whole months (from the 1st to the last day of a month)."))
        # why sudo: an overlapping transfer must be seen whatever the user's record rules show; it would relieve the
        # centers twice (V7)
        overlap = self.sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "=", "done"), ("id", "!=", self.id),
            ("date_from", "<=", self.date_to), ("date_to", ">=", self.date_from),
        ], limit=1)
        if overlap:
            raise UserError(self.env._(
                "%(run)s already transfers the hours of this period: reset it to draft before computing another one.",
                run=overlap.display_name,
            ))

    def _cmc_job_costs(self, warnings):
        """({(project, center, month): cost (positive)}, {(center, month): hours}) of the hours on the jobs, read in one aggregate."""
        company = self.company_id
        # why sudo + active_test: the figure must not depend on the timesheets the user sees nor on archived records
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        rows = Line._read_group(
            Domain([
                ("company_id", "=", company.id), ("date", ">=", self.date_from), ("date", "<=", self.date_to),
                ("project_id.cmc_timesheet_usage", "=", "job"), ("employee_id", "!=", False),
            ]),
            ["project_id", "employee_id", "employee_id.cmc_center_id", "date:month"], ["unit_amount:sum", "amount:sum"],
        )
        rows = [(project, employee, center, fields.Date.to_date(month), hours, amount) for project, employee, center, month, hours, amount in rows]
        orphan = defaultdict(float)
        for _project, employee, center, _month, hours, _amount in rows:
            if not center:
                orphan[employee] += hours
        if orphan:
            warnings.append(self.env._(
                "Timesheet hours on jobs of employees without a cost center are not transferred: %s.",
                ", ".join(self.env._("%(employee)s %(hours)s h", employee=e.display_name, hours=h) for e, h in orphan.items()),
            ))
        no_account = self.env["project.project"].union(*(project for project, *_rest in rows if not project.account_id))
        if no_account:
            warnings.append(self.env._(
                "Jobs without an analytic account receive no labour: %s.", ", ".join(no_account.mapped("display_name")),
            ))
        rows = [row for row in rows if row[2] and row[0].account_id]
        rates = self._cmc_approved_rates([(row[0], row[2], row[3], row[4], row[5]) for row in rows]) if company.cmc_labour_rate_mode == "center" else {}
        rounding = company.currency_id
        costs = defaultdict(float)
        zero = defaultdict(float)
        for project, employee, center, month, hours, amount in rows:
            cost = hours * rates[center.id, month] if rates else -amount
            costs[project, center, month] += cost
            if not rounding.round(cost) and hours:
                zero[employee] += hours
        if zero:
            warnings.append(self.env._(
                "Timesheet hours valued at zero are not transferred: %s.",
                ", ".join(self.env._("%(employee)s %(hours)s h", employee=e.display_name, hours=h) for e, h in zero.items()),
            ))
        costs = {key: rounding.round(cost) for key, cost in costs.items()}
        costs = {key: cost for key, cost in costs.items() if cost}
        hours = defaultdict(float)
        for project, _employee, center, month, qty, _amount in rows:
            if (project, center, month) in costs:
                hours[center, month] += qty
        return costs, hours

    def _cmc_approved_rates(self, rows):
        centers = self.env["account.analytic.account"].union(*(row[1] for row in rows))
        # why sudo: certified company scope, whatever the rate rules show the user
        rates = self.env["cmc.labour.rate"].sudo().search([
            ("company_id", "=", self.company_id.id), ("center_id", "in", centers.ids), ("date", "in", [row[2] for row in rows]),
        ])
        by_key = {(rate.center_id.id, rate.date): rate for rate in rates}
        approved = {}
        for _project, center, month, _hours, _amount in rows:
            rate = by_key.get((center.id, month))
            if not rate or rate.state != "approved":
                raise UserError(self.env._(
                    "The labour rate of %(center)s for %(month)s is missing or not approved.",
                    center=center.display_name, month=month.strftime("%Y-%m"),
                ))
            approved[center.id, month] = rate.hourly_rate
        return approved

    def _cmc_job_leg_vals(self, costs):
        projects = self.env["project.project"].union(*(key[0] for key in costs))
        # one batch of cost objects, aligned with the projects
        objects = dict(zip(
            projects.ids, self.env["cmc.cost.object"]._cmc_ensure_objects(projects, company=self.company_id, object_type="project"),
            strict=True,
        ))
        mod = self.env.ref(MOD_XMLID)
        return [
            {
                "name": "%s - %s" % (self.name, project.display_name), "date": month_end(month), "company_id": self.company_id.id,
                "amount": -cost, project.account_id.plan_id._column_name(): project.account_id.id,
                "cmc_cost_object_id": objects[project.id].id, "cmc_cost_element_id": mod.id, "cmc_behavior": "variable",
                "cmc_directness": "direct", "cmc_labour_transfer_id": self.id, "cmc_is_relocation": True,
            }
            for (project, _center, month), cost in costs.items()
        ]

    def _cmc_counter_leg_vals(self, relief, hours, warnings):
        """Relief of each center and month, split fixed/variable pro rata of its GROSS cost (AD-136, V12)."""
        company, currency = self.company_id, self.company_id.currency_id
        absorbed = self.env.ref(ABSORBED_XMLID)
        # the legs of this very transfer (and of any other) never count in the gross cost
        gross = ~Domain(self.env["account.analytic.line"]._cmc_labour_transfer_domain())
        centers_by_month = defaultdict(lambda: self.env["account.analytic.account"])
        for center, month in relief:
            centers_by_month[month] |= center
        vals_list = []
        for month, centers in centers_by_month.items():
            costs = {
                behavior: centers._cmc_cost_groups(month, month_end(month), behavior=behavior, company=company, extra_domain=gross)
                for behavior in ("fixed", "variable")
            }
            for center in centers:
                amount = relief[center, month]
                weights = {behavior: max(costs[behavior].get(center.id, 0.0), 0.0) for behavior in costs}
                gross_cost = sum(weights.values())
                if amount > gross_cost:
                    warnings.append(self.env._(
                        "The relief of %(center)s in %(month)s (%(relief)s) exceeds its gross cost (%(cost)s).",
                        center=center.display_name, month=month.strftime("%Y-%m"), relief=amount, cost=gross_cost,
                    ))
                if gross_cost <= 0:
                    weights = {"fixed": 1.0}
                shares = spread(amount, weights, currency.rounding)
                # the hours sit on the first leg only: the legs of a month are one transfer, not several
                first = next((behavior for behavior, share in shares.items() if share), None)
                vals_list += [
                    {
                        "name": self.name, "date": month_end(month), "company_id": company.id, "amount": share,
                        "unit_amount": hours[center, month] if behavior == first else 0.0,
                        center.plan_id._column_name(): center.id, "cmc_cost_element_id": absorbed.id, "cmc_behavior": behavior,
                        "cmc_labour_transfer_id": self.id, "cmc_is_relocation": True,
                    }
                    for behavior, share in shares.items() if share
                ]
        return vals_list
