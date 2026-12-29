from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_closing import CmcClosingRun as BaseClosingRun
from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcClosingRun(models.Model):
    _inherit = "cmc.closing.run"

    _cmc_input_fields = (*BaseClosingRun._cmc_input_fields, "allocation_basis", "gpk_version_id")
    _cmc_result_fields = (*BaseClosingRun._cmc_result_fields, "tariff_ids")

    allocation_basis = fields.Selection(
        [("actual", "Actual cost"), ("dual_rate", "Dual rate (GPK)")], required=True, default="actual",
        help="Dual rate charges the fixed budget on planned usage and the variable budget on actual usage; "
        "the difference to the actual cost stays on the support center.",
    )
    gpk_version_id = fields.Many2one(
        "cmc.plan.version", string="Budget Version", check_company=True,
        domain="[('version_type', 'in', ('budget', 'forecast')), ('state', '=', 'done')]",
    )

    tariff_ids = fields.One2many("cmc.closing.tariff", "run_id", string="Set-price Centers")

    @api.constrains("allocation_basis", "gpk_version_id")
    def _check_gpk_version(self):
        for run in self.filtered(lambda r: r.allocation_basis == "dual_rate"):
            if run.gpk_version_id.version_type not in ("budget", "forecast"):
                raise ValidationError(self.env._("A dual rate closing needs a budget or forecast version."))

    def _cmc_own_cells(self, centers):
        """A closing of a plan version reads the cost lines of that version instead of the booked ones."""
        if not self.version_id:
            return super()._cmc_own_cells(centers)
        cells = defaultdict(lambda: [0.0, 0.0])
        # why sudo: a certified figure must not depend on who presses Compute; aggregates of the run version only
        for center, element, behavior, amount in self.env["cmc.budget.line"].sudo()._read_group(
            Domain([
                ("version_id", "=", self.version_id.id), ("kind", "=", "cost"), ("center_id", "in", centers.ids),
                ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to),
            ]),
            ["center_id", "element_id", "behavior"], ["amount_company:sum"],
        ):
            cell = cells[center.id, element.id]
            cell[0] -= amount
            if behavior == "variable":
                cell[1] -= amount
        return cells

    def _cmc_set_charges(self, to_close, bases, warnings):
        charges = super()._cmc_set_charges(to_close, bases, warnings)
        rules = self.env["cmc.closing.rule"].union(*(base["rule"] for base in bases.values())).filtered(lambda rule: rule.charge_method != "actual")
        for rule in rules:
            charges[rule.provider_id.id] = {key: (row["amount"], row["variable"]) for key, row in self._cmc_rule_charges(rule, bases, warnings)["users"].items()}
        if self.allocation_basis == "dual_rate" and self._cmc_method()[0] == "direct":
            # the dual rate of the whole run: only the centers without a way of charging of their own
            given, variable = self._cmc_gpk_charges(to_close.filtered(lambda c: c.id not in charges))
            charges.update({provider: {key: (amount, variable[provider][key]) for key, amount in shares.items()} for provider, shares in given.items()})
        return charges

    def _cmc_rule_charges(self, rule, bases, warnings=None):
        """FS-0204, FS-0205: what the users of a center pay with its dual rate, reserved capacity or price list.
        {"users": {center id: {amount, variable, planned, actual}}, "fixed", "rate", "price", "unbooked", "unbooked_quantity"}."""
        currency, provider = self.company_id.currency_id, rule.provider_id
        actual = {key: value for key, value in bases[provider.id]["values"].items() if value}
        if rule.charge_method == "price_list":
            price_list = self.env["cmc.internal.price"]._cmc_for(self, rule)
            price, rate = price_list._cmc_charge_price(), price_list.variable_rate
            users = {}
            for key, quantity in actual.items():
                amount = currency.round(price * quantity)
                users[key] = {"amount": amount, "variable": min(amount, currency.round(rate * quantity)), "planned": 0.0, "actual": quantity}
            return {"users": users, "fixed": 0.0, "rate": rate, "price": price, "unbooked": 0.0, "unbooked_quantity": 0.0, "list": price_list}
        version = rule.charge_version_id
        budget = version._cmc_service_budget(provider, rule.driver_id, self.date_from, self.date_to)
        planned = budget["planned"]
        rate, unbooked, unbooked_quantity = budget["variable_rate"], 0.0, 0.0
        if not planned:
            raise UserError(self.env._(
                "The version %(version)s has no approved planned use of %(center)s in %(period)s: its fixed costs cannot be charged.",
                version=version.name, center=self._cmc_label(provider), period=self._cmc_period_label(),
            ))
        weights = dict(planned)
        if rule.charge_method == "reserved":
            capacity = provider._cmc_practical_capacity(self.date_from, self.date_to, self.company_id)
            if float_compare(capacity, sum(planned.values()), precision_digits=4) < 0:
                raise UserError(self.env._(
                    "The bookings (%(booked)g %(unit)s) exceed the practical capacity of %(center)s (%(capacity)g %(unit)s).",
                    booked=sum(planned.values()), capacity=capacity, unit=rule.driver_id.uom_id.name or "", center=self._cmc_label(provider),
                ))
            unbooked_quantity = capacity - sum(planned.values())
            weights[False] = unbooked_quantity
        fixed = self._cmc_share(budget["fixed"], weights)
        unbooked = fixed.pop(False, 0.0)
        users = {}
        for key in {**planned, **actual}:
            variable = currency.round(rate * actual.get(key, 0.0))
            users[key] = {"amount": currency.round(fixed.get(key, 0.0) + variable), "variable": variable, "planned": planned.get(key, 0.0), "actual": actual.get(key, 0.0)}
            if warnings is not None and key not in planned:
                warnings.append(self.env._(
                    "The center %(user)s has %(quantity)g %(driver)s of %(center)s but no planned use: it receives the variable share only.",
                    user=self._cmc_label(self.env["account.analytic.account"].browse(key)), quantity=actual[key], driver=rule.driver_id.name,
                    center=self._cmc_label(provider),
                ))
        return {"users": users, "fixed": budget["fixed"], "rate": rate, "price": 0.0, "unbooked": unbooked, "unbooked_quantity": unbooked_quantity,
                "list": self.env["cmc.internal.price"]}

    def _cmc_closing_quotas(self, solution):
        vals = super()._cmc_closing_quotas(solution)
        details = {}
        for provider in solution["charges"]:
            rule = solution["bases"].get(provider, {}).get("rule")
            if rule and rule.charge_method != "actual":
                details[provider] = self._cmc_rule_charges(rule, solution["bases"])
        for quota in vals:
            detail = details.get(quota["provider_id"])
            if detail:
                user = detail["users"][quota["receiver_id"]]
                quota.update(planned_value=user["planned"], unit_price=detail["price"] or detail["rate"])
        self._cmc_store_tariffs(solution, details)
        return vals

    def _cmc_store_tariffs(self, solution, details):
        """What each center charged at a set price spent, was allowed to spend and keeps."""
        currency = self.company_id.currency_id
        rows = []
        for provider, detail in details.items():
            rule = solution["bases"][provider]["rule"]
            spent = solution["initial"].get(provider, 0.0) + sum(shares.get(provider, 0.0) for shares in solution["flows"].values())
            spent_variable = solution["initial_variable"].get(provider, 0.0) + sum(shares.get(provider, 0.0) for shares in solution["flows_variable"].values())
            quantity = sum(user["actual"] for user in detail["users"].values())
            charged = sum(user["amount"] for user in detail["users"].values())
            rows.append({
                "run_id": self.id, "provider_id": provider, "charge_method": rule.charge_method, "version_id": rule.charge_version_id.id,
                "price_list_id": detail["list"].id, "driver_id": rule.driver_id.id, "variable_rate": detail["rate"], "price": detail["price"], "quantity": quantity,
                "budget_fixed": detail["fixed"], "spent_fixed": currency.round(spent - spent_variable), "spent_variable": currency.round(spent_variable),
                "authorized_variable": currency.round(detail["rate"] * quantity), "charged": currency.round(charged),
                "unbooked_quantity": detail["unbooked_quantity"], "unbooked_amount": detail["unbooked"],
            })
        self.env["cmc.closing.tariff"].create(rows)

    def _cmc_compute(self):
        if self.allocation_basis == "dual_rate" and self.method != "direct":
            raise UserError(self.env._("The dual rate basis works with the direct method only: choose the direct method or the actual cost basis."))
        origins = self.env["cmc.closing.rule"]._cmc_valid_for(self).filtered(lambda rule: rule.charge_method in ("dual_rate", "reserved")).charge_version_id
        if self.allocation_basis == "dual_rate":
            origins |= self.gpk_version_id
        if origins:
            # raises unless the version is approved; locks it against a reset while this closing is computed
            self._cmc_record_usage(origins)
        return super()._cmc_compute()

    def _cmc_residual_allowed(self, line):
        return self.allocation_basis == "dual_rate" or line.center_id in self.tariff_ids.provider_id or super()._cmc_residual_allowed(line)

    def _cmc_gpk_charges(self, to_close):
        """({provider id: {receiver id: charge}}, same shape for its variable part): per pool, fixed budget x
        planned share + variable budget rate x actual service."""
        version, company = self.gpk_version_id, self.company_id
        pools = defaultdict(lambda: {"fixed": 0.0, "variable": 0.0})
        for provider, driver, behavior, amount in self.env["cmc.budget.line"]._read_group(
            Domain([
                ("version_id", "=", version.id), ("kind", "=", "cost"), ("center_id", "in", to_close.ids), ("driver_id", "!=", False),
                ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to),
            ]),
            ["center_id", "driver_id", "behavior"], ["amount_company:sum"],
        ):
            pools[(provider, driver)][behavior] += -amount
        if not pools:
            return {}, {}
        providers = self.env["account.analytic.account"].union(*(provider for provider, _driver in pools))
        drivers = self.env["cmc.cost.driver"].union(*(driver for _provider, driver in pools))
        planned = defaultdict(lambda: defaultdict(float))
        for driver, receiver, quantity in self.env["cmc.measure.quantity"]._read_group(
            Domain([
                ("version_id", "=", version.id), ("driver_id", "in", drivers.ids), ("center_id", "!=", False),
                ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to),
            ]),
            ["driver_id", "center_id"], ["quantity:sum"],
        ):
            if receiver.cmc_center_type == "final":
                planned[driver][receiver] += quantity
        served = {
            (provider, receiver, driver): quantity
            for provider, receiver, driver, quantity in self.env["cmc.center.service"]._read_group(
                Domain([("provider_id", "in", providers.ids), ("driver_id", "in", drivers.ids), ("company_id", "in", [False, company.id])])
                & self.env["cmc.center.service"]._cmc_period_domain(self.date_from, self.date_to),
                ["provider_id", "receiver_id", "driver_id"], ["quantity:sum"],
            )
        }
        currency = company.currency_id
        charges = defaultdict(lambda: defaultdict(float))
        variable = defaultdict(lambda: defaultdict(float))
        for (provider, driver), pool in pools.items():
            total = sum(planned[driver].values())
            if not total:
                continue
            for receiver, planned_qty in planned[driver].items():
                part = pool["variable"] / total * served.get((provider, receiver, driver), 0.0)
                charges[provider.id][receiver.id] += currency.round(pool["fixed"] * planned_qty / total + part)
                variable[provider.id][receiver.id] += currency.round(part)
        return charges, variable
