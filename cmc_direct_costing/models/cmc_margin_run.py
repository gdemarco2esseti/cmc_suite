import hashlib
import json
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools.misc import format_amount

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_CONFIRM_FIELDS
from odoo.addons.cmc_base.models.cmc_utils import month_start, spread

from .cmc_cost_element import SPECIFICITY_LEVEL

TOTALS = ("revenue_total", "variable_total", "specific_total", "common_total", "unclassified_total", "result")
TOTAL_GROUPS = "cmc_base.group_cmc_direction"
BUCKETS = [
    ("revenue", "Revenue"), ("variable_industrial", "Industrial variable cost"), ("variable_commercial", "Commercial variable cost"),
    ("variable_indirect", "Indirect variable cost"), ("specific", "Specific fixed cost"), ("common", "Common fixed cost"),
    ("unclassified", "Unclassified cost"),
]
LINES_PER_PAGE = 2000  # limit of view_cmc_margin_line_list
FACT_KEYS = ("bucket", "level", "product_id", "categ_id", "partner_id", "center_id", "element_id", "driver_id")
# cost object type read rule -> where a fact keeps that dimension, and the field of the line it comes from
READ_FIELDS = {
    "product": ("product_id", "product_id"), "product_category": ("categ_id", "product_id"), "partner": ("partner_id", "partner_id"),
    "sales_team": ("cmc_team_id", "cmc_team_id"), "partner_area": ("cmc_state_id", "cmc_state_id"),
    "salesperson": ("cmc_salesperson_id", "cmc_salesperson_id"),
}
# dimensions offered without a configured type (an inactive type switches them off)
DEFAULT_DIMENSIONS = {"product": "product_id", "product_family": "categ_id", "customer": "partner_id", "center": "center_id"}
# fact key -> model of the objects, for the dimensions that are not analytic plans or attributes of the lines
DIMENSION_MODELS = {"product_id": "product.product", "categ_id": "product.category", "partner_id": "res.partner", "center_id": "account.analytic.account"}


def dimension_value(fact, ref):
    """Id of the dimension `ref` on a fact row, False when it has none."""
    return (fact[ref] if ref in DIMENSION_MODELS else (fact["keys"] or {}).get(ref)) or False


class CmcMarginRun(models.Model):
    """FS-0301: the direct costing run of a period. Every cost is classified once and frozen at the finest grain."""

    _name = "cmc.margin.run"
    _inherit = ["cmc.run.mixin"]
    _description = "Direct Costing Margin Run"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    _cmc_input_fields = ("company_id", "scheme_id", "version_id", "date_from", "date_to")
    _cmc_result_fields = ("fact_ids",)
    _cmc_output_fields = (*CMC_CONFIRM_FIELDS, *TOTALS, "cmc_frozen_input_total", "cmc_input_digest", "warning_message")

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    version_id = fields.Many2one(
        "cmc.plan.version", string="Version", check_company=True, domain="[('version_type', 'in', ('budget', 'forecast')), ('company_id', '=', company_id)]",
        help="Empty = actual.",
    )
    scheme_id = fields.Many2one("cmc.margin.scheme", required=True, check_company=True, ondelete="restrict")
    fact_ids = fields.One2many("cmc.margin.fact", "run_id", copy=False)

    revenue_total = fields.Monetary(readonly=True, copy=False, groups=TOTAL_GROUPS)
    variable_total = fields.Monetary(string="Variable Costs", readonly=True, copy=False, groups=TOTAL_GROUPS)
    specific_total = fields.Monetary(string="Specific Fixed Costs", readonly=True, copy=False, groups=TOTAL_GROUPS)
    common_total = fields.Monetary(string="Common Fixed Costs", readonly=True, copy=False, groups=TOTAL_GROUPS)
    unclassified_total = fields.Monetary(string="Unclassified Costs", readonly=True, copy=False, groups=TOTAL_GROUPS)
    result = fields.Monetary(readonly=True, copy=False, groups=TOTAL_GROUPS)
    cmc_input_digest = fields.Char(readonly=True, copy=False, groups=TOTAL_GROUPS)
    cmc_frozen_input_total = fields.Monetary(readonly=True, copy=False, groups=TOTAL_GROUPS)
    input_total = fields.Monetary(string="Input Costs", compute="_compute_input_total", groups=TOTAL_GROUPS)
    warning_message = fields.Text(readonly=True, copy=False, groups=TOTAL_GROUPS)
    input_warning = fields.Char(compute="_compute_input_warning", groups=TOTAL_GROUPS)
    cmc_input_delta = fields.Float(groups=TOTAL_GROUPS)

    @api.depends("state", "company_id", "version_id", "date_from", "date_to", "cmc_frozen_input_total")
    def _compute_input_total(self):
        for run in self:
            if run.state == "done":
                run.input_total = run.cmc_frozen_input_total
            else:
                run.input_total = run._cmc_input_total() if run.company_id and run.date_from and run.date_to else 0.0

    @api.depends("state", "cmc_confirmed")
    def _compute_input_warning(self):
        for run in self:
            # the rows, not their total: a cost moved from a product to another leaves the total as it was
            changed = run.state == "done" and run.cmc_confirmed and run._cmc_source_digest() != run.cmc_input_digest
            run.input_warning = self.env._("Source data changed after the confirmation") if changed else False

    @api.constrains("date_from", "date_to")
    def _check_dates_ordered(self):
        if any(run.date_to < run.date_from for run in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))

    def action_compute(self):
        self.check_access("write")
        confirmed = self.filtered("cmc_confirmed")
        if confirmed:
            raise UserError(self.env._("Run %s is confirmed: reopen it to compute it again.", ", ".join(confirmed.mapped("display_name"))))
        return super().action_compute()

    def action_cmc_confirm(self):
        self._cmc_check_manager()
        for run in self.filtered(lambda run: run.state == "done"):
            if not run.currency_id.is_zero(run.unclassified_total):
                raise UserError(self.env._(
                    "%s of unclassified costs remain: classify or assign them before confirming.",
                    format_amount(self.env, run.unclassified_total, run.currency_id),
                ))
        return super().action_cmc_confirm()

    def action_open_statement(self):
        self.ensure_one()
        self.check_access("read")
        if self.state != "done":
            raise UserError(self.env._("Compute the run before opening its statement."))
        return self.env["cmc.margin.statement"]._cmc_open(self)

    # ---- source (the budget bridge overrides these) ------------------------

    def _cmc_line_domains(self):
        """(cost lines, revenue lines) of the span."""
        self.ensure_one()
        Line = self.env["account.analytic.line"]
        span = Domain("company_id", "=", self.company_id.id) & Domain("date", ">=", self.date_from) & Domain("date", "<=", self.date_to)
        cost = Domain(Line._cmc_cost_base_domain())
        revenue = (
            ~cost & ~Domain(Line._cmc_revenue_excluded_domain())
            & Domain("cmc_excluded", "=", False) & Domain("cmc_is_relocation", "=", False)
        )
        return span & cost, span & revenue

    def _cmc_amount_total(self, domain):
        if self.version_id:
            raise UserError(self.env._("Install the budget module to read the lines of a version."))
        # why sudo: a certified figure must not depend on who presses Compute; company-scoped aggregate
        ((amount,),) = self.env["account.analytic.line"].sudo()._read_group(domain, [], ["amount:sum"])
        return amount or 0.0

    def _cmc_input_total(self):
        """The cost of the span, the figure the classified total is compared with."""
        return -self._cmc_amount_total(self._cmc_line_domains()[0])

    def _cmc_revenue_total(self):
        return self._cmc_amount_total(self._cmc_line_domains()[1])

    def _cmc_source_rows(self, as_user=False):
        """Grouped input lines: {revenue, behavior, element_id, specificity, product_id, categ_id, partner_id, center_id, keys,
        quantity, amount (positive), ids}. `as_user` reads with the rules of the user (drill-down)."""
        self.ensure_one()
        if self.version_id:
            raise UserError(self.env._("Install the budget module to read the lines of a version."))
        Line = self.env["account.analytic.line"]
        if not as_user:
            # why sudo: a certified figure must not depend on who presses Compute; company-scoped
            Line = Line.sudo()
        plans = Line._get_plan_fnames()
        # why: the product of a line comes with Accounting, which this module does not depend on
        product_field = ["product_id"] if "product_id" in Line._fields else []
        extra = [name for name in ("cmc_team_id", "cmc_state_id", "cmc_salesperson_id") if name in Line._fields]
        groupby = [
            *plans, *product_field, "partner_id", "cmc_behavior", "cmc_cost_element_id", "cmc_specificity", "cmc_categ_id",
            "category", "cmc_cost_object_id", *extra,
        ]
        groups = []
        for is_revenue, domain in zip((False, True), self._cmc_line_domains(), strict=True):
            for row in Line._read_group(domain, groupby, ["amount:sum", "unit_amount:sum", "id:array_agg"]):
                groups.append((is_revenue, dict(zip(groupby, row, strict=False)), row[len(groupby):]))

        # why sudo (accounts, cost objects): only the flags and keys that place a line, never shown
        accounts = self.env["account.analytic.account"].sudo().browse({g[name].id for _r, g, _a in groups for name in plans if g[name]})
        centers = {account.id for account in accounts if account.cmc_center_type or account.cmc_is_period}
        objects = self.env["cmc.cost.object"].sudo().browse({g["cmc_cost_object_id"].id for _r, g, _a in groups if g["cmc_cost_object_id"]})
        refs = {obj.id: (obj.object_type, obj.res_id) for obj in objects}
        rows = []
        for is_revenue, group, (amount, quantity, ids) in groups:
            values = {name: group[name].id for name in plans if group[name]}
            product, partner = group["product_id"].id if product_field else False, group["partner_id"].id
            if is_revenue and not product:
                object_type, res_id = refs.get(group["cmc_cost_object_id"].id, (None, None))
                product = res_id if object_type == "product" else False
            if not is_revenue:
                # the partner of a vendor document is a supplier, never a customer; the cost object prevails on both
                partner = False if group["category"] == "vendor_bill" else partner
                object_type, res_id = refs.get(group["cmc_cost_object_id"].id, (None, None))
                product = res_id if object_type == "product" else product
                partner = res_id if object_type == "customer" else partner
            keys = {name: value for name, value in values.items() if value not in centers}
            keys.update({name: group[name].id for name in extra if group[name]})
            rows.append({
                "revenue": is_revenue, "behavior": group["cmc_behavior"], "element_id": group["cmc_cost_element_id"].id,
                "specificity": group["cmc_specificity"], "product_id": product, "categ_id": group["cmc_categ_id"].id, "partner_id": partner,
                "center_id": next((values[name] for name in plans if values.get(name) in centers), False), "keys": keys,
                "quantity": quantity if is_revenue else 0.0, "amount": amount if is_revenue else -amount, "ids": ids,
            })
        return rows

    def _cmc_source_digest(self, rows=None):
        """Fingerprint of the facts a computation would give now: what changes a figure of the statement changes it."""
        rounding = self.currency_id.round
        facts = self._cmc_group_facts(self._cmc_fact_rows() if rows is None else rows)
        digest = sorted(
            json.dumps([key, rounding(fact["amount"]), round(fact["quantity"], 4)])
            for key, fact in facts.items() if rounding(fact["amount"]) or round(fact["quantity"], 4)
        )
        return hashlib.sha256("\n".join(digest).encode()).hexdigest()

    def _cmc_source_action(self, name, ids, figure):
        """The lines behind a figure; `figure` = "cost" / "amount" / "quantity": the column whose total is the figure."""
        if len(ids) > LINES_PER_PAGE:
            name = self.env._("%(name)s (%(count)s lines: the total is the one of the page)", name=name, count=len(ids))
        action = self.env["account.analytic.line"]._cmc_open_lines_action(name, [("id", "in", ids)])
        action["views"][0] = (self.env.ref("cmc_direct_costing.view_cmc_margin_line_list").id, "list")
        if figure != "cost":
            # why: the cost entry form shows a revenue as a negative cost
            action.update(view_mode="list", views=action["views"][:1])
        action["context"]["cmc_margin_figure"] = figure
        return action

    # ---- classification ----------------------------------------------------

    def _cmc_fact_rows(self, as_user=False):
        """The source rows classified, the indirect variable costs spread on their driver: the one reading of Compute and drill-down."""
        self.ensure_one()
        rows = self._cmc_source_rows(as_user=as_user)
        # why sudo: master data that classifies a line, read whoever computes
        products = self.env["product.product"].sudo().browse({row["product_id"] for row in rows if row["product_id"]})
        categories = {product.id: product.categ_id.id for product in products}
        elements = self.env["cmc.cost.element"].sudo().with_context(active_test=False).browse(
            {row["element_id"] for row in rows if row["element_id"]})
        natures = {element.id: (element.cmc_variable_destination, element.cmc_specificity, element.cmc_indirect_driver_id.id) for element in elements}
        levels = [self._cmc_type_ref(object_type) for object_type in self.scheme_id._cmc_level_types()]
        indirect = []
        for row in rows:
            destination, specificity, driver = natures.get(row["element_id"], (False, False, False))
            own_family = row["categ_id"]
            row.update(categ_id=own_family or categories.get(row["product_id"], False), level=0, driver_id=False)
            if row["revenue"]:
                row["bucket"] = "revenue"
            elif row["behavior"] == "variable":
                row["bucket"] = "variable_%s" % (destination or "industrial")
                if destination == "indirect" and not (row["product_id"] or own_family):
                    indirect.append((row, driver))
            elif row["behavior"] == "fixed" and (specificity := row["specificity"] or specificity):
                level = SPECIFICITY_LEVEL.get(specificity, 0)
                if not level or level > len(levels):
                    row.update(bucket="common", product_id=False, categ_id=False, partner_id=False, keys={})
                elif not dimension_value(row, levels[level - 1]):
                    row["bucket"] = "unclassified"
                else:
                    # not spread below its level: the keys of the lower levels go
                    for ref in levels[:level - 1]:
                        if ref in ("product_id", "categ_id", "partner_id"):
                            row[ref] = False
                        else:
                            row["keys"] = {name: value for name, value in row["keys"].items() if name != ref}
                    row.update(bucket="specific", level=level)
            else:
                row["bucket"] = "unclassified"
        if indirect:
            rows = self._cmc_spread_indirect(rows, indirect)
        return rows

    def _cmc_spread_indirect(self, rows, indirect):
        """Split the indirect variable rows on the measures of their driver; without driver or measures they stay as they are."""
        driver_ids = list({driver for _row, driver in indirect if driver})
        weights = defaultdict(dict)
        if driver_ids:
            # why sudo: a certified figure must not depend on who presses Compute
            measures = self.env["cmc.measure.quantity"].sudo()._read_group(
                [("company_id", "=", self.company_id.id), ("version_id", "=", self.version_id.id), ("driver_id", "in", driver_ids),
                 ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to), ("cost_object_id.object_type", "=", "product")],
                ["driver_id", "cost_object_id"], ["quantity:sum"],
            )
            for driver, obj, quantity in measures:
                if quantity > 0:
                    weights[driver.id][obj.res_id] = weights[driver.id].get(obj.res_id, 0.0) + quantity
        products = self.env["product.product"].sudo().browse({product for shares in weights.values() for product in shares})
        categories = {product.id: product.categ_id.id for product in products}
        spread_rows, new_rows = set(), []
        for row, driver in indirect:
            if not weights.get(driver):
                continue
            spread_rows.add(id(row))
            new_rows += [
                {**row, "product_id": product, "categ_id": categories[product], "driver_id": driver, "amount": amount}
                for product, amount in spread(row["amount"], weights[driver], self.currency_id.rounding).items()
            ]
        return [row for row in rows if id(row) not in spread_rows] + new_rows

    # ---- engine --------------------------------------------------------------

    def _cmc_group_facts(self, rows):
        """{grain: values of its fact} of the classified rows."""
        facts = {}
        for row in rows:
            key = (*(row[name] for name in FACT_KEYS), tuple(sorted(row["keys"].items())))
            fact = facts.setdefault(key, {
                **{name: row[name] for name in FACT_KEYS}, "dimension_keys": row["keys"], "quantity": 0.0, "amount": 0.0,
                "run_id": self.id, "company_id": self.company_id.id,
            })
            fact["quantity"] += row["quantity"]
            fact["amount"] += row["amount"]
        return facts

    def _cmc_compute(self):
        rows = self._cmc_fact_rows()
        facts = self._cmc_group_facts(rows)
        totals = defaultdict(float)
        for fact in facts.values():
            totals["variable" if fact["bucket"].startswith("variable") else fact["bucket"]] += fact["amount"]
        currency = self.currency_id
        input_total = self._cmc_input_total()
        difference = sum(totals[name] for name in ("variable", "specific", "common", "unclassified")) - input_total
        if currency.compare_amounts(abs(difference), self.company_id.cmc_margin_tolerance) > 0:
            raise UserError(self.env._(
                "The classified total differs from the input total by %s: the run is not computed.",
                format_amount(self.env, abs(difference), currency),
            ))
        # why sudo: facts are engine output, the user only reads them
        self.env["cmc.margin.fact"].sudo().create(list(facts.values()))
        self.write({
            **{"%s_total" % name: currency.round(totals[name]) for name in ("revenue", "variable", "specific", "common", "unclassified")},
            "cmc_frozen_input_total": currency.round(input_total), "cmc_input_digest": self._cmc_source_digest(rows),
            "result": currency.round(totals["revenue"] - input_total),
            "warning_message": self._cmc_warnings(rows),
        })

    def _cmc_warnings(self, rows):
        unclassified, unattributed = defaultdict(float), defaultdict(float)
        for row in rows:
            if row["bucket"] == "unclassified":
                unclassified[row["element_id"]] += row["amount"]
            elif row["bucket"] == "variable_indirect" and not (row["driver_id"] or row["product_id"] or row["categ_id"]):
                unattributed[row["element_id"]] += row["amount"]
        # why sudo: the names of the natures in a message
        elements = self.env["cmc.cost.element"].sudo().browse([element for element in {*unclassified, *unattributed} if element])
        names = {element.id: element.name for element in elements}
        messages = []
        for label, amounts in ((self.env._("Unclassified cost"), unclassified),
                               (self.env._("Indirect variable cost without driver or measures"), unattributed)):
            messages += [
                "%s - %s: %s" % (label, names.get(element) or self.env._("No nature"), format_amount(self.env, amount, self.currency_id))
                for element, amount in amounts.items() if not self.currency_id.is_zero(amount)
            ]
        return "\n".join(messages) or False

    def _cmc_snapshot_inputs(self):
        amounts = defaultdict(float)
        for row in self._cmc_source_rows():
            if not row["revenue"]:
                amounts[(row["center_id"], row["element_id"])] += row["amount"]
        return [{"center_id": center, "element_id": element, "amount": amount} for (center, element), amount in amounts.items()]

    # ---- dimensions and figures ---------------------------------------------

    @api.model
    def _cmc_type_ref(self, object_type):
        """Where the facts keep the dimension of a cost object type (a key of the fact), None when this database cannot read it."""
        Line = self.env["account.analytic.line"]
        # why sudo: the column name of the plan, read by whoever opens a statement
        object_type = object_type.sudo()
        if object_type.source == "plan":
            return object_type.plan_id._column_name() if object_type.plan_id else None
        ref, line_field = READ_FIELDS.get(object_type.read_rule, (None, None))
        return ref if line_field in Line._fields else None

    @api.model
    def _cmc_dimension_refs(self, company):
        """{object type: fact key} of the dimensions of the company."""
        types = self.env["cmc.cost.object.type"].with_context(active_test=False).search([("company_id", "parent_of", company.id)])
        refs = dict(DEFAULT_DIMENSIONS)
        # the type of the company itself is read last and prevails on the one of its parent
        for object_type in types.sorted(lambda rec: rec.company_id == company):
            refs[object_type.object_type] = self._cmc_type_ref(object_type) if object_type.active else None
        return {key: ref for key, ref in refs.items() if ref}

    def _cmc_facts(self):
        """The facts of the run the user may read, as fact rows."""
        self.ensure_one()
        records = self.env["cmc.margin.fact"].search_fetch(
            [("run_id", "=", self.id)], [*FACT_KEYS, "dimension_keys", "quantity", "amount"])
        return [{
            "bucket": fact.bucket, "level": fact.level, "product_id": fact.product_id.id, "categ_id": fact.categ_id.id,
            "partner_id": fact.partner_id.id, "center_id": fact.center_id.id, "element_id": fact.element_id.id, "driver_id": fact.driver_id.id,
            "keys": fact.dimension_keys or {}, "quantity": fact.quantity, "amount": fact.amount,
        } for fact in records]

    def _cmc_object_figures(self, dimension, record_ids):
        """{record id: {quantity, revenue, variable, specific, specific_2, specific_3, cm1, cm2, cm3}}, zeros without facts.
        `specific` is the level 1 one."""
        self.ensure_one()
        ref = self._cmc_dimension_refs(self.company_id).get(dimension)
        if not ref:
            raise UserError(self.env._("%s is not a dimension of this company.", dimension))
        figures = {
            record_id: dict.fromkeys(("quantity", "revenue", "variable", "specific", "specific_2", "specific_3"), 0.0)
            for record_id in record_ids
        }
        for fact in self._cmc_facts():
            values = figures.get(dimension_value(fact, ref))
            if values is None:
                continue
            if fact["bucket"] == "revenue":
                values["revenue"] += fact["amount"]
                values["quantity"] += fact["quantity"]
            elif fact["bucket"].startswith("variable"):
                values["variable"] += fact["amount"]
            elif fact["bucket"] == "specific":
                values["specific" if fact["level"] == 1 else "specific_%s" % fact["level"]] += fact["amount"]
        for values in figures.values():
            values["cm1"] = values["revenue"] - values["variable"]
            values["cm2"] = values["cm1"] - values["specific"]
            values["cm3"] = values["cm2"] - values["specific_2"]
        return figures


class CmcMarginFact(models.Model):
    _name = "cmc.margin.fact"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Direct Costing Margin Fact"
    _order = "run_id, id"

    run_id = fields.Many2one("cmc.margin.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    bucket = fields.Selection(BUCKETS, required=True)
    level = fields.Integer(help="Level of the scheme of a specific fixed cost.")
    product_id = fields.Many2one("product.product", ondelete="restrict", index="btree_not_null")
    categ_id = fields.Many2one("product.category", string="Product Family", ondelete="restrict")
    partner_id = fields.Many2one("res.partner", string="Customer", ondelete="restrict")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", ondelete="restrict", index="btree_not_null")
    element_id = fields.Many2one("cmc.cost.element", string="Nature", ondelete="restrict")
    driver_id = fields.Many2one("cmc.cost.driver", ondelete="restrict")
    dimension_keys = fields.Json(help="Analytic accounts and attributes of the lines, for the other dimensions.")
    quantity = fields.Float(digits="Product Unit")
    amount = fields.Monetary(help="Revenue or cost, positive.")
