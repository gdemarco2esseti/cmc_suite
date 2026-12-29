from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import float_is_zero, float_repr, format_date

from odoo.addons.cmc_base.models.cmc_utils import month_range, qty_rounding, spread

from .cmc_cost_pool import CAPACITY_LEVELS, FUNCTIONAL_LEVELS, LEVELS, UNUSED_LEVELS, VALUE_BASES
from .cmc_costing import CmcCostingRun as BaseCostingRun

PRECISE = (16, 6)


class CmcCostingRun(models.Model):
    """FS-0206..0208: the full cost read from the cost pools of the configuration, with the sheet of each product.

    The older bases («multiple», and «single» with typed lines) keep the engine of cmc_costing.py."""

    _inherit = "cmc.costing.run"

    _cmc_input_fields = (*BaseCostingRun._cmc_input_fields, "value_base", "configuration_id", "capacity_reference", "sold_measure_id")
    _cmc_output_fields = (*BaseCostingRun._cmc_output_fields, "warning_text", "other_revenue")

    base = fields.Selection(
        selection_add=[("pools", "Cost pools of the configuration"), ("single_value", "Single base on value")],
        ondelete={"pools": "set default", "single_value": "set default"},
    )
    value_base = fields.Selection(VALUE_BASES, string="Value", default="prime")
    configuration_id = fields.Many2one(
        "cmc.cost.configuration", string="Cost Configuration", check_company=True, help="Empty: the default one of the company.",
    )
    capacity_reference = fields.Selection(
        [("pool", "As set on each pool"), *CAPACITY_LEVELS], string="Reference Capacity", required=True, default="pool",
        help="The capacity the fixed cost of the pools is divided by. Another choice than the pools' one serves to compare.",
    )
    sold_measure_id = fields.Many2one(
        "cmc.cost.driver", string="Sold Quantity Measure", check_company=True, domain="[('measure_kind', '=', 'statistical')]",
        default=lambda self: self.env.ref("cmc_account.cmc_measure_sold_qty", raise_if_not_found=False),
    )
    warning_text = fields.Text(string="Warnings", readonly=True, copy=False)
    is_sheet = fields.Boolean(compute="_compute_is_sheet")
    other_revenue = fields.Monetary(readonly=True, copy=False, help="Revenue of the period on services and products with no cost sheet in this run.")

    @api.depends("base", "line_ids")
    def _compute_is_sheet(self):
        for run in self:
            run.is_sheet = run._cmc_is_sheet()

    def _cmc_period_text(self):
        self.ensure_one()
        if len(month_range(self.date_from, self.date_to)) == 1:
            return format_date(self.env, self.date_from, date_format="MMMM yyyy")
        return "%s - %s" % (format_date(self.env, self.date_from), format_date(self.env, self.date_to))

    def _cmc_is_sheet(self):
        return self.base in ("pools", "single_value") or (self.base == "single" and self.single_driver_id and not self.line_ids)

    def _cmc_compute(self):
        if not self._cmc_is_sheet():
            return super()._cmc_compute()
        self.ensure_one()
        solution = self._cmc_sheet_solve(self.base)
        self._cmc_store_sheet(solution)
        self._cmc_record_usage(self.closing_run_id)

    def _cmc_used_feeder_keys(self):
        keys = set(super()._cmc_used_feeder_keys())
        if self._cmc_is_sheet():
            drivers = self.sold_measure_id | self._cmc_pools().driver_id
            keys |= {
                profile["key"] for profile in self.env["cmc.measure.quantity"]._cmc_feeder_profiles()
                if (self.env.ref(profile["driver"]) if isinstance(profile["driver"], str) else profile["driver"]) in drivers
            }
        return list(keys)

    # ---- facts ------------------------------------------------------------

    def _cmc_pools(self):
        # why sudo: engine, scoped by company and period
        return self.env["cmc.cost.pool"].sudo().search([
            ("company_id", "=", self.company_id.id), ("use_actual", "=", True), ("date_from", "<=", self.date_to),
            "|", ("date_to", "=", False), ("date_to", ">=", self.date_from),
        ])

    def _cmc_measure_by_product(self, driver, center=None):
        """({product id: quantity}, quantity of what is not a product) of a measure in the period."""
        domain = Domain("driver_id", "=", driver.id)
        if center:
            domain &= Domain("center_id", "=", center.id)
        # why sudo: engine reads inside the run company perimeter
        rows = self.env["cmc.measure.quantity"].sudo()._read_group(self._cmc_fact_domain(domain), ["cost_object_id"], ["quantity:sum"])
        by_product, others = defaultdict(float), 0.0
        for obj, quantity in rows:
            if obj.res_model == "product.product":
                by_product[obj.res_id] += quantity
            else:
                others += quantity
        return dict(by_product), others

    def _cmc_direct_lines(self, centers):
        """{(product id, nature, center id, behavior): cost} of the direct lines stamped with a product."""
        # why sudo: a certified figure must not depend on whose lines the user can see
        Line = self.env["account.analytic.line"].sudo()
        base = Domain(Line._cmc_cost_base_domain()) & Domain([
            ("cmc_directness", "=", "direct"), ("company_id", "in", [False, self.company_id.id]), ("date", ">=", self.date_from), ("date", "<=", self.date_to),
            ("cmc_cost_object_id.res_model", "=", "product.product"), ("cmc_cost_object_id.company_id", "=", self.company_id.id),
        # why: a work order moves its hours to the product at the hourly cost of the work center; here the pool charges the same
        # hours at the rate of the period, on the gross cost of the center: keeping the transfer would count them twice
        ]) & ~Domain(Line._cmc_capacity_excluded_domain())
        rows = []
        for plan, accounts in centers.grouped("plan_id").items():
            column = plan._column_name()
            rows += Line._cmc_cost_read_group(
                base & Domain(column, "in", accounts.ids) & Line._cmc_first_center_domain(column),
                [column, "cmc_cost_object_id", "cmc_cost_element_id", "cmc_behavior"],
            )
        products = self._cmc_object_products(row[1].id for row in rows)
        costs = defaultdict(float)
        for center, obj, element, behavior, cost in rows:
            costs[products[obj.id], element, center.id, behavior] += cost
        return dict(costs)

    def _cmc_revenues(self):
        """{product id: revenue}: the invoices, else the revenue lines stamped with a product."""
        Item = self.env["account.move.line"].sudo() if "account.move.line" in self.env else None  # why sudo: totals of the run company
        if Item is not None and hasattr(Item, "_cmc_revenue_read_group"):
            invoiced = {product.id: amount for product, amount in Item._cmc_revenue_read_group(self.company_id, self.date_from, self.date_to, ["product_id"]) if amount}
            if invoiced:
                return invoiced
        Line = self.env["account.analytic.line"].sudo()  # why sudo: see above
        rows = Line._read_group(
            Domain([
                ("company_id", "=", self.company_id.id), ("date", ">=", self.date_from), ("date", "<=", self.date_to), ("cmc_excluded", "=", False),
                ("amount", ">", 0), ("cmc_behavior", "=", False), ("cmc_cost_object_id.res_model", "=", "product.product"),
            ]) & ~Domain(Line._cmc_revenue_excluded_domain()),
            ["cmc_cost_object_id"], ["amount:sum"],
        )
        products = self._cmc_object_products(obj.id for obj, _amount in rows)
        revenue = defaultdict(float)
        for obj, amount in rows:
            revenue[products[obj.id]] += amount
        return dict(revenue)

    # ---- solution (pure: writes nothing) -----------------------------------

    def _cmc_sheet_solve(self, method, reference=None, driver=None):
        """The full cost of the period with one method. `reference` and `driver` replace the ones of the run, to compare.
        {"rows": [pool rows], "sheets": {product id: sheet}, "warnings", "functional"}."""
        self.ensure_one()
        closing = self.closing_run_id.sudo()  # why sudo: engine figures of the closing of the run company
        if closing.state != "done":
            raise UserError(self.env._("The localization and closing run must be computed or confirmed."))
        if not self.produced_measure_id:
            raise UserError(self.env._("Indicate the measure of the produced quantity: without it no unit cost can be computed."))
        profile = self.configuration_id or self.env["cmc.cost.configuration"]._cmc_default_for(self.company_id)
        self.env["cmc.measure.quantity"].sudo()._cmc_refresh_feeders(  # why sudo: feeders write engine facts of the run company
            self.date_from, self.date_to, company=self.company_id, keys=self._cmc_used_feeder_keys())
        warnings = []
        centers = self._final_centers().sudo()
        # the final centers are read gross; what an auxiliary center gave to jobs or orders has already left the closing
        others = closing.line_ids.filtered(lambda line: line.center_type in ("auxiliary", "intermediate")).center_id
        for center, leg in others._cmc_transfer_legs(self.date_from, self.date_to, self.company_id).items():
            if any(leg):
                raise UserError(self.env._(
                    "The center %s is not a final center and part of its hours went straight to jobs or manufacturing orders: "
                    "move those hours to a final center before using the cost pools.", others.browse(center).display_name,
                ))
        direct = self._cmc_direct_lines(centers)
        produced = self._cmc_measure_by_product(self.produced_measure_id)[0]
        sold = self._cmc_measure_by_product(self.sold_measure_id)[0] if self.sold_measure_id else {}
        revenue = self._cmc_revenues()
        products = {**dict.fromkeys(self.product_ids.ids), **dict.fromkeys(produced), **dict.fromkeys(sold), **dict.fromkeys(key[0] for key in direct),
                    **dict.fromkeys(closing.quota_ids.product_id.ids)}
        products = self.env["product.product"].browse(sorted(product for product in products if product)).exists()
        prime = self._cmc_sheet_prime(profile, products, direct, produced)
        rows = self._cmc_pool_rows(method, reference, driver or self.single_driver_id, centers, direct, products, prime, produced, warnings)
        used = {product for row in rows for product in row["use"]}
        missing = set(used) - set(products.ids)
        products |= self.env["product.product"].browse(sorted(missing))
        for product in missing:
            prime[product] = self._cmc_empty_prime()
        sheets = self._cmc_sheets(profile, products, prime, rows, produced, sold, revenue, warnings)
        other_revenue = sum(revenue.values()) - sum(sheet["revenue"] for sheet in sheets.values())
        return {"rows": rows, "sheets": sheets, "warnings": warnings, "profile": profile, "other_revenue": other_revenue}

    @staticmethod
    def _cmc_empty_prime():
        return {"materials": 0.0, "labour": 0.0, "other": 0.0, "variable": 0.0, "above": defaultdict(float), "origin": "standard"}

    def _cmc_sheet_prime(self, profile, products, direct, produced):
        """{product id: {materials, labour, other, variable, above: {level: cost}, origin}}: totals of the period."""
        placed = {element.id: line.level for line in profile.line_ids for element in line.element_ids if line.level in FUNCTIONAL_LEVELS}
        prime = {product.id: self._cmc_empty_prime() for product in products}
        if self.prime_cost_source == "actual":
            for (product, element, _center, behavior), cost in direct.items():
                row = prime[product]
                row["origin"] = "actual"
                if element.id in placed:
                    row["above"][placed[element.id]] += cost
                    continue
                row[{"materials": "materials", "personnel": "labour"}.get(element.cmc_economic_class, "other")] += cost
                if behavior == "variable":
                    row["variable"] += cost
        for product, price in self._direct_cost(products).items():
            row = prime[product]
            if row["origin"] != "actual":
                # the standard price is one figure: it does not say how much is material and how much is labour
                row["other"] = row["variable"] = price * produced.get(product, 0.0)
                row["origin"] = "standard" if self.prime_cost_source == "standard" else "standard_fallback"
        return prime

    def _cmc_pool_costs(self, centers, direct):
        """[(pool, center id, fixed, variable)]: the second total of each productive center, divided among its pools."""
        currency = self.company_id.currency_id
        totals = centers._cmc_fixed_variable_pools(self.date_from, self.date_to, self.company_id, closing_run=self.closing_run_id)
        cells = defaultdict(lambda: [0.0, 0.0])
        # why sudo: the matrix the closing froze, localized costs included
        for cell in self.closing_run_id.sudo().cost_analysis_ids.filtered(lambda line: line.state == "pre" and line.center_id in centers):
            cells[cell.center_id.id, cell.element_id.id][0] += cell.amount
            cells[cell.center_id.id, cell.element_id.id][1] += cell.amount_variable
        for (_product, element, center, behavior), cost in direct.items():
            cells[center, element.id][0] -= cost
            cells[center, element.id][1] -= cost if behavior == "variable" else 0.0
        by_center = self._cmc_pools().grouped("center_id")
        result = []
        for center in centers:
            fixed, variable = totals.get(center.id, (0.0, 0.0))
            pools = by_center.get(center, self.env["cmc.cost.pool"])
            rest = pools.filtered(lambda pool: not pool.element_ids)[:1]
            for pool in pools - rest:
                total = currency.round(sum(cells[center.id, element.id][0] for element in pool.element_ids))
                part = currency.round(sum(cells[center.id, element.id][1] for element in pool.element_ids))
                fixed, variable = currency.round(fixed - (total - part)), currency.round(variable - part)
                result.append((pool, center, currency.round(total - part), part))
            if currency.is_zero(fixed) and currency.is_zero(variable):
                continue
            if not rest:
                raise UserError(self.env._(
                    "The center %(center)s belongs to no cost pool for %(amount)s: its cost does not reach the products.",
                    center=center.code or center.name, amount=float_repr(fixed + variable, currency.decimal_places),
                ))
            result.append((rest, center, fixed, variable))
        return result

    def _cmc_pool_use(self, pool, products, prime, produced, warnings):
        """({product id: base}, base used by what is not a product) of one pool."""
        if pool.base_type != "quantity":
            return self._cmc_value_use(pool.base_type, prime), 0.0
        if pool.consumption_source == "manual":
            use = defaultdict(float)
            for line in self.line_ids.filtered(lambda line: line.center_id == pool.center_id and line.driver_id == pool.driver_id):
                use[line.product_id.id] += line.driver_qty
            return dict(use), 0.0
        if pool.consumption_source == "standard":
            unit = pool._cmc_standard_use(products)
            use = {product: quantity * produced.get(product, 0.0) for product, quantity in unit.items() if produced.get(product)}
            others = 0.0
        else:
            use, others = self._cmc_measure_by_product(pool.driver_id, pool.center_id)
            if not use:
                use = pool._cmc_product_use(self)
                others = max(others - sum(use.values()), 0.0)
        for product in products.filtered(lambda product: produced.get(product.id) and not use.get(product.id)):
            warnings.append(self.env._(
                "The product %(product)s was produced (%(quantity)g) but has no %(driver)s on %(center)s.",
                product=product.display_name, quantity=produced[product.id], driver=pool.driver_id.name, center=pool.center_id.code or pool.center_id.name,
            ))
        return use, others

    @staticmethod
    def _cmc_value_use(value_base, prime):
        keys = {"labour": ("labour",), "materials": ("materials",), "prime": ("materials", "labour", "other")}[value_base]
        return {product: value for product, row in prime.items() if (value := sum(row[key] for key in keys))}

    def _cmc_pool_rows(self, method, reference, driver, centers, direct, products, prime, produced, warnings):
        """One row per pool: cost, base, capacity, rates, what the products absorb and what stays unused."""
        costs = self._cmc_pool_costs(centers, direct) if method == "pools" else None
        rows = []
        if costs is None:
            totals = centers._cmc_fixed_variable_pools(self.date_from, self.date_to, self.company_id, closing_run=self.closing_run_id).values()
            fixed, variable = (sum(part) for part in zip(*totals)) if totals else (0.0, 0.0)
            if method == "single_value":
                driver, use, others = self.env["cmc.cost.driver"], self._cmc_value_use(self.value_base, prime), 0.0
            else:
                use, others = self._cmc_measure_by_product(driver)
            name = dict(self._fields["value_base"]._description_selection(self.env))[self.value_base] if method == "single_value" else driver.name
            rows.append(self._cmc_pool_row(self.env["cmc.cost.pool"], name, self.env["account.analytic.account"], driver, fixed, variable, use, others, "actual", warnings))
            return rows
        for pool, center, fixed, variable in costs:
            use, others = self._cmc_pool_use(pool, products, prime, produced, warnings)
            level = reference or (self.capacity_reference if self.capacity_reference != "pool" else pool.reference_capacity)
            if pool.base_type != "quantity":
                level = "actual"
            rows.append(self._cmc_pool_row(pool, pool.name, center, pool.driver_id, fixed, variable, use, others, level, warnings))
        return rows

    def _cmc_pool_row(self, pool, name, center, driver, fixed, variable, use, others, level, warnings):
        currency = self.company_id.currency_id
        actual = sum(use.values()) + others
        label = center.code or center.name or self.env._("Company")
        unit = driver.name or name
        if float_is_zero(actual, precision_rounding=qty_rounding(self.env)):
            if level == "actual" and not currency.is_zero(fixed + variable):
                raise UserError(self.env._(
                    "The center %(center)s has no %(driver)s in %(period)s: its cost (%(amount)s) cannot be charged. "
                    "Choose the practical capacity as reference or move the cost to the period.",
                    center=label, driver=unit, period=self._cmc_period_text(), amount=float_repr(fixed + variable, currency.decimal_places),
                ))
            actual = 0.0
        capacity = actual if level == "actual" else pool._cmc_reference_capacity(self, level)
        rate_fixed = fixed / capacity if capacity else 0.0
        rate_variable = variable / actual if actual else 0.0
        unused = over = 0.0
        if actual > capacity:
            over = currency.round(rate_fixed * (actual - capacity))
            warnings.append(self.env._(
                "%(center)s worked %(actual)g %(driver)s, above its %(level)s capacity of %(capacity)g: review the estimate of the capacity.",
                center=label, actual=actual, driver=unit, capacity=capacity, level=dict(self._fields["capacity_reference"]._description_selection(self.env))[level].lower(),
            ))
        else:
            unused = currency.round(rate_fixed * (capacity - actual))
        if not actual and not currency.is_zero(variable):
            # no volume to divide it by: it is a cost of the period, as the capacity nobody used
            unused = currency.round(unused + variable)
        return {
            "pool": pool, "name": name, "center": center, "driver": driver, "level": level, "fixed": fixed, "variable": variable, "use": use, "others": others,
            "actual": actual, "capacity": capacity, "rate_fixed": rate_fixed, "rate_variable": rate_variable, "unused": unused, "over": over,
            "absorbed": currency.round(fixed + variable - unused + over),
        }

    def _cmc_sheets(self, profile, products, prime, rows, produced, sold, revenue, warnings):
        """{product id: sheet}. Unit costs come from figures not rounded; the volumes they hold for are on the sheet."""
        sheets = {}
        charges = defaultdict(list)
        # why sudo: engine figures of the closing of the run company
        for charge in self.closing_run_id.sudo().quota_ids.filtered("product_id"):
            charges[charge.product_id.id].append(charge)
        for product in products:
            pid, direct = product.id, prime[product.id]
            volume, sales = produced.get(pid, 0.0), sold.get(pid, 0.0)
            sheet = {
                "product": product, "produced": volume, "sold": sales, "revenue": revenue.get(pid, 0.0), "origin": direct["origin"], "lines": [], "note": False,
                "unit": dict.fromkeys(("prime", "conversion", "industrial", "commercial", "full", "economic", "variable"), 0.0), "above": direct["above"],
            }
            sheets[pid] = sheet
            total_prime = direct["materials"] + direct["labour"] + direct["other"]
            centers = sum((row["rate_fixed"] + row["rate_variable"]) * row["use"].get(pid, 0.0) for row in rows) + sum(charge.amount for charge in charges[pid])
            center_variable = sum(row["rate_variable"] * row["use"].get(pid, 0.0) for row in rows) + sum(charge.amount_variable for charge in charges[pid])
            sheet["totals"] = {"prime": total_prime, "centers": centers, "variable": direct["variable"] + center_variable}
            if not volume:
                last = self._cmc_last_sheet(product) if sales else None
                if last:
                    sheet["unit"].update({level: last["unit_%s" % level] for level in ("prime", "conversion", "industrial", "variable")})
                    sheet["note"] = self.env._(
                        "Industrial cost of %(last)s (no production in %(period)s).", last=last.run_id._cmc_period_text(), period=self._cmc_period_text(),
                    )
                    sheet["lines"].append(self._cmc_sheet_line("center", self.env._("Industrial cost carried over"), "industrial", last.unit_industrial, 0.0))
                elif total_prime or centers:
                    warnings.append(self.env._("The product %s has costs but no produced quantity: its unit cost cannot be computed.", product.display_name))
                continue
            for key, label in (("materials", self.env._("Materials")), ("labour", self.env._("Direct labour")), ("other", self.env._("Other direct costs"))):
                if direct[key]:
                    sheet["lines"].append(self._cmc_sheet_line("direct", label, "prime", direct[key] / volume, direct[key]))
            for row in rows:
                quantity = row["use"].get(pid, 0.0)
                rate = row["rate_fixed"] + row["rate_variable"]
                if quantity:
                    sheet["lines"].append(self._cmc_sheet_line(
                        "center", row["name"], "industrial", rate * quantity / volume, rate * quantity, rate=rate, base=quantity / volume,
                        center_id=row["center"].id, pool_id=row["pool"].id, driver_id=row["driver"].id,
                    ))
            for charge in charges[pid]:
                sheet["lines"].append(self._cmc_sheet_line(
                    "center", charge.provider_id.display_name, "industrial", charge.amount / volume, charge.amount, rate=charge.coefficient,
                    base=charge.base_value / volume, center_id=charge.provider_id.id, driver_id=charge.driver_id.id,
                ))
            sheet["unit"].update(
                prime=total_prime / volume, conversion=(direct["labour"] + centers) / volume, industrial=(total_prime + centers) / volume,
                variable=(direct["variable"] + center_variable) / volume,
            )
        self._cmc_functional_costs(profile, sheets, prime, warnings)
        return sheets

    def _cmc_last_sheet(self, product):
        """The last computed sheet of the product before this run, for what is sold from stock."""
        # why sudo: engine, a unit cost of the run company
        return self.env["cmc.costing.result"].sudo().search([
            ("product_id", "=", product.id), ("company_id", "=", self.company_id.id), ("run_id.state", "=", "done"), ("run_id.date_to", "<", self.date_from),
            ("produced_qty", ">", 0), ("unit_industrial", ">", 0),
        ], order="date_to desc, id desc", limit=1)

    @staticmethod
    def _cmc_sheet_line(kind, name, level, unit, total, rate=0.0, base=0.0, **links):
        return {"kind": kind, "name": name, "level": level, "unit_amount": unit, "amount": total, "rate": rate, "base_quantity": base, **links}

    def _cmc_functional_costs(self, profile, sheets, prime, warnings):
        """Commercial, administrative and figurative costs on what is sold: rate x the base of a unit."""
        currency = self.company_id.currency_id
        # why sudo: engine figures of the closing of the run company
        residual = {line.center_id: line.cost_residual for line in self.closing_run_id.sudo().line_ids if not line.center_type}
        placed = profile.line_ids.center_ids | profile.period_center_ids
        for center, amount in residual.items():
            if center not in placed and not currency.is_zero(amount):
                raise UserError(self.env._("Indicate the allocation base of %s or declare it a period cost.", center.display_name))
        products = self.env["product.product"].browse(list(sheets))
        figurative_direct, figurative = self._cmc_figurative_amounts(products)
        lines = {line.level: line for line in profile.line_ids}
        reached = "industrial"
        for level in FUNCTIONAL_LEVELS:
            line = lines.get(level, self.env["cmc.cost.configuration.line"])
            for sheet in sheets.values():
                sheet["unit"][level] = sheet["unit"][reached]
            costs = [(center.display_name, center, residual[center]) for center in line.center_ids if not currency.is_zero(residual.get(center, 0.0))]
            if level == "economic" and not currency.is_zero(figurative):
                costs.append((self.env._("Figurative costs"), self.env["account.analytic.account"], figurative))
            base = self._cmc_functional_base(line, sheets, prime) if costs else {}
            total = sum(unit * sheets[pid]["sold"] for pid, unit in base.items())
            for name, center, amount in costs:
                if float_is_zero(total, precision_digits=6):
                    warnings.append(self.env._("%(name)s: the base of its level is zero, its cost (%(amount)s) stays a cost of the period.",
                                               name=name, amount=float_repr(amount, currency.decimal_places)))
                    continue
                rate = amount / total
                for pid, unit in base.items():
                    if unit:
                        sheets[pid]["unit"][level] += rate * unit
                        sheets[pid]["lines"].append(self._cmc_sheet_line(
                            "functional", name, level, rate * unit, rate * unit * sheets[pid]["sold"], rate=rate, base=unit, center_id=center.id, driver_id=line.driver_id.id,
                        ))
            for pid, sheet in sheets.items():
                own = sheet["above"].get(level, 0.0) + (figurative_direct.get(pid, 0.0) if level == "economic" else 0.0)
                volume = sheet["sold"] or sheet["produced"]
                if own and volume:
                    sheet["unit"][level] += own / volume
                    sheet["lines"].append(self._cmc_sheet_line("functional", self.env._("Direct costs of the level"), level, own / volume, own))
            reached = level

    def _cmc_functional_base(self, line, sheets, prime):
        """{product id: base of one unit sold}."""
        if line.base == "driver":
            quantities = self._cmc_measure_by_product(line.driver_id)[0]
            return {pid: quantities.get(pid, 0.0) / sheet["sold"] for pid, sheet in sheets.items() if sheet["sold"]}
        units = {
            "revenue": lambda pid, sheet: sheet["revenue"] / sheet["sold"], "industrial": lambda pid, sheet: sheet["unit"]["industrial"],
            "full": lambda pid, sheet: sheet["unit"]["full"], "prime": lambda pid, sheet: sheet["unit"]["prime"],
            "materials": lambda pid, sheet: prime[pid]["materials"] / sheet["produced"] if sheet["produced"] else 0.0,
            "labour": lambda pid, sheet: prime[pid]["labour"] / sheet["produced"] if sheet["produced"] else 0.0,
        }
        read = units[line.base or ("full" if line.level == "economic" else "industrial")]
        return {pid: read(pid, sheet) for pid, sheet in sheets.items() if sheet["sold"]}

    # ---- storage ----------------------------------------------------------

    def _cmc_store_sheet(self, solution):
        currency = self.company_id.currency_id
        rounding = currency.rounding
        capacity_vals, quotas = [], defaultdict(list)
        for row in solution["rows"]:
            pool = row["pool"]
            weights = {**row["use"], False: row["others"]} if row["others"] else row["use"]
            parts = spread(row["absorbed"], weights, rounding) if row["actual"] else {}
            variables = spread(row["variable"], weights, rounding) if row["actual"] else {}
            for product, quantity in row["use"].items():
                quotas[product].append({
                    "center_id": row["center"].id, "driver_id": row["driver"].id, "coefficient": row["rate_fixed"] + row["rate_variable"], "driver_qty": quantity,
                    "amount": parts[product], "amount_variable": variables[product], "amount_fixed": currency.round(parts[product] - variables[product]),
                })
            capacity_vals.append({
                "run_id": self.id, "name": row["name"], "pool_id": pool.id, "center_id": row["center"].id, "driver_id": row["driver"].id,
                "fixed_cost": row["fixed"], "variable_cost": row["variable"], "reference_level": row["level"], "capacity_practical": row["capacity"],
                "capacity_used": row["actual"], "capacity_unused": max(row["capacity"] - row["actual"], 0.0), "fixed_rate": row["rate_fixed"],
                "variable_rate": row["rate_variable"], "coefficient": row["rate_fixed"] + row["rate_variable"], "absorbed_cost": row["absorbed"],
                "other_absorbed_cost": parts.get(False, 0.0), "fixed_charged": currency.round(row["fixed"] - row["unused"]), "unabsorbed_cost": row["unused"],
                "over_absorbed_cost": row["over"], "unused_level": pool.unused_level or "company", "unused_categ_id": pool.unused_categ_id.id,
                "unused_partner_id": pool.unused_partner_id.id,
            })
        self._cmc_add_product_charges(defaultdict(float), defaultdict(float), quotas)
        # why sudo: the engine is the only writer of the derived rows
        self.env["cmc.costing.capacity"].sudo().create(capacity_vals)
        refs = self._reference_prices(self.env["product.product"].browse(list(solution["sheets"])))
        res_vals = [self._cmc_sheet_vals(sheet, quotas[pid], refs.get(pid, 0.0)) for pid, sheet in solution["sheets"].items()]
        self.env["cmc.costing.result"].sudo().create(res_vals)
        self.write({
            "unabsorbed_cost": sum(vals["unabsorbed_cost"] for vals in capacity_vals), "warning_text": "\n".join(dict.fromkeys(solution["warnings"])) or False,
            "configuration_id": solution["profile"].id, "other_revenue": currency.round(solution["other_revenue"]),
        })
        self._publish_rates(res_vals, self._product_objects(self.env["product.product"].browse(list(solution["sheets"]))))
        self._cmc_publish_pool_rates(solution["rows"])

    def _cmc_publish_pool_rates(self, rows):
        """The rate of each center on its base, for the jobs (one center, one base: a second pool on the same base adds up)."""
        rates = defaultdict(float)
        for row in rows:
            if row["center"] and row["driver"]:
                rates[row["center"], row["driver"], "total"] += row["rate_fixed"] + row["rate_variable"]
                rates[row["center"], row["driver"], "variable"] += row["rate_variable"]
                rates[row["center"], row["driver"], "fixed"] += row["rate_fixed"]
        # why sudo: rates of a run are engine rows (the context carries the run sentinel)
        self.env["cmc.rate"].sudo()._cmc_publish(self, [
            {"holder": center, "driver": driver, "component": component, "date": month, "value": value}
            for (center, driver, component), value in rates.items() for month in month_range(self.date_from, self.date_to)
        ])

    def _cmc_sheet_vals(self, sheet, quotas, reference_price):
        currency = self.company_id.currency_id
        unit, volume, sold = sheet["unit"], sheet["produced"], sheet["sold"]
        industrial = currency.round(sheet["totals"]["prime"]) + sum(quota["amount"] for quota in quotas)
        functional = currency.round((unit["full"] - unit["industrial"]) * sold)
        figurative = currency.round((unit["economic"] - unit["full"]) * sold)
        prime = currency.round(sheet["totals"]["prime"])
        lines, level_rows = [], dict(LEVELS)
        cumulative = {"prime": ("direct",), "industrial": ("center",), "commercial": ("functional",), "full": ("functional",), "economic": ("functional",)}
        sequence = 0
        for level in (key for key in level_rows if key != "conversion"):
            for line in (line for line in sheet["lines"] if line["level"] == level and line["kind"] in cumulative[level]):
                sequence += 1
                lines.append((0, 0, {**line, "sequence": sequence}))
            sequence += 1
            lines.append((0, 0, {
                "kind": "level", "level": level, "name": level_rows[level], "unit_amount": unit[level], "sequence": sequence,
                "amount": unit[level] * (volume if level in ("prime", "industrial") else sold),
            }))
        digits = self.env["decimal.precision"].precision_get("Product Price")
        return {
            "run_id": self.id, "product_id": sheet["product"].id, "prime_cost_origin": sheet["origin"], "produced_qty": volume, "sold_qty": sold,
            "revenue": sheet["revenue"], "sale_price": sheet["revenue"] / sold if sold else 0.0, "sheet_note": sheet["note"],
            "cost_primo": prime, "cost_indiretto": currency.round(industrial - prime), "cost_industriale": industrial, "cost_comm_admin": functional,
            "cost_complessivo": currency.round(industrial + functional), "cost_figurativo": figurative,
            "cost_economico_tecnico": currency.round(industrial + functional + figurative),
            "cost_variable": currency.round(sheet["totals"]["variable"]), "cost_fixed": currency.round(industrial + functional - sheet["totals"]["variable"]),
            **{"unit_%s" % level: value for level, value in unit.items()},
            "unit_cost_primo": round(unit["prime"], digits), "unit_cost_industriale": round(unit["industrial"], digits), "unit_cost_complessivo": round(unit["full"], digits),
            "unit_cost_economico_tecnico": round(unit["economic"], digits), "unit_cost_variable": round(unit["variable"], digits),
            "unit_cost_fixed": round(unit["full"] - unit["variable"], digits), "price_cost_plus": currency.round(unit["full"] * (1 + self.markup_percent / 100)),
            "standard_price_ref": currency.round(reference_price), "std_price_delta": currency.round(unit["industrial"] - reference_price) if unit["industrial"] else 0.0,
            "std_price_delta_not_computable": not unit["industrial"], "quota_ids": [(0, 0, quota) for quota in quotas], "sheet_line_ids": lines,
        }

    def _cmc_capacity_text(self):
        """The reference capacity of the pools, in words: it goes next to every unit cost."""
        self.ensure_one()
        labels = dict(self._fields["capacity_reference"]._description_selection(self.env))
        # why sudo: the words only, for who reads one sheet
        levels = dict.fromkeys(self.sudo().capacity_ids.mapped("reference_level"))
        return self.env._("%s capacity", " / ".join(labels[level].lower() for level in levels if level)) if any(levels) else ""

    def action_compare_methods(self):
        self.ensure_one()
        wizard = self.env["cmc.costing.compare"].create({"run_id": self.id, "driver_id": self.single_driver_id.id})
        wizard.action_compare()
        return {"type": "ir.actions.act_window", "name": self.env._("Compare Methods"), "res_model": wizard._name, "res_id": wizard.id, "view_mode": "form", "target": "new"}


class CmcCostingResult(models.Model):
    _inherit = "cmc.costing.result"

    date_from = fields.Date(related="run_id.date_from", store=True)
    date_to = fields.Date(related="run_id.date_to", store=True)
    sold_qty = fields.Float(string="Sold Quantity", digits="Product Unit")
    revenue = fields.Monetary()
    sale_price = fields.Float(digits=PRECISE)
    unit_prime = fields.Float(string="Prime Cost per Unit", digits=PRECISE)
    unit_conversion = fields.Float(string="Conversion Cost per Unit", digits=PRECISE, help="Direct labour and centers, without materials.")
    unit_industrial = fields.Float(string="Industrial Cost per Unit", digits=PRECISE)
    unit_commercial = fields.Float(string="Industrial + Commercial per Unit", digits=PRECISE)
    unit_full = fields.Float(string="Full Cost per Unit", digits=PRECISE)
    unit_economic = fields.Float(string="Economic-technical Cost per Unit", digits=PRECISE)
    unit_variable = fields.Float(string="Variable Industrial Cost per Unit", digits=PRECISE)
    sheet_note = fields.Char(string="Note")
    sheet_line_ids = fields.One2many("cmc.costing.sheet.line", "result_id", string="Cost Sheet")
    volume_note = fields.Char(string="Reference Volume", compute="_compute_volume_note")

    @api.depends("product_id", "run_id")
    def _compute_display_name(self):
        for result in self:
            result.display_name = " - ".join(filter(None, (result.product_id.display_name, result.run_id.display_name)))

    @api.depends("produced_qty", "sold_qty", "run_id")
    def _compute_volume_note(self):
        for result in self:
            result.volume_note = self.env._(
                "%(produced)g produced / %(sold)g sold · %(capacity)s", produced=result.produced_qty, sold=result.sold_qty, capacity=result.run_id._cmc_capacity_text(),
            )


class CmcCostingSheetLine(models.Model):
    _name = "cmc.costing.sheet.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Product Cost Sheet Line"
    _order = "result_id, sequence, id"

    result_id = fields.Many2one("cmc.costing.result", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="result_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="result_id.currency_id")
    product_id = fields.Many2one(related="result_id.product_id", store=True)
    date_from = fields.Date(related="result_id.date_from", store=True)
    volume_note = fields.Char(related="result_id.volume_note")
    sequence = fields.Integer()
    kind = fields.Selection([("direct", "Direct"), ("center", "Center"), ("functional", "Functional"), ("level", "Level")], required=True)
    level = fields.Selection(LEVELS, required=True)
    name = fields.Char(required=True)
    center_id = fields.Many2one("account.analytic.account", index="btree_not_null", ondelete="restrict")
    pool_id = fields.Many2one("cmc.cost.pool", index="btree_not_null", ondelete="restrict")
    driver_id = fields.Many2one("cmc.cost.driver", ondelete="restrict")
    base_quantity = fields.Float(string="Base per Unit", digits=PRECISE)
    rate = fields.Float(digits=PRECISE)
    unit_amount = fields.Float(string="Per Unit", digits=PRECISE)
    amount = fields.Float(string="Total", digits=PRECISE, help="Not rounded: the figures of the sheet are rounded when shown.")

    def action_open_origin(self):
        """From a center row to what it is made of: the cost analysis cells of the center in the closing."""
        self.ensure_one()
        if not self.center_id:
            raise UserError(self.env._("This row has no center behind it."))
        return {
            "type": "ir.actions.act_window", "name": self.env._("Cost of %s", self.center_id.display_name), "res_model": "cmc.cost.analysis.line", "view_mode": "list",
            "domain": [("run_id", "=", self.result_id.run_id.closing_run_id.id), ("center_id", "=", self.center_id.id), ("state", "=", "post")],
        }

    def _cmc_perimeter_center(self):
        return self.center_id

    def _cmc_perimeter_job(self):
        return False


class CmcCostingCapacity(models.Model):
    _inherit = "cmc.costing.capacity"
    _rec_name = "name"

    name = fields.Char(string="Pool")
    date_from = fields.Date(related="run_id.date_from", store=True)
    date_to = fields.Date(related="run_id.date_to", store=True)
    # a single base has no center
    center_id = fields.Many2one(required=False, string="Center", index=True)
    pool_id = fields.Many2one("cmc.cost.pool", string="Cost Pool", index="btree_not_null", ondelete="restrict")
    driver_id = fields.Many2one("cmc.cost.driver", string="Base", ondelete="restrict")
    reference_level = fields.Selection(CAPACITY_LEVELS, string="Reference", default="practical")
    capacity_practical = fields.Float(string="Reference Capacity")
    capacity_unused = fields.Float(string="Unused", digits="Product Unit")
    variable_rate = fields.Float(digits=PRECISE)
    fixed_rate = fields.Float(digits=PRECISE)
    coefficient = fields.Float(digits=PRECISE, aggregator=None, help="Variable share on the actual volume + fixed share on the reference capacity.")
    absorbed_cost = fields.Monetary()
    other_absorbed_cost = fields.Monetary(string="Absorbed by Other Objects", help="Used by jobs or without a product.")
    over_absorbed_cost = fields.Monetary(help="Fixed cost charged above the cost, when the actual volume exceeds the reference capacity.")
    unused_level = fields.Selection(UNUSED_LEVELS, string="Assigned To")
    unused_categ_id = fields.Many2one("product.category", string="Product Line", ondelete="restrict")
    unused_partner_id = fields.Many2one("res.partner", string="Customer", ondelete="restrict")
    previous_coefficient = fields.Float(compute="_compute_previous", digits=PRECISE)
    coefficient_change = fields.Float(string="Change %", compute="_compute_previous", digits=(16, 2))

    @api.depends("coefficient", "pool_id", "date_from")
    def _compute_previous(self):
        rows = self.search([("pool_id", "in", self.pool_id.ids), ("date_from", "<", max(self.filtered("date_from").mapped("date_from"), default=fields.Date.today()))],
                           order="date_from desc, id desc") if self.pool_id else self.browse()
        for row in self:
            previous = next((other for other in rows if other.pool_id == row.pool_id and row.date_from and other.date_from < row.date_from), None) if row.pool_id else None
            row.previous_coefficient = previous.coefficient if previous else 0.0
            row.coefficient_change = (row.coefficient / previous.coefficient - 1) * 100 if previous and previous.coefficient else 0.0

    def action_open_curve(self):
        self.ensure_one()
        wizard = self.env["cmc.costing.curve"].create({"capacity_id": self.id})
        wizard.action_compute_curve()
        return wizard._cmc_reopen()

    def _cmc_perimeter_center(self):
        return self.center_id

    def _cmc_perimeter_job(self):
        return False


class CmcCostingCurve(models.TransientModel):
    """FS-0207: Cu = v + CF / Q of one pool, and what a full unit cost hides at another volume."""

    _name = "cmc.costing.curve"
    _description = "Unit Cost Curve of a Pool"

    capacity_id = fields.Many2one("cmc.costing.capacity", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="capacity_id.currency_id")
    volume_from = fields.Float(compute="_compute_range", store=True, readonly=False)
    volume_to = fields.Float(compute="_compute_range", store=True, readonly=False)
    step = fields.Float(compute="_compute_range", store=True, readonly=False)
    estimate_volume = fields.Float(help="Volume you want the total cost of.")
    estimate_warning = fields.Char(compute="_compute_estimate_warning")
    line_ids = fields.One2many("cmc.costing.curve.line", "wizard_id")

    @api.model_create_multi
    def create(self, vals_list):
        wizards = super().create(vals_list)
        # the stored volumes are computed in sudo: the reader must follow the center they come from
        wizards.capacity_id.check_access("read")
        return wizards

    def write(self, vals):
        result = super().write(vals)
        if "capacity_id" in vals:
            self.capacity_id.check_access("read")
        return result

    @api.depends("capacity_id")
    def _compute_range(self):
        for wizard in self:
            top = max(wizard.capacity_id.capacity_practical, wizard.capacity_id.capacity_used)
            wizard.volume_from, wizard.volume_to, wizard.step = top / 2, top * 1.25, top / 8

    @api.depends("estimate_volume", "capacity_id")
    def _compute_estimate_warning(self):
        for wizard in self:
            row, volume = wizard.capacity_id, wizard.estimate_volume
            unit = row.variable_rate + row.fixed_cost / row.capacity_used if row.capacity_used else 0.0
            wizard.estimate_warning = False
            if volume and volume < row.capacity_used:
                wizard.estimate_warning = self.env._(
                    "%(unit).4f x %(volume)g = %(wrong).2f underestimates the cost: at %(volume)g it is %(right).2f (fixed %(fixed).2f + %(rate).4f x %(volume)g).",
                    unit=unit, volume=volume, wrong=unit * volume, right=row.fixed_cost + row.variable_rate * volume, fixed=row.fixed_cost, rate=row.variable_rate,
                )

    def action_compute_curve(self):
        self.ensure_one()
        if self.volume_from <= 0 or self.step <= 0 or self.volume_to < self.volume_from:
            raise UserError(self.env._("Indicate a range of volumes greater than zero and its step."))
        count = int((self.volume_to - self.volume_from) / self.step + 1e-9) + 1
        if count > 200:
            raise UserError(self.env._("Too many points: choose a larger step."))
        row = self.capacity_id
        volumes = [self.volume_from + index * self.step for index in range(count)]
        self.line_ids = [(5, 0, 0)] + [(0, 0, {"volume": volume, "unit_cost": row.variable_rate + row.fixed_cost / volume}) for volume in volumes]
        return self._cmc_reopen()

    def _cmc_reopen(self):
        return {"type": "ir.actions.act_window", "name": self.env._("Unit Cost Curve"), "res_model": self._name, "res_id": self.id, "view_mode": "form", "target": "new"}


class CmcCostingCurveLine(models.TransientModel):
    _name = "cmc.costing.curve.line"
    _description = "Unit Cost Curve Point"
    _order = "volume"

    wizard_id = fields.Many2one("cmc.costing.curve", required=True, ondelete="cascade")
    volume = fields.Float()
    unit_cost = fields.Float(digits=PRECISE)


class CmcCostingCompare(models.TransientModel):
    """FS-0206: how much cost moves between products from one base to several."""

    _name = "cmc.costing.compare"
    _description = "Compare Allocation Methods"

    run_id = fields.Many2one("cmc.costing.run", required=True, ondelete="cascade")
    driver_id = fields.Many2one("cmc.cost.driver", string="Single Quantity Base")
    line_ids = fields.One2many("cmc.costing.compare.line", "wizard_id")
    signal_text = fields.Text(string="Signals", readonly=True)

    def action_compare(self):
        self.ensure_one()
        run, threshold = self.run_id, self.run_id.company_id.cmc_cross_subsidy_threshold

        def indirect(method, driver=None):
            # the actual volume for every method: here only the base changes
            solution = run._cmc_sheet_solve(method, reference="actual", driver=driver)
            return {
                pid: sheet["unit"]["industrial"] - sheet["unit"]["prime"] for pid, sheet in solution["sheets"].items() if sheet["produced"]
            }

        multiple = indirect("pools")
        single = indirect("single", self.driver_id) if self.driver_id else {}
        value = indirect("single_value")
        lines, signals = [], []
        for pid, unit in multiple.items():
            change = (single.get(pid, 0.0) / unit - 1) * 100 if unit and single else 0.0
            change_value = (value.get(pid, 0.0) / unit - 1) * 100 if unit else 0.0
            lines.append((0, 0, {
                "product_id": pid, "multiple": unit, "single": single.get(pid, 0.0), "single_value": value.get(pid, 0.0), "change": change, "change_value": change_value,
                "is_signal": max(abs(change), abs(change_value)) > threshold,
            }))
            for percent, name in ((change, self.driver_id.name), (change_value, self.env._("value"))):
                if abs(percent) > threshold:
                    signals.append(self.env._(
                        "%(product)s: indirect cost %(percent)+.2f%% with a single base on %(base)s. Possible cross-subsidy: consider activity-based costing.",
                        product=self.env["product.product"].browse(pid).display_name, percent=percent, base=name,
                    ))
        self.write({"line_ids": [(5, 0, 0)] + lines, "signal_text": "\n".join(signals) or False})
        return {"type": "ir.actions.act_window", "name": self.env._("Compare Methods"), "res_model": self._name, "res_id": self.id, "view_mode": "form", "target": "new"}


class CmcCostingCompareLine(models.TransientModel):
    _name = "cmc.costing.compare.line"
    _description = "Compare Allocation Methods: Product"

    wizard_id = fields.Many2one("cmc.costing.compare", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product")
    multiple = fields.Float(string="Multiple Base", digits=(16, 4))
    single = fields.Float(string="Single Quantity Base", digits=(16, 4))
    single_value = fields.Float(string="Single Value Base", digits=(16, 4))
    change = fields.Float(string="Quantity %", digits=(16, 2))
    change_value = fields.Float(string="Value %", digits=(16, 2))
    is_signal = fields.Boolean(string="Signal")
