from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_quality_check import month_label
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

# why an object(): it cannot travel over RPC, so only action_approve can write the state of an approved rate
APPROVE_STATE = object()


class CmcLabourRate(models.Model):
    _name = "cmc.labour.rate"
    _inherit = ["cmc.month.mixin"]
    _description = "Center Labour Rate"
    _order = "date desc, center_id"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", required=True, index=True, check_company=True)
    personnel_cost = fields.Monetary(help="Personnel cost of the center in the month.")
    practical_hours = fields.Float(help="Practical capacity of the center in the month, in hours.")
    version_id = fields.Many2one(
        "cmc.plan.version", string="Base Version", readonly=True, check_company=True, index="btree_not_null",
        help="The Budget version the personnel cost comes from; empty when it is the actual of the month.",
    )
    hourly_rate = fields.Float(compute="_compute_hourly_rate", store=True, digits=(16, 4))
    state = fields.Selection([("proposed", "Proposed"), ("approved", "Approved")], default="proposed", required=True, readonly=True, copy=False)

    _center_month_uniq = models.UniqueIndex(
        "(company_id, center_id, date)", "A center has one labour rate per month."
    )

    @api.depends("personnel_cost", "practical_hours")
    def _compute_hourly_rate(self):
        for rate in self:
            rate.hourly_rate = rate.personnel_cost / rate.practical_hours if rate.practical_hours else 0.0

    @api.constrains("practical_hours")
    def _check_practical_hours(self):
        if any(rate.practical_hours <= 0 for rate in self):
            raise ValidationError(self.env._("The practical hours of a labour rate must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        # why: separation of duties (AD-134), only action_approve (Controller) approves; create(state="approved") is refused, not downgraded
        if not self.env.su and any(vals.get("state", "proposed") != "proposed" for vals in vals_list):
            raise UserError(self.env._("A labour rate is created as proposed: only the Controller approves it."))
        return super().create(vals_list)

    def write(self, vals):
        # why: the readonly flag only binds the UI; without this an Analyst approves his own rate through write()
        if "state" in vals and not self.env.su and self.env.context.get("cmc_labour_rate_state") is not APPROVE_STATE:
            raise AccessError(self.env._("Only the Controller approves a labour rate."))
        if self.env.context.get("cmc_labour_rate_state") is not APPROVE_STATE and self.filtered(lambda r: r.state == "approved"):
            raise UserError(self.env._("An approved labour rate is locked: the transfers read it."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda r: r.state == "approved"):
            raise UserError(self.env._("An approved labour rate is locked: the transfers read it."))
        return super().unlink()

    # ---- proposal (FS-0107 AC-03) -------------------------------------------

    @api.model
    def _cmc_propose_rates(self, company, month):
        """(proposed rates, warnings) of the month: personnel cost of each center over its practical hours."""
        self.check_access("create")
        month = month_start(month)
        practical = self._cmc_practical_hours(company, month)
        # why sudo: only the ids of the centers of the employees leave this read
        rows = self.env["hr.employee"].sudo()._read_group(
            [("company_id", "=", company.id), ("cmc_center_id", "!=", False)], ["cmc_center_id"]
        )
        centers = self.env["account.analytic.account"].browse({center.id for (center,) in rows} | practical.keys())
        version = self.env["cmc.plan.version"]
        if company.cmc_labour_rate_base == "budget":
            version = self._cmc_budget_base(company, month)
            if not version:
                return self.browse(), [self.env._(
                    "No approved Budget version covers %(month)s: no labour rate proposed.", month=month_label(self.env, month),
                )]
        warnings = [
            self.env._(
                "%(center)s has no practical capacity for %(month)s: no labour rate proposed.",
                center=center.code or center.display_name, month=month_label(self.env, month),
            )
            for center in centers if not practical.get(center.id)
        ]
        centers = centers.filtered(lambda center: practical.get(center.id))
        if not centers:
            return self.browse(), warnings
        costs = self._cmc_personnel_costs(company, month, centers, version)
        existing = {
            rate.center_id.id: rate
            for rate in self.search([("company_id", "=", company.id), ("center_id", "in", centers.ids), ("date", "=", month)])
        }
        rates, vals_list = self.browse(), []
        for center in centers:
            # a rate of zero, once approved, would value the hours of the center at nothing (DL-216)
            if company.currency_id.compare_amounts(costs.get(center.id, 0.0), 0.0) <= 0:
                warnings.append(self.env._(
                    "%(center)s has no personnel cost for %(month)s: no labour rate proposed.",
                    center=center.code or center.display_name, month=month_label(self.env, month),
                ))
                continue
            vals = {"personnel_cost": costs[center.id], "practical_hours": practical[center.id], "version_id": version.id}
            rate = existing.get(center.id)
            if not rate:
                vals_list.append({"company_id": company.id, "center_id": center.id, "date": month, **vals})
            elif rate.state == "proposed":
                rate.write(vals)
                rates |= rate
        return rates | self.create(vals_list), warnings

    @api.model
    def _cmc_practical_hours(self, company, month):
        """{center id: practical hours of the month}, each analysis covering it spread over its months."""
        hours = {}
        for analysis in self.env["cmc.capacity.analysis"].search_fetch(
            [("company_id", "=", company.id), ("date_from", "<=", month), ("date_to", ">=", month_end(month))],
            ["center_id", "date_from", "date_to", "capacity_practical"],
        ):
            start, end = analysis.date_from, analysis.date_to
            months = (end.year - start.year) * 12 + end.month - start.month + 1
            hours[analysis.center_id.id] = hours.get(analysis.center_id.id, 0.0) + analysis.capacity_practical / months
        return hours

    @api.model
    def _cmc_budget_base(self, company, month):
        return self.env["cmc.plan.version"].search([
            ("company_id", "=", company.id), ("version_type", "=", "budget"), ("state", "=", "done"), ("is_reference", "=", True),
            ("date_from", "<=", month_end(month)), ("date_to", ">=", month),
        ], order="date_from desc, id desc", limit=1)

    @api.model
    def _cmc_personnel_costs(self, company, month, centers, version):
        """{center id: personnel cost (positive)}: from the Budget `version`, else from the actual of the month."""
        personnel = Domain("cmc_economic_class", "=", "personnel")
        if version:
            rows = self.env["cmc.budget.line"]._read_group(
                Domain("version_id", "=", version.id) & Domain("kind", "=", "cost") & Domain("center_id", "in", centers.ids)
                & Domain("date", "=", month) & Domain("element_id", "any", personnel),
                ["center_id"], ["amount_company:sum"],
            )
            return {center.id: -amount for center, amount in rows}
        legs = self.env["account.analytic.line"]._cmc_transfer_leg_domain()
        return centers._cmc_cost_groups(
            month, month_end(month), company=company, extra_domain=Domain("cmc_cost_element_id", "any", personnel) & ~Domain(legs),
        )

    def action_approve(self):
        if not (self.env.su or self.env.user.has_group("cmc_base.group_cmc_manager")):
            raise AccessError(self.env._("Only the Controller approves a labour rate."))
        self.with_context(cmc_labour_rate_state=APPROVE_STATE).write({"state": "approved"})
        return True
