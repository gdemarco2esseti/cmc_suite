from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, format_date
from odoo.tools.misc import format_amount

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_range, month_start

CHARGE_METHODS = [("actual", "Actual cost"), ("dual_rate", "Dual rate"), ("reserved", "Reserved capacity"), ("price_list", "Price list")]
PRICE_CRITERIA = [
    ("full", "Full cost"), ("full_practical", "Full cost on practical capacity"), ("variable", "Variable cost"),
    ("cost_plus", "Full cost plus mark-up"), ("market", "Market"), ("negotiated", "Negotiated"),
]


class CmcPlanVersion(models.Model):
    _inherit = "cmc.plan.version"

    def _cmc_service_budget(self, provider, driver, date_from, date_to):
        """What a version says of a service center: {"fixed", "variable", "planned": {user center id: quantity}, "variable_rate"}.
        The planned use is the approved bookings, else the planned measures of the driver."""
        self.ensure_one()
        first, last = max(month_start(date_from), self.date_from), min(date_to, self.date_to)
        # why sudo: budget and bookings of one center, read to price its service; only the totals leave
        months = Domain("version_id", "=", self.id) & Domain("date", ">=", month_start(first)) & Domain("date", "<=", last)
        costs = defaultdict(float)
        for behavior, amount in self.env["cmc.budget.line"].sudo()._read_group(
            months & Domain("kind", "=", "cost") & Domain("center_id", "=", provider.id), ["behavior"], ["amount_company:sum"],
        ):
            costs[behavior] -= amount
        planned = self.env["cmc.capacity.booking"]._cmc_booked(self, provider, first, last)
        if not planned:
            quantities = self.env["cmc.measure.quantity"].sudo()._cmc_span_quantities(self.company_id, first, last, driver, self)
            planned = {center: quantity for (_driver, center), quantity in quantities.items() if center and center != provider.id and quantity}
        volume = sum(planned.values())
        return {"fixed": costs["fixed"], "variable": costs["variable"], "planned": planned, "variable_rate": costs["variable"] / volume if volume else 0.0}


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    cmc_monthly_practical_capacity = fields.Float(
        string="Monthly Practical Capacity", digits="Product Unit",
        help="In the unit of the service of the center. Used in the months without a capacity analysis.",
    )

    def _cmc_practical_capacity(self, date_from, date_to, company):
        """Practical capacity of a center in a span: its capacity analyses, else the monthly figure of the center."""
        self.ensure_one()
        # why sudo: one quantity of the center, whatever analyses the user may read
        analyses = self.env["cmc.capacity.analysis"].sudo().search([
            ("center_id", "=", self.id), ("company_id", "=", company.id), ("date_from", ">=", month_start(date_from)), ("date_to", "<=", month_end(date_to)),
        ])
        covered = {month for analysis in analyses for month in month_range(analysis.date_from, analysis.date_to)}
        left = len([month for month in month_range(date_from, date_to) if month not in covered])
        return sum(analyses.mapped("capacity_practical")) + left * self.cmc_monthly_practical_capacity


class CmcCapacityBooking(models.Model):
    _name = "cmc.capacity.booking"
    _description = "Planned Use / Capacity Booking"
    _inherit = ["mail.thread"]
    _order = "date_from desc, provider_id, user_id, id"
    _rec_name = "provider_id"
    _check_company_auto = True

    company_id = fields.Many2one(related="version_id.company_id", store=True, index=True)
    version_id = fields.Many2one(
        "cmc.plan.version", string="Version", required=True, ondelete="cascade", index=True, check_company=True, tracking=True,
        domain="[('version_type', 'in', ('budget', 'forecast', 'standard'))]",
    )
    provider_id = fields.Many2one(
        "account.analytic.account", string="Service Center", required=True, check_company=True, index=True, ondelete="restrict", tracking=True,
        domain="[('cmc_center_type', 'in', ('auxiliary', 'intermediate'))]",
    )
    user_id = fields.Many2one(
        "account.analytic.account", string="User Center", required=True, check_company=True, index=True, ondelete="restrict", tracking=True,
        domain="[('cmc_center_type', '!=', False)]",
    )
    date_from = fields.Date(string="From", required=True, default=lambda self: month_start(fields.Date.context_today(self)), tracking=True)
    date_to = fields.Date(string="To", required=True, default=lambda self: month_end(fields.Date.context_today(self)), tracking=True)
    quantity = fields.Float(string="Quantity per Month", required=True, digits="Product Unit", tracking=True)
    state = fields.Selection([("proposed", "Proposed"), ("approved", "Approved")], required=True, default="proposed", readonly=True, copy=False, tracking=True)

    _quantity_positive = models.Constraint("CHECK(quantity > 0)", "The booked quantity must be positive.")

    @api.constrains("date_from", "date_to")
    def _check_whole_months(self):
        for booking in self:
            if booking.date_from.day != 1 or booking.date_to != month_end(booking.date_to) or booking.date_to < booking.date_from:
                raise ValidationError(self.env._("A booking covers whole months: from the first day of a month to the last day of a month."))

    @api.constrains("provider_id", "user_id")
    def _check_not_self(self):
        if self.filtered(lambda booking: booking.provider_id == booking.user_id):
            raise ValidationError(self.env._("A center does not book its own capacity."))

    @api.constrains("provider_id", "user_id", "version_id", "date_from", "date_to")
    def _check_no_overlap(self):
        for booking in self:
            if self.search_count([
                ("id", "!=", booking.id), ("version_id", "=", booking.version_id.id), ("provider_id", "=", booking.provider_id.id),
                ("user_id", "=", booking.user_id.id), ("date_from", "<=", booking.date_to), ("date_to", ">=", booking.date_from),
            ], limit=1):
                raise ValidationError(self.env._(
                    "%(user)s already has a booking on %(provider)s in these months.", user=booking.user_id.display_name, provider=booking.provider_id.display_name,
                ))

    @api.model
    def _cmc_booked(self, version, provider, date_from, date_to):
        """{user center id: quantity} of the approved bookings in the span."""
        booked = defaultdict(float)
        # why sudo: the quantities price the service for every user of the center
        for booking in self.sudo().search([
            ("version_id", "=", version.id), ("provider_id", "=", provider.id), ("state", "=", "approved"),
            ("date_from", "<=", date_to), ("date_to", ">=", date_from),
        ]):
            months = len(month_range(max(booking.date_from, month_start(date_from)), min(booking.date_to, date_to)))
            booked[booking.user_id.id] += booking.quantity * months
        return dict(booked)

    def _cmc_is_controller(self):
        return self.env.su or self.env.user.has_group("cmc_base.group_cmc_manager")

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("state", "proposed") != "proposed" for vals in vals_list):
            raise UserError(self.env._("A booking starts as a proposal: approve it with the button."))
        return super().create(vals_list)

    def write(self, vals):
        figures = vals.keys() & {"version_id", "provider_id", "user_id", "date_from", "date_to", "quantity"}
        if "state" in vals and not self._cmc_is_controller():
            raise AccessError(self.env._("Only the Controller approves or reopens a booking."))
        if figures and self.filtered(lambda booking: booking.state == "approved"):
            raise UserError(self._cmc_locked_message())
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_approved(self):
        if self.filtered(lambda booking: booking.state == "approved"):
            raise UserError(self._cmc_locked_message())

    def _cmc_locked_message(self):
        if self.filtered(lambda booking: booking.state == "approved" and booking.date_from <= fields.Date.context_today(booking)):
            return self.env._("The booking is approved for a period already started: ask the Controller for a revision.")
        return self.env._("The booking is approved: ask the Controller to reopen it.")

    def action_approve(self):
        if not self._cmc_is_controller():
            raise AccessError(self.env._("Only the Controller approves or reopens a booking."))
        for (version, provider), bookings in self.grouped(lambda booking: (booking.version_id, booking.provider_id)).items():
            others = self.search([("version_id", "=", version.id), ("provider_id", "=", provider.id), ("state", "=", "approved")])
            for month in sorted({month for booking in bookings for month in month_range(booking.date_from, booking.date_to)}):
                capacity = provider._cmc_practical_capacity(month, month_end(month), version.company_id)
                booked = sum((bookings | others).filtered(lambda b, month=month: b.date_from <= month <= b.date_to).mapped("quantity"))
                # a center with no known capacity has no limit to check; the reserved capacity charge asks for it
                if capacity and float_compare(booked, capacity, precision_digits=4) > 0:
                    raise UserError(self.env._(
                        "The bookings (%(booked)g) exceed the practical capacity of %(center)s (%(capacity)g) in the month of %(month)s.",
                        booked=booked, capacity=capacity, center=provider.code or provider.name, month=format_date(self.env, month),
                    ))
        self.write({"state": "approved"})

    def action_reopen(self):
        self.write({"state": "proposed"})

    def _cmc_perimeter_center(self):
        return self.user_id

    def _cmc_perimeter_job(self):
        return False


class CmcClosingRule(models.Model):
    _inherit = "cmc.closing.rule"

    charge_method = fields.Selection(CHARGE_METHODS, required=True, default="actual", tracking=True)
    charge_version_id = fields.Many2one(
        "cmc.plan.version", string="Rates From", check_company=True, tracking=True, domain="[('version_type', 'in', ('budget', 'standard')), ('state', '=', 'done')]",
        help="Version the fixed budget and the variable rate are read from.",
    )
    budget_fixed = fields.Float(string="Fixed Budget", compute="_compute_service_budget", digits=(16, 2), help="Of the months of the validity inside the version.")
    budget_variable_rate = fields.Float(string="Variable Rate", compute="_compute_service_budget", digits=(16, 4))

    @api.depends("charge_version_id", "provider_id", "driver_id", "date_from", "date_to", "charge_method")
    def _compute_service_budget(self):
        for rule in self:
            budget = {}
            if rule.charge_version_id and rule.provider_id and rule.driver_id and rule.date_from:
                budget = rule.charge_version_id._cmc_service_budget(rule.provider_id, rule.driver_id, rule.date_from, rule.date_to or rule.charge_version_id.date_to)
            rule.budget_fixed = budget.get("fixed", 0.0)
            rule.budget_variable_rate = budget.get("variable_rate", 0.0)

    @api.constrains("charge_method", "charge_version_id", "provider_id", "structure")
    def _check_charge_version(self):
        for rule in self.filtered(lambda rule: rule.charge_method != "actual"):
            if rule.structure != "centers":
                raise ValidationError(self.env._("A set price charges the centers: use the three stages."))
            if rule.charge_method == "price_list":
                continue
            # why sudo: a presence test on the budget of the center
            found = {behavior for (behavior,) in self.env["cmc.budget.line"].sudo()._read_group(
                [("version_id", "=", rule.charge_version_id.id), ("kind", "=", "cost"), ("center_id", "=", rule.provider_id.id), ("figure", "!=", 0)], ["behavior"],
            )} if rule.charge_version_id.version_type in ("budget", "standard") else set()
            if found != {"fixed", "variable"}:
                raise ValidationError(self.env._(
                    "This way of charging needs a Budget or Standard version with the costs of %s split into fixed and variable.",
                    rule.provider_id.code or rule.provider_id.name,
                ))


class CmcClosingQuota(models.Model):
    _inherit = "cmc.closing.quota"

    planned_value = fields.Float(string="Planned Use", digits=(16, 4))
    unit_price = fields.Float(digits=(16, 4), help="Price list price, or variable rate of the dual rate.")
    amount_fixed = fields.Monetary(string="Fixed Share", compute="_compute_amount_fixed")

    @api.depends("amount", "amount_variable")
    def _compute_amount_fixed(self):
        for quota in self:
            quota.amount_fixed = quota.amount - quota.amount_variable


class CmcClosingTariff(models.Model):
    _name = "cmc.closing.tariff"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Closing: Center at a Set Price"
    _order = "run_id, id"
    _rec_name = "provider_id"

    run_id = fields.Many2one("cmc.closing.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    date_from = fields.Date(related="run_id.date_from", store=True)
    provider_id = fields.Many2one("account.analytic.account", string="Service Center", required=True, index=True, ondelete="restrict")
    charge_method = fields.Selection(CHARGE_METHODS, readonly=True)
    version_id = fields.Many2one("cmc.plan.version", ondelete="restrict")
    price_list_id = fields.Many2one("cmc.internal.price", ondelete="restrict")
    driver_id = fields.Many2one("cmc.cost.driver", string="Base", ondelete="restrict")
    quantity = fields.Float(string="Actual Use", digits=(16, 4))
    price = fields.Float(digits=(16, 4))
    variable_rate = fields.Float(digits=(16, 4))
    budget_fixed = fields.Monetary(string="Fixed Budget")
    authorized_variable = fields.Monetary(help="Variable rate x actual use.")
    spent_fixed = fields.Monetary(help="Actual fixed cost, what the other centers charge included.")
    spent_variable = fields.Monetary()
    charged = fields.Monetary()
    unbooked_quantity = fields.Float(string="Unbooked Capacity", digits=(16, 4))
    unbooked_amount = fields.Monetary(string="Cost of Unbooked Capacity")
    retained = fields.Monetary(compute="_compute_retained", store=True, help="Spent - charged: positive = not absorbed, negative = over-absorbed. It stays on the center.")
    variance_fixed = fields.Monetary(string="Fixed Spending Variance", compute="_compute_retained", store=True, help="Positive = unfavourable.")
    variance_variable = fields.Monetary(string="Variable Spending Variance", compute="_compute_retained", store=True, help="Positive = unfavourable.")

    @api.depends("spent_fixed", "spent_variable", "charged", "budget_fixed", "authorized_variable", "charge_method")
    def _compute_retained(self):
        for row in self:
            row.retained = row.spent_fixed + row.spent_variable - row.charged
            # a price list has no authorized spending: the whole difference is the result of the center
            has_budget = row.charge_method in ("dual_rate", "reserved")
            row.variance_fixed = row.spent_fixed - row.budget_fixed if has_budget else 0.0
            row.variance_variable = row.spent_variable - row.authorized_variable if has_budget else 0.0

    def _cmc_perimeter_center(self):
        return self.provider_id

    def _cmc_perimeter_job(self):
        return False


class CmcInternalPrice(models.Model):
    _name = "cmc.internal.price"
    _description = "Internal Service Price"
    _inherit = ["mail.thread"]
    _order = "provider_id, date_from desc, id"
    _rec_name = "provider_id"
    _check_company_auto = True

    # what the manager of the service center may propose; every other field belongs to the Controller
    _cmc_proposal_fields = frozenset(("market_price", "market_source", "market_date", "negotiated_price", "negotiated_agreement"))

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    provider_id = fields.Many2one(
        "account.analytic.account", string="Service Center", required=True, check_company=True, index=True, ondelete="restrict", tracking=True,
        domain="[('cmc_center_type', 'in', ('auxiliary', 'intermediate'))]",
    )
    driver_id = fields.Many2one("cmc.cost.driver", string="Unit of Service", required=True, check_company=True, tracking=True)
    date_from = fields.Date(string="Valid From", required=True, tracking=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string="Valid To", required=True, tracking=True, default=lambda self: fields.Date.context_today(self).replace(month=12, day=31))
    version_id = fields.Many2one(
        "cmc.plan.version", string="Computed From", required=True, check_company=True, tracking=True, domain="[('version_type', 'in', ('budget', 'standard')), ('state', '=', 'done')]",
    )
    criterion = fields.Selection(PRICE_CRITERIA, string="Price Criterion", required=True, default="full", tracking=True)
    include_received = fields.Boolean(
        string="Include Charges Received", default=True,
        help="The full cost holds what the other centers charge, when a closing of the version is computed for every month of the validity.",
    )
    markup_percent = fields.Float(string="Mark-up %", tracking=True)
    market_price = fields.Float(digits=(16, 4), tracking=True)
    market_source = fields.Char(tracking=True)
    market_date = fields.Date()
    negotiated_price = fields.Float(digits=(16, 4), tracking=True)
    negotiated_agreement = fields.Char(string="Agreement", tracking=True)
    negotiated_approved_by_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False, tracking=True)
    # figures written by Compute Price
    full_price = fields.Float(readonly=True, copy=False, digits=(16, 6))
    practical_price = fields.Float(string="Price on Practical Capacity", readonly=True, copy=False, digits=(16, 6))
    variable_rate = fields.Float(string="Variable Price", readonly=True, copy=False, digits=(16, 6))
    volume = fields.Float(string="Planned Volume", readonly=True, copy=False, digits="Product Unit")
    price_note = fields.Char(string="Cost Read", readonly=True, copy=False)
    computed_on = fields.Datetime(readonly=True, copy=False)
    price = fields.Float(string="Applied Price", compute="_compute_price", store=True, digits=(16, 6), tracking=True)
    difference = fields.Float(string="Internal - External", compute="_compute_difference", digits=(16, 4))
    difference_percent = fields.Float(string="Difference %", compute="_compute_difference", digits=(16, 2))
    difference_total = fields.Monetary(string="Difference on the Volume", compute="_compute_difference")
    price_warning = fields.Char(compute="_compute_difference")

    @api.constrains("criterion", "market_price", "market_source")
    def _check_market(self):
        if self.filtered(lambda rec: rec.criterion == "market" and (rec.market_price <= 0 or not (rec.market_source or "").strip())):
            raise ValidationError(self.env._("For the market criterion indicate the market price and its source."))

    @api.constrains("criterion", "markup_percent")
    def _check_markup(self):
        if self.filtered(lambda rec: rec.markup_percent < 0):
            raise ValidationError(self.env._("Indicate a mark-up greater than or equal to zero."))

    @api.constrains("criterion", "negotiated_price")
    def _check_negotiated(self):
        if self.filtered(lambda rec: rec.negotiated_price < 0 or (rec.criterion == "negotiated" and not rec.negotiated_price)):
            raise ValidationError(self.env._("Indicate the negotiated price."))

    @api.constrains("provider_id", "driver_id", "company_id", "date_from", "date_to")
    def _check_no_overlap(self):
        for rec in self:
            if rec.date_to < rec.date_from:
                raise ValidationError(self.env._("The end of the validity cannot precede its start."))
            if self.search_count([
                ("id", "!=", rec.id), ("provider_id", "=", rec.provider_id.id), ("driver_id", "=", rec.driver_id.id), ("company_id", "=", rec.company_id.id),
                ("date_from", "<=", rec.date_to), ("date_to", ">=", rec.date_from),
            ], limit=1):
                raise ValidationError(self.env._("The center %s already has a price for this service in the period.", rec.provider_id.display_name))

    def write(self, vals):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager") and vals.keys() - self._cmc_proposal_fields:
            raise AccessError(self.env._("The manager of a center proposes the negotiated price and the external one; the rest belongs to the Controller."))
        if (not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager") and vals.keys() & {"market_price", "market_source", "market_date"}
                and self.filtered(lambda price: price.criterion == "market")):
            raise AccessError(self.env._("With the market criterion the external price is the applied one: only the Controller changes it."))
        if vals.keys() & {"negotiated_price", "negotiated_agreement"}:
            # why sudo: the approval falls with the price it was given to, whoever changes it
            self.sudo().filtered("negotiated_approved_by_id").negotiated_approved_by_id = False
        return super().write(vals)

    def _cmc_costs(self):
        """(fixed, variable, planned volume, practical capacity, note) of the center in the months of the validity."""
        self.ensure_one()
        version, provider = self.version_id, self.provider_id
        first, last = max(self.date_from, version.date_from), min(self.date_to, version.date_to)
        if last < first:
            raise UserError(self.env._("The version %s does not cover the validity of the price.", version.name))
        budget = version._cmc_service_budget(provider, self.driver_id, first, last)
        fixed, variable, note = budget["fixed"], budget["variable"], self.env._("Own costs of the center")
        if self.include_received:
            # why sudo: two figures of the center in the closings of the version
            runs = self.env["cmc.closing.run"].sudo().search([
                ("version_id", "=", version.id), ("state", "=", "done"), ("date_from", ">=", month_start(first)), ("date_to", "<=", month_end(last)),
            ])
            months = [month for run in runs for month in month_range(run.date_from, run.date_to)]
            if sorted(months) == month_range(first, last):
                lines = runs.line_ids.filtered(lambda line: line.center_id == provider)
                variable = sum(lines.mapped("cost_initial_variable")) + sum(lines.mapped("cost_received_variable"))
                fixed = sum(lines.mapped("cost_initial")) + sum(lines.mapped("cost_received")) - variable
                note = self.env._("Own costs and charges received, from the closings of the version")
        # the capacity of the months the version has costs for: a budget filled for a quarter is not divided by a year
        months = self.env["cmc.budget.line"].sudo()._read_group(  # why sudo: only the months of the costs of the center
            [("version_id", "=", version.id), ("kind", "=", "cost"), ("center_id", "=", provider.id), ("date", ">=", month_start(first)), ("date", "<=", last)],
            ["date:month"],
        )
        capacity = sum(provider._cmc_practical_capacity(month, month_end(month), self.company_id) for (month,) in months)
        return fixed, variable, sum(budget["planned"].values()), capacity, note

    def action_compute_price(self):
        for rec in self:
            fixed, variable, volume, capacity, note = rec._cmc_costs()
            if not volume:
                raise UserError(self.env._("The version %(version)s has no planned use of %(center)s.", version=rec.version_id.name, center=rec.provider_id.display_name))
            if rec.criterion == "full_practical" and not capacity:
                raise UserError(self.env._("Indicate the practical capacity of %s.", rec.provider_id.display_name))
            rec.write({
                "full_price": (fixed + variable) / volume, "practical_price": fixed / capacity + variable / volume if capacity else 0.0,
                "variable_rate": variable / volume, "volume": volume, "price_note": note, "computed_on": fields.Datetime.now(),
            })

    def action_approve_negotiated(self):
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only the Controller approves a negotiated price."))
        self.write({"negotiated_approved_by_id": self.env.uid})

    def _cmc_prices(self):
        """{criterion: price}, the six of them."""
        self.ensure_one()
        return {
            "full": self.full_price, "full_practical": self.practical_price, "variable": self.variable_rate,
            "cost_plus": self.full_price * (1 + self.markup_percent / 100), "market": self.market_price, "negotiated": self.negotiated_price,
        }

    @api.depends("criterion", "full_price", "practical_price", "variable_rate", "markup_percent", "market_price", "negotiated_price")
    def _compute_price(self):
        for rec in self:
            rec.price = rec._cmc_prices().get(rec.criterion, 0.0)

    @api.depends("price", "market_price", "volume", "company_id.cmc_internal_price_threshold")
    def _compute_difference(self):
        for rec in self:
            rec.difference = rec.price - rec.market_price if rec.market_price else 0.0
            rec.difference_percent = rec.difference / rec.market_price * 100 if rec.market_price else 0.0
            rec.difference_total = rec.difference * rec.volume
            over = float_compare(rec.difference_percent, rec.company_id.cmc_internal_price_threshold, precision_digits=2) > 0
            rec.price_warning = self.env._(
                "The internal price of %(center)s exceeds the external price by %(percent).2f%%.",
                center=rec.provider_id.code or rec.provider_id.name, percent=rec.difference_percent,
            ) if over else False

    @api.model
    def _cmc_for(self, run, rule):
        """The price list a closing applies to a center."""
        # why sudo: the price is public inside the company, the run may be computed by who does not manage the lists
        found = self.sudo().search([
            ("provider_id", "=", rule.provider_id.id), ("driver_id", "=", rule.driver_id.id), ("company_id", "=", run.company_id.id),
            ("date_from", "<=", run.date_from), ("date_to", ">=", run.date_to),
        ], limit=1)
        if not found:
            raise UserError(self.env._("The center %s has no internal price for the whole period of the run.", rule.provider_id.display_name))
        return found

    def _cmc_charge_price(self):
        self.ensure_one()
        if self.criterion == "negotiated" and not self.negotiated_approved_by_id:
            raise UserError(self.env._(
                "The negotiated price of %(center)s (%(price)s per %(unit)s) is not approved by the Controller.",
                center=self.provider_id.code or self.provider_id.name, price=format_amount(self.env, self.negotiated_price, self.currency_id), unit=self.driver_id.name,
            ))
        if not self.price:
            raise UserError(self.env._("Compute the internal price of %s first.", self.provider_id.display_name))
        return self.price

    def action_compare_criteria(self):
        self.ensure_one()
        wizard = self.env["cmc.internal.price.compare"].create({"price_id": self.id})
        wizard._cmc_fill()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Compare Criteria"), "res_model": wizard._name, "res_id": wizard.id, "view_mode": "form", "target": "new",
        }

    def _cmc_perimeter_center(self):
        return self.provider_id

    def _cmc_perimeter_job(self):
        return False


class CmcInternalPriceCompare(models.TransientModel):
    _name = "cmc.internal.price.compare"
    _description = "Compare Price Criteria"

    price_id = fields.Many2one("cmc.internal.price", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="price_id.currency_id")
    source = fields.Char(readonly=True)
    line_ids = fields.One2many("cmc.internal.price.compare.line", "wizard_id")

    def _cmc_fill(self):
        """The charges of each criterion on the use of the last closing, else on the planned one."""
        self.ensure_one()
        price = self.price_id
        # why sudo: quantities used by the centers, for the Controller and Direction
        run = self.env["cmc.closing.run"].sudo().search([
            ("company_id", "=", price.company_id.id), ("state", "=", "done"), ("version_id", "=", False), ("quota_ids.provider_id", "=", price.provider_id.id),
            ("date_from", ">=", price.date_from), ("date_to", "<=", price.date_to),
        ], order="date_to desc, id desc", limit=1)
        quotas = run.quota_ids.filtered(lambda quota: quota.kind == "closing" and quota.provider_id == price.provider_id and quota.receiver_id)
        if quotas:
            used, source = {quota.receiver_id.id: quota.base_value for quota in quotas}, self.env._("Actual use of %s", run.name)
        else:
            version = price.version_id
            used = version._cmc_service_budget(price.provider_id, price.driver_id, max(price.date_from, version.date_from), min(price.date_to, version.date_to))["planned"]
            source = self.env._("Planned use of %s", version.name)
        currency = price.currency_id
        self.write({"source": source, "line_ids": [(5, 0, 0)] + [
            (0, 0, {
                "center_id": center, "quantity": quantity,
                **{name: currency.round(value * quantity) for name, value in price._cmc_prices().items()},
            })
            for center, quantity in used.items()
        ]})


class CmcInternalPriceCompareLine(models.TransientModel):
    _name = "cmc.internal.price.compare.line"
    _description = "Compare Price Criteria: User Center"

    wizard_id = fields.Many2one("cmc.internal.price.compare", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="User Center")
    quantity = fields.Float()
    full = fields.Monetary(string="Full Cost")
    full_practical = fields.Monetary(string="On Practical Capacity")
    variable = fields.Monetary(string="Variable Cost")
    cost_plus = fields.Monetary(string="Cost Plus")
    market = fields.Monetary()
    negotiated = fields.Monetary()


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_internal_price_threshold = fields.Float(
        string="Internal Price Warning %", default=5.0, help="An internal price that exceeds the external one by more than this share is flagged.",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_internal_price_threshold = fields.Float(related="company_id.cmc_internal_price_threshold", readonly=False)
