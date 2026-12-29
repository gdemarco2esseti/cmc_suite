from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, format_date

from odoo.addons.cmc_base.models.cmc_utils import qty_rounding

from .cmc_cost_pool import LEVELS

INVENTORY_LEVELS = ("prime", "variable", "industrial")
PRECISE = (16, 6)


class CmcInventoryValuation(models.Model):
    """FS-0209: the finished goods left at the end of a costing run, at a cost level not above the industrial one.

    It also freezes what the income statement (FS-0210) needs besides the products: the cost the run read and where it stopped."""

    _name = "cmc.inventory.valuation"
    _inherit = ["cmc.run.mixin"]
    _description = "Inventory Valuation Run"
    _order = "date_to desc, id desc"
    _check_company_auto = True

    _cmc_input_fields = ("costing_run_id", "valuation_level", "flow_criterion", "opening_ids")
    _cmc_result_fields = ("line_ids",)
    _cmc_output_fields = ("warning_text", "cost_entered", "jobs_cost", "other_period_cost", "service_difference", "internal_margin", "previous_id")

    name = fields.Char(required=True, default=lambda self: self.env._("Inventory valuation"))
    costing_run_id = fields.Many2one(
        "cmc.costing.run", string="Costing Run", required=True, check_company=True, ondelete="restrict", index=True, domain="[('state', '=', 'done')]",
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(related="costing_run_id.date_from", store=True)
    date_to = fields.Date(related="costing_run_id.date_to", store=True)
    # why every level is offered: the choice of a wrong one is answered with the reason, not with its absence
    valuation_level = fields.Selection(
        [("variable", "Variable industrial cost"), *(level for level in LEVELS if level[0] != "conversion")],
        string="Cost Level", required=True, default=lambda self: self.env.company.cmc_valuation_level,
    )
    flow_criterion = fields.Selection(
        [("fifo", "FIFO"), ("average", "Weighted average cost")], string="Flow", required=True, default=lambda self: self.env.company.cmc_flow_criterion,
        help="How the opening inventories and the production of the period make the closing ones.",
    )
    opening_ids = fields.One2many(
        "cmc.inventory.opening", "valuation_id", string="Opening Inventories", copy=True,
        help="Only for the first period: afterwards they come from the valuation of the period before.",
    )
    previous_id = fields.Many2one("cmc.inventory.valuation", string="Opening From", readonly=True, copy=False, ondelete="restrict")
    line_ids = fields.One2many("cmc.inventory.valuation.line", "valuation_id", string="Inventories", readonly=True, copy=False)
    warning_text = fields.Text(string="Warnings", readonly=True, copy=False)
    total_value = fields.Monetary(compute="_compute_total_value")
    # frozen for the income statement
    cost_entered = fields.Monetary(readonly=True, copy=False, help="Cost of the period the closing read, plus the lines booked straight on jobs.")
    jobs_cost = fields.Monetary(string="Jobs and Other Objects", readonly=True, copy=False)
    other_period_cost = fields.Monetary(readonly=True, copy=False, help="Period centers with no allocation base.")
    service_difference = fields.Monetary(string="Differences on Internal Services", readonly=True, copy=False)
    internal_margin = fields.Monetary(string="Internal Margin in Inventories", readonly=True, copy=False)

    @api.depends("line_ids.value")
    def _compute_total_value(self):
        for run in self:
            run.total_value = sum(run.line_ids.mapped("value"))

    @api.constrains("valuation_level")
    def _check_valuation_level(self):
        if self.filtered(lambda run: run.valuation_level not in INVENTORY_LEVELS):
            raise ValidationError(self.env._(
                "Inventories are valued at the industrial cost at most: commercial, administrative and figurative costs are costs of the period."))

    def _cmc_compute(self):
        self.ensure_one()
        run = self.costing_run_id
        if run.state != "done":
            raise UserError(self.env._("Compute the costing run %s first.", run.display_name))
        if not run._cmc_is_sheet():
            raise UserError(self.env._("The costing run %s has no cost sheets: compute it on the cost pools.", run.display_name))
        previous = self.search([
            ("company_id", "=", self.company_id.id), ("state", "=", "done"), ("date_to", "=", self.date_from - timedelta(days=1)),
        ])
        # every level is frozen in a valuation: one at another level still opens this one
        previous = (previous.filtered(lambda valuation: valuation.valuation_level == self.valuation_level) or previous)[:1]
        warnings = []
        earlier = [("company_id", "=", self.company_id.id), ("id", "!=", self.id), ("date_to", "<", self.date_from)]
        if not previous and not self.opening_ids and self.search_count(earlier, limit=1):
            warnings.append(self.env._(
                "No computed inventory valuation closes on %s: the opening inventory is zero. Compute the period before, or type the opening inventory.",
                format_date(self.env, self.date_from - timedelta(days=1)),
            ))
        # why sudo: engine figures of the run company
        fallback = run.sudo().result_ids.filtered(lambda result: result.prime_cost_origin == "standard_fallback" and result.produced_qty)
        if fallback:
            warnings.append(self.env._(
                "No direct cost booked in the period for %s: the prime cost is the standard cost of the product, and the reconciliation does not see it.",
                ", ".join(fallback.product_id.mapped("display_name")),
            ))
        lines = self._cmc_valuation_lines(previous, warnings)
        # why sudo: the engine is the only writer of the derived rows
        self.env["cmc.inventory.valuation.line"].sudo().create(lines)
        self.write({**self._cmc_period_costs(), "previous_id": previous.id, "warning_text": "\n".join(warnings) or False})
        self._cmc_record_usage(run)
        if previous:
            self._cmc_record_usage(previous)

    def _cmc_valuation_lines(self, previous, warnings):
        currency, step = self.currency_id, qty_rounding(self.env)
        # why sudo: engine figures of the run company
        results = {result.product_id: result for result in self.costing_run_id.sudo().result_ids}
        carried = {line.product_id: line for line in previous.sudo().line_ids if line.closing_quantity}
        typed = {line.product_id: line for line in self.opening_ids}
        products = dict.fromkeys([*results, *carried, *typed])
        vals_list = []
        for product in products:
            result = results.get(product, self.env["cmc.costing.result"])
            unit = {level: result["unit_%s" % level] for level in INVENTORY_LEVELS}
            produced, sold = result.produced_qty, result.sold_qty
            opening_quantity, opening = self._cmc_opening(typed.get(product), carried.get(product), unit)
            closing = opening_quantity + produced - sold
            if float_compare(closing, 0.0, precision_rounding=step) < 0:
                if opening_quantity or produced:
                    warnings.append(self.env._(
                        "%(product)s: sold %(sold)g, more than the %(available)g available: its closing inventory is set to zero. Check the opening inventory.",
                        product=product.display_name, sold=sold, available=opening_quantity + produced,
                    ))
                closing = 0.0
            totals = {"prime": result.cost_primo, "variable": result.cost_variable, "industrial": result.cost_industriale}
            production, values, unit_cost = {}, {}, 0.0
            for level in INVENTORY_LEVELS:
                # without production there is no unit to divide by: the costs of the product go to the period
                production[level] = currency.round(unit[level] * produced if produced else totals[level])
                cost = self._cmc_closing_unit(opening_quantity, opening[level], produced, unit[level], closing)
                values[level] = currency.round(cost * closing)
                if level == self.valuation_level:
                    unit_cost = cost
            vals_list.append({
                "valuation_id": self.id, "product_id": product.id, "result_id": result.id, "opening_quantity": opening_quantity, "produced_quantity": produced,
                "sold_quantity": sold, "closing_quantity": closing, "unit_cost": unit_cost, "value": values[self.valuation_level],
                **{"opening_%s" % level: opening[level] for level in INVENTORY_LEVELS}, **{"production_%s" % level: production[level] for level in INVENTORY_LEVELS},
                **{"closing_%s" % level: values[level] for level in INVENTORY_LEVELS},
            })
        return vals_list

    def _cmc_opening(self, typed, carried, unit):
        """(quantity, {level: value}). What is typed prevails; its missing parts take the proportions of the period."""
        if typed:
            currency, industrial = self.currency_id, typed.value
            share = {level: unit[level] / unit["industrial"] if unit["industrial"] else 1.0 for level in ("prime", "variable")}
            return typed.quantity, {
                "industrial": industrial, "prime": typed.prime_value or currency.round(industrial * share["prime"]),
                "variable": typed.variable_value or currency.round(industrial * share["variable"]),
            }
        if carried:
            return carried.closing_quantity, {level: carried["closing_%s" % level] for level in INVENTORY_LEVELS}
        return 0.0, dict.fromkeys(INVENTORY_LEVELS, 0.0)

    def _cmc_closing_unit(self, opening_quantity, opening_value, produced, unit, closing):
        if self.flow_criterion == "average":
            available = opening_quantity + produced
            return (opening_value + unit * produced) / available if available else unit
        if not closing:
            return unit or (opening_value / opening_quantity if opening_quantity else 0.0)
        recent = min(closing, produced)
        older = (closing - recent) * opening_value / opening_quantity if opening_quantity else 0.0
        return (recent * unit + older) / closing

    def _cmc_period_costs(self):
        """What the run read and did not put on the products, frozen: a cost booked later shows up as a difference."""
        currency = self.currency_id
        # why sudo: engine figures of the run company
        run = self.costing_run_id.sudo()
        closing = run.closing_run_id
        residual = defaultdict(float)
        for line in closing.line_ids:
            residual[line.center_type or "period"] += line.cost_residual
        on_centers = sum(residual.values()) + sum(closing.quota_ids.filtered("product_id").mapped("amount"))
        functional = run.result_ids.sheet_line_ids.filtered(lambda line: line.kind == "functional" and line.level != "economic")
        charged = sum(functional.filtered("center_id").mapped("amount"))
        above = sum(functional.filtered(lambda line: not line.center_id).mapped("amount"))
        services = currency.round(residual["auxiliary"] + residual["intermediate"])
        jobs = self._cmc_off_center_jobs()
        rows = run.capacity_ids
        products = sum(run.result_ids.mapped("cost_industriale"))
        rest = on_centers - residual["period"] - services - products - above - sum(rows.mapped("unabsorbed_cost")) + sum(rows.mapped("over_absorbed_cost"))
        pools = sum(rows.mapped("fixed_cost")) + sum(rows.mapped("variable_cost"))
        # a service charged above its cost leaves a gain on its center: the part resting on unsold products is not earned yet
        in_stock = sum(line.closing_industrial - line.closing_prime for line in self.sudo().line_ids)
        margin = currency.round(-services * in_stock / pools) if services < 0 and pools else 0.0
        return {
            "cost_entered": on_centers + jobs, "jobs_cost": currency.round(rest + jobs), "other_period_cost": currency.round(residual["period"] - charged),
            "service_difference": services, "internal_margin": margin,
        }

    def _cmc_cost_domain(self):
        Line = self.env["account.analytic.line"]
        return Domain(Line._cmc_cost_base_domain()) & Domain([
            ("company_id", "in", [False, self.company_id.id]), ("date", ">=", self.date_from), ("date", "<=", self.date_to)])

    def _cmc_off_center_jobs(self):
        """Direct costs of jobs, projects and customers booked on no center: no closing reads them."""
        Line = self.env["account.analytic.line"].sudo()  # why sudo: a certified total must not depend on whose lines the user can see
        domain = self._cmc_cost_domain() & Line._cmc_center_domain(outside=True) & Domain("cmc_cost_object_id.res_model", "not in", [False, "product.product"])
        return Line._cmc_cost_read_group(domain)[0][-1]

    def _cmc_live_cost(self):
        """The cost of the period as it is booked now."""
        # why sudo: see _cmc_off_center_jobs
        return self.env["account.analytic.line"].sudo()._cmc_cost_read_group(self._cmc_cost_domain())[0][-1]

    def action_open_statement(self):
        self.ensure_one()
        return self.env["cmc.income.statement"]._cmc_open(self.costing_run_id)


class CmcInventoryOpening(models.Model):
    _name = "cmc.inventory.opening"
    _description = "Opening Inventory"
    _check_company_auto = True

    valuation_id = fields.Many2one("cmc.inventory.valuation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="valuation_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="valuation_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, check_company=True, ondelete="restrict")
    quantity = fields.Float(digits="Product Unit", required=True)
    value = fields.Monetary(string="Industrial Value", required=True)
    prime_value = fields.Monetary(help="Empty: same share of the industrial cost as in this period.")
    variable_value = fields.Monetary(help="Empty: same share of the industrial cost as in this period.")

    _product_uniq = models.UniqueIndex("(valuation_id, product_id)", "Only one opening inventory per product.")
    _quantity_positive = models.Constraint("CHECK(quantity > 0)", "The opening quantity must be greater than zero.")

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows.valuation_id._cmc_check_editable()
        return rows

    def write(self, vals):
        self.valuation_id._cmc_check_editable()
        return super().write(vals)

    def unlink(self):
        self.valuation_id._cmc_check_editable()
        return super().unlink()


class CmcInventoryValuationLine(models.Model):
    _name = "cmc.inventory.valuation.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Inventory Valuation Line"
    _rec_name = "product_id"
    _order = "valuation_id desc, product_id"

    valuation_id = fields.Many2one("cmc.inventory.valuation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="valuation_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="valuation_id.currency_id")
    date_to = fields.Date(related="valuation_id.date_to", store=True, string="At")
    product_id = fields.Many2one("product.product", required=True, index=True, ondelete="restrict")
    result_id = fields.Many2one("cmc.costing.result", string="Cost Sheet", index="btree_not_null", ondelete="restrict")
    opening_quantity = fields.Float(digits="Product Unit")
    produced_quantity = fields.Float(digits="Product Unit")
    sold_quantity = fields.Float(digits="Product Unit")
    closing_quantity = fields.Float(digits="Product Unit")
    unit_cost = fields.Float(digits=PRECISE, aggregator=None)
    value = fields.Monetary()
    opening_prime = fields.Monetary()
    opening_variable = fields.Monetary()
    opening_industrial = fields.Monetary()
    production_prime = fields.Monetary()
    production_variable = fields.Monetary()
    production_industrial = fields.Monetary()
    closing_prime = fields.Monetary()
    closing_variable = fields.Monetary()
    closing_industrial = fields.Monetary()
