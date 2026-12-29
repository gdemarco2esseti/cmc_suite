"""FS-0311 - equipment replacement: relevant flows per year and alternative, sunk book value, NPV and indifference rate."""

from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.cmc_base.models import cmc_utils

OUTFLOWS = ("investment", "operating_cost", "maintenance", "other_cost")
INFLOWS = ("salvage", "revenue", "residual_value")
FLOW_KINDS = [
    ("investment", "Investment"), ("operating_cost", "Operating Cost"), ("maintenance", "Extraordinary Maintenance"),
    ("other_cost", "Other Cost"), ("salvage", "Salvage of the Old Asset"), ("revenue", "Revenue"), ("residual_value", "Residual Value"),
]
REPLACEMENT_OUTPUTS = ("has_npv", "npv_note", "method_statement", "horizon_note")


def _present_value(rate, flows, shift):
    """NPV of `flows` (index = year); `shift` = 0.5 for mid-year flows, year 0 is today."""
    return sum(flow / (1.0 + rate) ** (year - shift if year else 0) for year, flow in enumerate(flows))


def _indifference_rate(flows, shift):
    """Rate with NPV 0. ValueError / MultipleIrrError as cmc_utils.irr, which validates the flows."""
    rate = cmc_utils.irr(flows)
    if not shift:
        return rate
    low, high = -0.99, max(2 * rate, 1.0)
    value_low = _present_value(low, flows, shift)
    while value_low * _present_value(high, flows, shift) > 0:
        high *= 2
        if high > 1e6:
            raise ValueError("no indifference rate")
    for _i in range(200):
        mid = (low + high) / 2
        value = _present_value(mid, flows, shift)
        if value_low * value > 0:
            low, value_low = mid, value
        else:
            high = mid
    return (low + high) / 2


class CmcDecision(models.Model):
    _inherit = "cmc.decision"
    _cmc_output_fields = REPLACEMENT_OUTPUTS

    flow_ids = fields.One2many("cmc.decision.flow", "decision_id", string="Flows")
    horizon_years = fields.Integer(string="Horizon (Years)")
    flow_timing = fields.Selection([("end", "End of Year"), ("mid", "Mid Year")], string="Timing of the Flows", default="end", required=True)
    book_value = fields.Monetary(string="Net Book Value", help="Sunk: shown among the excluded items, never a flow.")
    disposal_loss = fields.Monetary(
        string="Loss on Disposal", compute="_compute_disposal_loss", help="Accounting information only: book value - salvage.",
    )
    has_npv = fields.Boolean(readonly=True, copy=False)
    npv_note = fields.Char(readonly=True, copy=False)
    method_statement = fields.Char(readonly=True, copy=False)
    horizon_note = fields.Char(readonly=True, copy=False)

    @api.depends("book_value", "flow_ids.kind", "flow_ids.amount")
    def _compute_disposal_loss(self):
        for decision in self:
            salvage = sum(decision.flow_ids.filtered(lambda flow: flow.kind == "salvage").mapped("amount"))
            decision.disposal_loss = decision.book_value - salvage if decision.book_value else 0.0

    @api.onchange("decision_type", "company_id")
    def _onchange_replacement_rate(self):
        if self.decision_type == "replace" and not self.discount_rate:
            self.discount_rate = self.company_id.cmc_discount_rate

    @api.model_create_multi
    def create(self, vals_list):
        companies = self.env["res.company"]
        vals_list = [
            {**vals, "discount_rate": companies.browse(vals.get("company_id") or self.env.company.id).cmc_discount_rate}
            if vals.get("decision_type") == "replace" and "discount_rate" not in vals else vals
            for vals in vals_list
        ]
        return super().create(vals_list)

    @api.constrains("book_value")
    def _check_book_value(self):
        self.flow_ids._check_sunk()

    def _cmc_flow_series(self):
        """{alternative id: [net relevant flow of year 0..n]} (inflows - outflows), all the alternatives."""
        last = max(self.flow_ids.mapped("year"), default=0)
        series = {alternative.id: [0.0] * (last + 1) for alternative in self.alternative_ids}
        for flow in self.flow_ids:
            if flow.relevant:
                series[flow.alternative_id.id][flow.year] += flow.amount if flow.kind in INFLOWS else -flow.amount
        return series

    def _cmc_differential_flows(self):
        """(current totals, best other alternative totals, differential per year of the best other one)."""
        series = self._cmc_flow_series()
        current = series.pop(self.alternative_ids.filtered("is_current").id)
        rate, shift = self.discount_rate / 100, 0.5 if self.flow_timing == "mid" else 0.0
        if not series:
            raise UserError(self.env._("At least two alternatives are needed."))
        other = max(series.values(), key=lambda flows: _present_value(rate, [a - b for a, b in zip(flows, current, strict=True)], shift))
        return sum(current), sum(other), [a - b for a, b in zip(other, current, strict=True)]

    def _cmc_check_horizons(self):
        """UserError for a flow out of the horizon; the warning when the lives differ without a residual value."""
        horizons = {alternative: alternative.horizon_years or self.horizon_years for alternative in self.alternative_ids}
        if not all(horizons.values()):
            raise UserError(self.env._("Enter the horizon in years."))
        late = self.flow_ids.filtered(lambda flow: flow.year > horizons[flow.alternative_id])
        if late:
            raise UserError(self.env._(
                "%(alternative)s has a flow in year %(year)s, after its horizon.",
                alternative=late[0].alternative_id.name, year=late[0].year,
            ))
        longest = max(horizons.values())
        longer = [alternative for alternative, years in horizons.items() if years == longest]
        if len(set(horizons.values())) > 1 and not all("residual_value" in alternative.flow_ids.mapped("kind") for alternative in longer):
            return self.env._(
                "The alternatives cover different horizons: align the lives or add the residual value at the end of the horizon."
            )
        return False

    def _cmc_method_statement(self):
        rate = self.discount_rate
        if not rate:
            label = self.env._("No discount rate")
        elif self.currency_id.compare_amounts(rate, self.company_id.cmc_discount_rate) == 0:
            label = self.env._("Rate %s%% (company default)", f"{rate:g}")
        else:
            label = self.env._("Rate %s%%", f"{rate:g}")
        timing = self.env._("mid-year flows") if self.flow_timing == "mid" else self.env._("end-of-year flows")
        return " · ".join([label, timing, self.env._("taxes not considered")])

    def _cmc_compute_columns(self):
        if self.decision_type != "replace" or not self.flow_ids:
            return super()._cmc_compute_columns()
        if empty := (self.alternative_ids - self.flow_ids.alternative_id).filtered(lambda alternative: not alternative.is_current):
            raise UserError(self.env._("Enter the flows of: %s.", ", ".join(empty.mapped("name"))))
        warning = self._cmc_check_horizons()
        current, other, differential = self._cmc_differential_flows()
        rate, shift = self.discount_rate / 100, 0.5 if self.flow_timing == "mid" else 0.0
        vals_list, cumulative, cumulative_pv = [], 0.0, 0.0
        for year, flow in enumerate(differential):
            factor = 1 / (1 + rate) ** (year - shift if year else 0)
            cumulative += flow
            cumulative_pv += flow * factor
            vals_list.append({
                "decision_id": self.id, "year": year, "amount": flow, "net_flow": flow, "discount_factor": factor,
                "present_value": flow * factor, "cumulative_flow": cumulative, "cumulative_pv": cumulative_pv,
            })
        # why sudo: users read the table, the engine writes it
        self.env["cmc.decision.cash.flow.result"].sudo().create(vals_list)
        irr, note = None, False
        try:
            irr = _indifference_rate(differential, shift) * 100
        except cmc_utils.MultipleIrrError:
            note = self.env._("Indifference rate not defined: the differential flows change sign more than once.")
        except ValueError:
            note = self.env._("Indifference rate not defined: the differential flows never change sign.")
        npv = self.currency_id.round(cumulative_pv) if rate else 0.0
        sign = self.currency_id.compare_amounts(npv if rate else cumulative, 0.0)
        self._cmc_finish(
            current, other, verdict="alternative" if sign > 0 else "current" if sign < 0 else "indifferent",
            effective_rate=self.discount_rate, has_npv=bool(rate), npv=npv,
            npv_note=False if rate else self.env._("Enter a rate for the NPV."),
            has_irr=irr is not None, irr=irr or 0.0, irr_note=note,
            method_statement=self._cmc_method_statement(), horizon_note=warning,
        )

    def cmc_npv_curve(self, rates):
        """[{"rate", "npv"}] of the differential flows at the given rates (percent)."""
        self.ensure_one()
        self.check_access("read")
        if not self.flow_ids:
            return []
        differential = self._cmc_differential_flows()[2]
        shift = 0.5 if self.flow_timing == "mid" else 0.0
        return [{"rate": rate, "npv": self.currency_id.round(_present_value(rate / 100, differential, shift))} for rate in rates]


class CmcDecisionFlow(models.Model):
    _name = "cmc.decision.flow"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision flow (per alternative and year)"
    _order = "year, id"
    _cmc_engine_fields = ("relevant",)
    _check_company_auto = True

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="decision_id.currency_id")
    alternative_id = fields.Many2one(
        "cmc.decision.alternative", required=True, ondelete="cascade", index=True, domain="[('decision_id', '=', decision_id)]",
    )
    year = fields.Integer(help="0 = today.")
    kind = fields.Selection(FLOW_KINDS, required=True, default="operating_cost")
    amount = fields.Monetary()
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", check_company=True)
    relevant = fields.Boolean(compute="_compute_relevant", store=True)

    _positive = models.Constraint("CHECK(year >= 0 AND amount >= 0)", "Year and amount of a flow cannot be negative.")

    @api.depends(
        "decision_id.alternative_ids", "decision_id.flow_ids.kind", "decision_id.flow_ids.year",
        "decision_id.flow_ids.amount", "decision_id.flow_ids.alternative_id",
    )
    def _compute_relevant(self):
        for decision, flows in self.grouped("decision_id").items():
            revenue = defaultdict(float)
            for flow in decision.flow_ids:
                if flow.kind == "revenue":
                    revenue[flow.year, flow.alternative_id.id] += flow.amount
            alternatives = decision.alternative_ids.ids
            equal = {
                year for year, _alternative in revenue
                if len({decision.currency_id.round(revenue.get((year, alternative), 0.0)) for alternative in alternatives}) == 1
            }
            for flow in flows:
                flow.relevant = not (flow.kind == "revenue" and flow.year in equal)

    @api.constrains("element_id", "kind", "year", "amount", "alternative_id", "decision_id")
    def _check_sunk(self):
        for flow in self:
            book = flow.decision_id.book_value
            typed_book = (
                book and not flow.year and flow.kind in OUTFLOWS and flow.kind != "investment"
                and not flow.currency_id.compare_amounts(flow.amount, book)
            )
            if flow.element_id.cmc_sunk or typed_book:
                raise ValidationError(self.env._("The net book value is a sunk cost: it is already recorded as an excluded item."))
            if flow.alternative_id.decision_id != flow.decision_id:
                raise ValidationError(self.env._("A flow and its alternative belong to the same decision."))
