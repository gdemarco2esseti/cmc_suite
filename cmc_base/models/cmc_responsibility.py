from collections import defaultdict
from datetime import date, timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .cmc_utils import company_day, month_range, month_start

SINCE_EVER = date(1900, 1, 1)


class CmcResponsibilityCenter(models.Model):
    _name = "cmc.responsibility.center"
    _description = "Responsibility Center"
    _order = "name"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    active = fields.Boolean(default=True)
    responsibility_type = fields.Selection(
        selection=[
            ("cost", "Cost"),
            ("discretionary", "Discretionary expense"),
            ("revenue", "Revenue"),
            ("profit", "Profit"),
            ("investment", "Investment"),
        ],
        required=True,
        default="cost",
    )
    owner_id = fields.Many2one("res.users", string="Responsible", required=True, index=True)
    parent_id = fields.Many2one("cmc.responsibility.center", string="Parent Responsibility Center", index=True, check_company=True, ondelete="restrict")
    child_ids = fields.One2many("cmc.responsibility.center", "parent_id", string="Sub Responsibility Centers")
    assignment_ids = fields.One2many("cmc.responsibility.assignment", "responsibility_id", string="Cost Center Assignments")
    center_ids = fields.Many2many(
        "account.analytic.account",
        "cmc_responsibility_center_account_rel",
        "responsibility_id",
        "center_id",
        string="Cost Centers",
        check_company=True,
        compute="_compute_center_ids",
        inverse="_inverse_center_ids",
        store=True,
        help="The cost centers assigned today; the dated history is in the assignments.",
    )
    capital_ids = fields.One2many("cmc.responsibility.capital", "responsibility_id", string="Invested Capital")
    controllability_exception_ids = fields.One2many(
        "cmc.controllability.exception", "responsibility_id", string="Controllability Exceptions"
    )

    _CMC_PERIMETER_KEYS = frozenset(("owner_id", "center_ids", "active", "company_id"))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env["res.users"]._cmc_perimeter_reset()
        return records

    def write(self, vals):
        res = super().write(vals)
        if self._CMC_PERIMETER_KEYS & vals.keys():
            self.env["res.users"]._cmc_perimeter_reset()
        return res

    def unlink(self):
        res = super().unlink()
        self.env["res.users"]._cmc_perimeter_reset()
        return res

    @api.depends("assignment_ids.center_id", "assignment_ids.date_from", "assignment_ids.date_to")
    def _compute_center_ids(self):
        for resp in self:
            # why the day of the company: the daily job runs just after midnight there, and has no timezone of its own (DL-547)
            today = company_day(resp.company_id or self.env.company)
            resp.center_ids = resp.assignment_ids.filtered(lambda a: a._cmc_valid_on(today)).center_id

    def _inverse_center_ids(self):
        """An old writer of center_ids: an added center is assigned since ever, a removed one is closed yesterday."""
        Assignment = self.env["cmc.responsibility.assignment"]
        vals_list, to_unlink = [], Assignment
        for resp in self:
            today = company_day(resp.company_id)
            current = resp.assignment_ids.filtered(lambda a: a._cmc_valid_on(today))
            wanted = resp.center_ids
            vals_list += [
                {"responsibility_id": resp.id, "center_id": center.id, "date_from": SINCE_EVER}
                for center in wanted - current.center_id
            ]
            for assignment in current.filtered(lambda a: a.center_id not in wanted):
                if assignment.date_from >= today:
                    to_unlink |= assignment
                else:
                    assignment.date_to = today - timedelta(days=1)
        to_unlink.unlink()
        Assignment.create(vals_list)

    @api.model
    def _cmc_refresh_current_centers(self):
        """Daily: an assignment starts or ends without anybody writing, so the stored current set is recomputed."""
        self.env.add_to_compute(self._fields["center_ids"], self.with_context(active_test=False).search([]))
        self.env.flush_all()
        self.env["res.users"]._cmc_perimeter_reset()

    @api.constrains("parent_id")
    def _check_parent_id(self):
        if self._has_cycle():
            raise ValidationError(self.env._("The parent responsibility center creates a cycle in the hierarchy."))

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields, attributes)
        # why: the web client offers Archive when "active" is writable; a read-only role must not see it
        if "active" in res and not self.has_access("write"):
            res["active"]["readonly"] = True
        return res

    def _cmc_responsibility_summary(self, date_from, date_to):
        """{id: figures} over the cost centers of each record and their descendants."""
        self.check_access("read")
        # why sudo: the figures are aggregates over the perimeter the caller owns (checked above);
        # the lines' own rules would hide most of them from a read-only responsible
        recs = self.sudo()
        Assignment = self.env["cmc.responsibility.assignment"].sudo()
        assignments = Assignment.search(
            Domain("responsibility_id", "in", recs.ids) & Domain("date_from", "<=", date_to)
            & (Domain("date_to", "=", False) | Domain("date_to", ">=", date_from))
        )
        subtrees = assignments.center_id._cmc_center_subtrees()
        result = {}
        for company, company_recs in recs.grouped("company_id").items():
            # a window is the part of the period an assignment covers: one cost read per distinct window, not per line
            windows = assignments.filtered(lambda a: a.company_id == company).grouped(
                lambda a: (max(a.date_from, date_from), min(a.date_to or date_to, date_to))
            )
            figures = {
                window: self._cmc_center_figures(group.center_id._cmc_center_descendants(), company, *window)
                for window, group in windows.items()
            }
            default_controllable = {
                element.id: element.cmc_controllable
                for element in self.env["cmc.cost.element"].sudo().browse(
                    list({element for cost, _revenue in figures.values() for _center, element in cost if element})
                )
            }
            exceptions = {
                (resp.id, element.id): controllable
                for resp, element, controllable in self.env["cmc.controllability.exception"].sudo()._read_group(
                    Domain("responsibility_id", "in", company_recs.ids), ["responsibility_id", "element_id", "controllable"]
                )
            }
            # the average runs over the months of the period: a month left untyped counts as zero capital
            months = len(month_range(date_from, date_to))
            capital = {
                resp: (total or 0.0, typed)
                for resp, total, typed in self.env["cmc.responsibility.capital"].sudo()._read_group(
                    Domain("responsibility_id", "in", company_recs.ids)
                    & Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to),
                    ["responsibility_id"],
                    ["amount:sum", "__count"],
                )
            }
            for rec in company_recs:
                controllable = non_controllable = total_revenue = 0.0
                for window, group in windows.items():
                    nodes = set().union(*(subtrees[a.center_id.id] for a in group if a.responsibility_id == rec))
                    cost, revenue = figures[window]
                    for (node, element), amount in cost.items():
                        if node not in nodes:
                            continue
                        # an exception of this responsibility center, else the nature; no nature = not controllable
                        if exceptions.get((rec.id, element), default_controllable.get(element, False)):
                            controllable += amount
                        else:
                            non_controllable += amount
                    total_revenue += sum(revenue.get(node, 0.0) for node in nodes)
                outcome = total_revenue - controllable - non_controllable
                total_capital, typed = capital.get(rec, (0.0, 0))
                invested = total_capital / months
                result[rec.id] = {
                    "controllable_cost": controllable,
                    "non_controllable_cost": non_controllable,
                    "revenue": total_revenue,
                    "result": outcome,
                    "invested_capital": invested,
                    "roi": outcome / invested if rec.responsibility_type == "investment" and invested else 0.0,
                    "capital_warning": rec.responsibility_type == "investment" and typed < months and self.env._(
                        "Invested capital is typed for %(typed)s of %(months)s months: the missing months count as zero.",
                        typed=typed, months=months,
                    ),
                }
        return result

    def _cmc_center_figures(self, centers, company, date_from, date_to):
        """({(center id, element id or False): cost}, {center id: revenue}) in two reads per analytic plan.
        Cost = -amount of the debit lines and of the allocation lines (a relocation nets out);
        revenue = the other credit lines (an allocation counter-line is not revenue)."""
        Line = self.env["account.analytic.line"].sudo()  # why sudo: the summary reads every user's lines of the centres, perimeter applied by the caller
        base = Domain("company_id", "in", [False, company.id]) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
        # the one cost base (E3); what it leaves out, an income line, is revenue
        is_cost = Domain(Line._cmc_cost_base_domain()) | (Domain("cmc_excluded", "=", False) & Line._cmc_relocation_domain())
        # why sudo: a company parameter read for a responsible without rights on the company
        if company.sudo().cmc_figurative_in_responsibility:
            is_cost |= Domain("cmc_excluded", "=", False) & Line._cmc_figurative_domain()
        cost, revenue = defaultdict(float), defaultdict(float)
        for plan, accounts in centers.grouped("plan_id").items():
            if not plan:
                continue
            col = plan._column_name()
            scope = base & Domain(col, "in", accounts.ids) & Line._cmc_first_center_domain(col)
            for center, element, amount in Line._cmc_cost_read_group(scope & is_cost, groupby=[col, "cmc_cost_element_id"]):
                cost[center.id, element.id or False] += amount
            for center, amount in Line._read_group(scope & Domain("cmc_excluded", "=", False) & ~is_cost & ~Domain(Line._cmc_revenue_excluded_domain()), [col], ["amount:sum"]):
                revenue[center.id] += amount
        return cost, revenue


class CmcResponsibilityAssignment(models.Model):
    _name = "cmc.responsibility.assignment"
    _description = "Responsibility Center Assignment"
    _order = "center_id, date_from"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    responsibility_id = fields.Many2one(
        "cmc.responsibility.center", string="Responsibility Center", required=True, ondelete="cascade", index=True,
        check_company=True,
    )
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", required=True, ondelete="restrict", index=True, check_company=True
    )
    date_from = fields.Date(string="From", required=True)
    date_to = fields.Date(string="To")
    company_id = fields.Many2one(related="responsibility_id.company_id", store=True, index=True)

    # the current centers of a responsibility are computed from here, nobody writes them: the perimeters are reset here
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env["res.users"]._cmc_perimeter_reset()
        return records

    def write(self, vals):
        res = super().write(vals)
        self.env["res.users"]._cmc_perimeter_reset()
        return res

    def unlink(self):
        res = super().unlink()
        self.env["res.users"]._cmc_perimeter_reset()
        return res

    def _cmc_valid_on(self, day):
        self.ensure_one()
        return self.date_from <= day and (not self.date_to or day <= self.date_to)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for assignment in self:
            if assignment.date_to and assignment.date_to < assignment.date_from:
                raise ValidationError(self.env._("The end date of the assignment cannot be before its start date."))

    @api.constrains("center_id", "date_from", "date_to")
    def _check_overlap(self):
        # one read of every assignment of the centers, then the overlaps are looked for in memory
        everything = self.search(Domain("center_id", "in", self.center_id.ids))
        for center, group in everything.grouped("center_id").items():
            reached, holder = None, None
            for assignment in group.sorted(lambda a: (a.date_from, a.date_to or date.max)):
                if holder and assignment.date_from <= reached and (assignment in self or holder in self):
                    raise ValidationError(self.env._(
                        "The center %(center)s already belongs to %(responsibility)s in this period.",
                        # the first booked link is the one the center «already» belongs to
                        center=center.code or center.name, responsibility=min(holder, assignment, key=lambda a: a.id).responsibility_id.name,
                    ))
                end = assignment.date_to or date.max
                if reached is None or end > reached:
                    reached, holder = end, assignment


class CmcControllabilityException(models.Model):
    _name = "cmc.controllability.exception"
    _description = "Controllability Exception"
    _order = "responsibility_id, element_id"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    responsibility_id = fields.Many2one(
        "cmc.responsibility.center", string="Responsibility Center", required=True, ondelete="cascade", index=True,
        check_company=True,
    )
    element_id = fields.Many2one("cmc.cost.element", string="Nature", required=True, ondelete="cascade", check_company=True)
    controllable = fields.Boolean(string="Controllable")
    company_id = fields.Many2one(related="responsibility_id.company_id", store=True, index=True)

    _responsibility_element_uniq = models.UniqueIndex(
        "(responsibility_id, element_id)", "A responsibility center has one controllability exception per nature."
    )


class CmcResponsibilityCapital(models.Model):
    _name = "cmc.responsibility.capital"
    _inherit = ["cmc.month.mixin"]
    _description = "Invested Capital of a Responsibility Center"
    _order = "date desc"
    _check_company_auto = True

    responsibility_id = fields.Many2one("cmc.responsibility.center", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="responsibility_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="responsibility_id.currency_id")
    amount = fields.Monetary(string="Invested Capital")

    _responsibility_month_uniq = models.UniqueIndex(
        "(responsibility_id, date)", "Invested capital is typed once per month and responsibility center."
    )


class CmcResponsibilitySummary(models.TransientModel):
    _name = "cmc.responsibility.summary"
    _description = "Controllable Cost and ROI Report"

    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    line_ids = fields.One2many("cmc.responsibility.summary.line", "summary_id")

    def action_compute(self):
        self.ensure_one()
        # the record rules show each user his own responsibility centers
        resps = self.env["cmc.responsibility.center"].search([])
        figures = resps._cmc_responsibility_summary(self.date_from, self.date_to)
        self.line_ids = [
            fields.Command.create({"responsibility_id": resp.id, **figures[resp.id]}) for resp in resps
        ]
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Controllable Cost and ROI"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }


class CmcResponsibilitySummaryLine(models.TransientModel):
    _name = "cmc.responsibility.summary.line"
    _description = "Controllable Cost and ROI Report Line"

    summary_id = fields.Many2one("cmc.responsibility.summary", required=True, ondelete="cascade")
    responsibility_id = fields.Many2one("cmc.responsibility.center", required=True)
    responsibility_type = fields.Selection(related="responsibility_id.responsibility_type")
    owner_id = fields.Many2one(related="responsibility_id.owner_id")
    currency_id = fields.Many2one(related="responsibility_id.currency_id")
    controllable_cost = fields.Monetary()
    non_controllable_cost = fields.Monetary()
    revenue = fields.Monetary()
    result = fields.Monetary()
    invested_capital = fields.Monetary()
    roi = fields.Float(string="ROI")
    capital_warning = fields.Char()
