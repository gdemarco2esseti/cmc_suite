from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_repr

SCHEMES = [("margins", "Margins, period costs below the line"), ("full", "Full cost by product"), ("contribution", "Variable and fixed costs")]


class CmcIncomeStatement(models.TransientModel):
    """FS-0210: the management income statement of a costing run. Every row is rounded to the cent and the margins add up the rows shown."""

    _name = "cmc.income.statement"
    _inherit = ["cmc.reclass.mixin"]
    _description = "Management Income Statement"

    valuation_id = fields.Many2one(
        "cmc.inventory.valuation", string="Period", required=True, ondelete="cascade", domain="[('state', '=', 'done'), ('company_id', 'in', allowed_company_ids)]",
    )
    compare_id = fields.Many2one(
        "cmc.inventory.valuation", string="Compare With", ondelete="set null", domain="[('state', '=', 'done'), ('id', '!=', valuation_id), ('company_id', '=', company_id)]",
    )
    company_id = fields.Many2one(related="valuation_id.company_id")
    currency_id = fields.Many2one(related="valuation_id.currency_id")
    name = fields.Char(related="valuation_id.costing_run_id.name")
    date_from = fields.Date(related="valuation_id.date_from")
    date_to = fields.Date(related="valuation_id.date_to")
    scheme = fields.Selection(SCHEMES, required=True, default=lambda self: self.env.company.cmc_income_scheme)
    column_by = fields.Selection([("product", "Product"), ("category", "Product line")], string="Columns", required=True, default="product")
    period_cost = fields.Monetary(compute="_compute_reconciliation")
    closing_value = fields.Monetary(string="- Closing Inventories", compute="_compute_reconciliation")
    opening_value = fields.Monetary(string="+ Opening Inventories", compute="_compute_reconciliation")
    margin_change = fields.Monetary(string="+ Internal Margin Eliminated", compute="_compute_reconciliation")
    expected_cost = fields.Monetary(string="= Expected Costs", compute="_compute_reconciliation")
    statement_cost = fields.Monetary(string="Costs in the Statement", compute="_compute_reconciliation")
    rounding_difference = fields.Monetary(string="Rounding", compute="_compute_reconciliation")
    is_reconciled = fields.Boolean(compute="_compute_reconciliation")
    reconciliation_message = fields.Char(compute="_compute_reconciliation")

    # ---- opening ------------------------------------------------------------

    @api.model
    def action_open_last(self):
        Run = self.env["cmc.costing.run"]
        run = Run.search([("state", "=", "done"), ("base", "in", ("pools", "single_value", "single")), ("company_id", "=", self.env.company.id)], limit=1)
        if not run:
            raise UserError(self.env._("Compute a costing run on the cost pools before the management income statement."))
        return self._cmc_open(run)

    @api.model
    def _cmc_open(self, run):
        valuation = self.env["cmc.inventory.valuation"].search([("costing_run_id", "=", run.id), ("state", "=", "done")], limit=1)
        if not valuation:
            raise UserError(self.env._("Compute the inventory valuation of %s before the management income statement.", run._cmc_period_text()))
        statement = self.create({"valuation_id": valuation.id, "scheme": run.company_id.cmc_income_scheme})
        return {
            "type": "ir.actions.act_window", "name": self.env._("Management Income Statement"), "res_model": self._name, "res_id": statement.id, "view_mode": "form",
        }

    # ---- figures ------------------------------------------------------------

    def _cmc_cells(self, valuation):
        """[(key, label, {product: cost})] of the rows split by product, each cell rounded."""
        currency = valuation.currency_id
        cells = {key: {} for key in ("revenue", "direct", "centers", "commercial", "full", "economic", "variable")}
        for line in valuation.line_ids:
            product, result = line.product_id, line.result_id
            level = valuation.valuation_level
            opening, closing = line["opening_%s" % level], line["closing_%s" % level]
            cells["revenue"][product] = currency.round(result.revenue)
            cells["direct"][product] = currency.round(line.opening_prime + line.production_prime - line.closing_prime)
            cells["centers"][product] = currency.round(
                (opening - line.opening_prime) + (line.production_industrial - line.production_prime) - (closing - line.closing_prime))
            cells["variable"][product] = currency.round(line.opening_variable + line.production_variable - line.closing_variable)
            levels = defaultdict(float)
            for row in result.sheet_line_ids.filtered(lambda row: row.kind == "functional"):
                levels[row.level] += row.amount
            for key in ("commercial", "full", "economic"):
                cells[key][product] = currency.round(levels[key])
        return cells

    def _cmc_period_rows(self, valuation):
        """[(key, label, cost, category)] of the costs of the period no product carries."""
        run = valuation.costing_run_id
        rows = []
        for (level, categ, partner), capacity in run.capacity_ids.grouped(lambda row: (row.unused_level, row.unused_categ_id, row.unused_partner_id)).items():
            target = {"product_line": categ, "customer": partner}.get(level)
            label = self.env._("Unused capacity - %s", target.display_name) if target else self.env._("Unused capacity")
            rows.append(("unused_%s_%s" % (level, target.id if target else 0), label, sum(capacity.mapped("unabsorbed_cost")), categ if level == "product_line" else None))
        merged = {}
        for key, label, amount, categ in rows:
            merged[label] = (key, label, merged.get(label, (0, 0, 0.0))[2] + amount, categ)
        previous = valuation.previous_id
        return [row for row in (
            *merged.values(),
            ("over", self.env._("Over-absorbed costs"), -sum(run.capacity_ids.mapped("over_absorbed_cost")), None),
            ("jobs", self.env._("Jobs and other costs not on the products"), valuation.jobs_cost, None),
            ("services", self.env._("Differences on internal services"), valuation.service_difference, None),
            ("margin", self.env._("Internal margin in inventories"), valuation.internal_margin - previous.internal_margin, None),
            ("period", self.env._("Other costs of the period"), valuation.other_period_cost, None),
        ) if not valuation.currency_id.is_zero(row[2])]

    def _cmc_statement(self, valuation, scheme):
        """[{key, label, kind, products: {product: amount} or None, categ, total}]"""
        # why sudo: who may open the statement reads the whole of it; the valuation itself was read as the user
        valuation.check_access("read")
        valuation = valuation.sudo()
        currency = valuation.currency_id
        cells, period = self._cmc_cells(valuation), self._cmc_period_rows(valuation)
        products = list(cells["revenue"])
        rows = []

        def add(key, label, kind, values=None, total=None, categ=None):
            total = currency.round(sum(values.values()) if total is None else total)
            rows.append({"key": key, "label": label, "kind": kind, "products": values, "categ": categ, "total": total})
            return total

        def minus(first, *others):
            return {product: currency.round(first[product] - sum(other[product] for other in others)) for product in products}

        other_revenue = valuation.costing_run_id.other_revenue
        revenue = add("revenue", self.env._("Revenue"), "revenue", cells["revenue"])
        if scheme == "contribution":
            add("variable", self.env._("Variable costs of the goods sold"), "subtract", cells["variable"])
            contribution = add("contribution", self.env._("Contribution margin"), "subtotal", minus(cells["revenue"], cells["variable"]))
            if other_revenue:
                add("other_revenue", self.env._("Revenue without a product cost"), "revenue", total=other_revenue)
            stock = sum(line.closing_variable - line.opening_variable for line in valuation.line_ids)
            result = currency.round(revenue + other_revenue - valuation.cost_entered + stock)
            add("fixed", self.env._("Fixed costs and costs of the period"), "subtract", total=contribution + other_revenue - result)
            add("result", self.env._("Operating result"), "result", total=result)
            full = {row["key"]: row["total"] for row in self._cmc_statement(valuation, "full")}["result"]
            level = valuation.valuation_level
            inventories = sum(
                (line["closing_%s" % level] - line.closing_variable) - (line["opening_%s" % level] - line.opening_variable) for line in valuation.line_ids)
            add("full_result", self.env._("Operating result at full cost"), "info", total=full)
            add("fixed_stock", self.env._("Fixed costs in the change of inventories"), "info", total=inventories)
            return rows
        add("direct", self.env._("Direct costs of the goods sold"), "subtract", cells["direct"])
        first = minus(cells["revenue"], cells["direct"])
        add("margin1", self.env._("1st margin"), "subtotal", first)
        add("centers", self.env._("Productive centers"), "subtract", cells["centers"])
        second = minus(first, cells["centers"])
        reached = add("margin2", self.env._("2nd margin (industrial margin)"), "subtotal", second)
        functional = [("commercial", self.env._("Commercial")), ("full", self.env._("Administration"))]
        if scheme == "full":
            for key, label in functional:
                add(key, label, "subtract", cells[key])
            by_product = minus(second, cells["commercial"], cells["full"])
            reached = add("product_result", self.env._("Product result"), "subtotal", by_product)
        if other_revenue:
            reached += add("other_revenue", self.env._("Revenue without a product cost"), "revenue", total=other_revenue)
        for key, label, amount, categ in period:
            reached -= add(key, label, "subtract", total=amount, categ=categ)
        if scheme == "margins":
            for key, label in functional:
                reached -= add(key, label, "subtract", total=sum(cells[key].values()))
        add("result", self.env._("Operating result"), "result", total=reached)
        if any(cells["economic"].values()):
            split = scheme == "full"
            figurative = sum(cells["economic"].values())
            add("economic", self.env._("Figurative costs"), "subtract", cells["economic"] if split else None, total=figurative)
            add("economic_result", self.env._("Economic-technical result"), "result", minus(by_product, cells["economic"]) if split else None, total=reached - figurative)
        return rows

    @api.depends("valuation_id")
    def _compute_reconciliation(self):
        for statement in self:
            valuation = statement.valuation_id
            currency = valuation.currency_id
            rows = [row for row in statement._cmc_statement(valuation, "full") if row["kind"] == "subtract" and row["key"] != "economic"] if valuation else []
            level = valuation.valuation_level
            lines = valuation.line_ids
            statement.period_cost = valuation._cmc_live_cost() if valuation else 0.0
            statement.closing_value = sum(lines.mapped("closing_%s" % level)) if valuation else 0.0
            statement.opening_value = sum(lines.mapped("opening_%s" % level)) if valuation else 0.0
            statement.margin_change = valuation.internal_margin - valuation.previous_id.internal_margin
            statement.expected_cost = statement.period_cost - statement.closing_value + statement.opening_value + statement.margin_change
            statement.statement_cost = sum(row["total"] for row in rows)
            difference = currency.round(statement.expected_cost - statement.statement_cost) if valuation else 0.0
            statement.rounding_difference = difference
            tolerance = 0.01 * sum(len(row["products"] or [1]) for row in rows)
            statement.is_reconciled = abs(difference) <= tolerance + 1e-6
            # what was booked and no run read, clean of the cents of rounding
            late = currency.round(statement.period_cost - valuation.cost_entered) if valuation else 0.0
            statement.reconciliation_message = False if statement.is_reconciled else self.env._(
                "The income statement does not reconcile with the costs of the period: difference %s.", float_repr(late or difference, currency.decimal_places))

    # ---- table and print ------------------------------------------------------

    @api.depends("valuation_id", "compare_id", "scheme", "column_by")
    def _compute_cmc_reclass_json(self):
        return super()._compute_cmc_reclass_json()

    def _cmc_reclass(self):
        self.ensure_one()
        if not self.valuation_id:
            return False
        rows = self._cmc_statement(self.valuation_id, self.scheme)
        products = self.env["product.product"].union(*(product for row in rows for product in row["products"] or ()))
        by_category = self.column_by == "category"
        # why sudo: the names of the products of a statement the user may read
        groups = products.sudo().categ_id if by_category else products.sudo()
        columns = [{"key": str(group.id), "label": group.display_name} for group in groups]
        compared = {}
        if self.compare_id:
            columns.append({"key": "compare", "label": self.compare_id.costing_run_id._cmc_period_text()})
            compared = {row["key"]: row for row in self._cmc_statement(self.compare_id, self.scheme)}
        table = []
        for row in rows + [row for key, row in compared.items() if key not in {row["key"] for row in rows}]:
            own = row is not compared.get(row["key"])
            values = defaultdict(float)
            for product, amount in ((row["products"] or {}) if own else {}).items():
                values[str((product.sudo().categ_id if by_category else product).id)] += amount
            if own and by_category and row["categ"] and row["categ"] in groups:
                values[str(row["categ"].id)] = row["total"]
            if row["key"] in compared:
                values["compare"] = compared[row["key"]]["total"]
            table.append({"label": row["label"], "kind": row["kind"], "values": dict(values) or None, "total": row["total"] if own else 0.0})
        payload = self._reclass_payload(self.env._("Management Income Statement"), columns, table)
        payload["digits"] = self.currency_id.decimal_places
        payload["subtitle"] = "%s · %s · %s" % (
            payload["subtitle"], dict(self._fields["scheme"]._description_selection(self.env))[self.scheme], self.valuation_id.costing_run_id._cmc_capacity_text())
        return payload

    def _cmc_check_printable(self):
        for statement in self:
            if not statement.is_reconciled:
                raise UserError(statement.reconciliation_message)

    def action_print(self):
        self._cmc_check_printable()
        return self.env.ref("cmc_full_costing.action_report_income_statement").report_action(self)
