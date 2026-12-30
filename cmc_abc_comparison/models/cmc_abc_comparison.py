from collections import defaultdict
from statistics import median

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, formatLang

from odoo.addons.cmc_abc.models.cmc_abc_engine import ALIGNED_PERCENT
from odoo.addons.cmc_base.models.cmc_utils import spread


class CmcAbcComparison(models.Model):
    _name = "cmc.abc.comparison"
    _inherit = ["cmc.run.mixin"]
    _description = "Traditional and ABC Costing Comparison"
    _order = "date_to desc, id desc"

    name = fields.Char(required=True, default=lambda self: self.env._("Traditional and ABC Comparison"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    # why no check_company: a run of another company gets the message of the comparison, not the generic one
    costing_run_id = fields.Many2one(
        "cmc.costing.run", string="Full Costing Run", required=True, index=True, ondelete="restrict",
        domain="[('company_id', '=', company_id), ('cmc_confirmed', '=', True)]")
    abc_run_id = fields.Many2one(
        "cmc.abc.run", string="ABC Run", required=True, index=True, ondelete="restrict", domain="[('company_id', '=', company_id), ('cmc_confirmed', '=', True)]")
    date_from = fields.Date(related="costing_run_id.date_from", store=True)
    date_to = fields.Date(related="costing_run_id.date_to", store=True)
    highlight_percent = fields.Float(
        string="Highlight above %", compute="_compute_thresholds", store=True, readonly=False, precompute=True)
    volume_threshold = fields.Float(compute="_compute_thresholds", store=True, readonly=False, precompute=True, help="0 = median of the products.")
    complexity_threshold = fields.Float(compute="_compute_thresholds", store=True, readonly=False, precompute=True, help="0 = median of the products.")
    order_ids = fields.One2many("cmc.abc.comparison.order", "comparison_id", string="Quoted Orders", copy=True)
    line_ids = fields.One2many("cmc.abc.comparison.line", "comparison_id", string="Products")
    item_ids = fields.One2many("cmc.abc.comparison.item", "comparison_id", string="Perimeter Reconciliation")
    volume_limit = fields.Float(string="Volume Limit Used", readonly=True, copy=False)
    complexity_limit = fields.Float(string="Complexity Limit Used", readonly=True, copy=False)
    traditional_product_cost = fields.Monetary(string="Traditional Cost of the Products", readonly=True, copy=False)
    abc_product_cost = fields.Monetary(string="ABC Cost of the Products", readonly=True, copy=False)
    traditional_total = fields.Monetary(string="Traditional Total Cost", readonly=True, copy=False)
    abc_total = fields.Monetary(string="ABC Total Cost", readonly=True, copy=False)
    difference_total = fields.Monetary(string="Difference on the Products", readonly=True, copy=False)
    unexplained_difference = fields.Monetary(readonly=True, copy=False)
    traditional_result = fields.Monetary(string="Traditional Result", readonly=True, copy=False)
    abc_result = fields.Monetary(string="ABC Result", readonly=True, copy=False)
    footer_note = fields.Char(compute="_compute_footer_note")
    product_ids = fields.Many2many(
        "product.product", string="Products of the Runs", compute="_compute_product_ids", help="The products both runs hold: an order is quoted on one.")

    @api.depends("costing_run_id", "abc_run_id")
    def _compute_product_ids(self):
        for comparison in self:
            comparison.product_ids = comparison.costing_run_id.result_ids.product_id & comparison.abc_run_id.result_ids.product_id

    _cmc_input_fields = (
        "company_id", "costing_run_id", "abc_run_id", "highlight_percent", "volume_threshold", "complexity_threshold", "order_ids")
    _cmc_result_fields = ("line_ids", "item_ids")
    _cmc_output_fields = (
        "volume_limit", "complexity_limit", "traditional_product_cost", "abc_product_cost", "traditional_total", "abc_total", "difference_total",
        "unexplained_difference", "traditional_result", "abc_result")

    @api.depends("company_id")
    def _compute_thresholds(self):
        for comparison in self:
            company = comparison.company_id
            comparison.highlight_percent = company.cmc_cross_subsidy_threshold
            comparison.volume_threshold = company.cmc_quadrant_volume
            comparison.complexity_threshold = company.cmc_quadrant_complexity

    @api.depends_context("lang")
    def _compute_footer_note(self):
        self.footer_note = self.env._("This comparison supports strategy: the cost of the financial statements stays the one of full costing.")

    @api.constrains("company_id", "costing_run_id", "abc_run_id")
    def _check_runs(self):
        for comparison in self:
            costing, abc = comparison.costing_run_id, comparison.abc_run_id
            if (
                not costing.company_id == abc.company_id == comparison.company_id
                or (costing.date_from, costing.date_to) != (abc.date_from, abc.date_to)
                or costing._cmc_run_version() != abc._cmc_run_version()
            ):
                raise ValidationError(self.env._("Compare runs of the same company, period and version."))
            if not (costing.cmc_confirmed and abc.cmc_confirmed):
                raise ValidationError(self.env._("The comparison uses confirmed runs."))

    # ---- run lifecycle ----------------------------------------------------

    def _cmc_run_version(self):
        return self.costing_run_id._cmc_run_version()

    def _cmc_check_period_open(self, recompute=False):
        # why: it writes no fact of the period and reads two confirmed runs, so a closed month is no reason to refuse it
        return

    def _cmc_snapshot_inputs(self):
        # it reads two frozen runs, never the ledger: a late cost marks the origins
        return []

    def _cmc_measure_groups(self):
        return {run.id: {} for run in self}

    # ---- engine -----------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        self._check_runs()
        traditional = {result.product_id.id: result for result in self.costing_run_id.result_ids}
        abc = self._cmc_abc_products()
        self._cmc_check_orders(traditional, abc)
        lines, details = self._cmc_line_vals(traditional, abc)
        items, totals = self._cmc_item_vals(lines)
        limits = self._cmc_set_quadrants(lines)
        # why sudo: the engine is the only writer of the derived rows
        created = self.env["cmc.abc.comparison.line"].sudo().create(lines)
        self.env["cmc.abc.comparison.detail"].sudo().create(
            [{**row, "line_id": line.id} for line, rows in zip(created, details, strict=True) for row in rows])
        self.env["cmc.abc.comparison.item"].sudo().create(items)
        self.write({**totals, **limits})
        self._cmc_record_usage(self.costing_run_id)
        self._cmc_record_usage(self.abc_run_id)

    def _cmc_abc_products(self):
        """{product id: {"cost", "quantity", "traced", "object"}} of the ABC run. What a product passes to another product leaves it,
        so the cost of a component is not counted twice."""
        run = self.abc_run_id
        products = defaultdict(lambda: dict.fromkeys(("cost", "quantity", "traced", "object"), 0.0))
        product_of = {}
        for result in run.result_ids.filtered("product_id"):
            row = products[result.product_id.id]
            row["cost"] += result.amount
            row["quantity"] += result.quantity
            row["traced"] += result.traced_cost
            row["object"] += result.object_cost
            product_of[result.cost_object_id.id] = result.product_id.id
        passed = self.env["cmc.abc.flow"]._read_group(
            [("run_id", "=", run.id), ("source_object_id", "in", list(product_of)), ("target_object_id", "in", list(product_of))],
            ["source_object_id"], ["amount:sum"])
        for source, amount in passed:
            row = products[product_of[source.id]]
            row["cost"] -= amount
            row["object"] -= amount
        return dict(products)

    def _cmc_check_orders(self, traditional, abc):
        held = set(self.abc_run_id.result_ids.cost_object_id.ids)
        for order in self.order_ids:
            if order.cost_object_id and order.cost_object_id.id not in held:
                raise UserError(self.env._("The ABC run holds no cost for the order %s.", order.cost_object_id.display_name))
            if order.product_id.id not in traditional or order.product_id.id not in abc:
                raise UserError(self.env._("The product %s is not in both runs: its order cannot be compared.", order.product_id.display_name))

    def _cmc_line_vals(self, traditional, abc):
        """(values of the lines, values of the detail rows of each line)."""
        currency = self.currency_id
        activities = {cost.activity_id.id: cost for cost in self.abc_run_id.activity_cost_ids}
        consumed = defaultdict(dict)  # product id -> {activity id: (driver quantity, amount)}
        for product, activity, quantity, amount in self.env["cmc.abc.activity.result"]._read_group(
            [("run_id", "=", self.abc_run_id.id), ("product_id", "!=", False), ("unallocated", "=", False)],
            ["product_id", "activity_id"], ["driver_qty:sum", "amount:sum"],
        ):
            consumed[product.id][activity.id] = (quantity, amount)
        lines, details = [], []
        for product_id in {**traditional, **abc}:
            sheet, activity_based = traditional.get(product_id), abc.get(product_id)
            rows = self._cmc_detail_vals(sheet, activity_based, consumed.get(product_id, {}), activities)
            old = sheet.cost_complessivo if sheet else 0.0
            new = currency.round(activity_based["cost"]) if activity_based else 0.0
            volume = sheet.produced_qty if sheet else activity_based["quantity"]
            revenue = sheet.revenue if sheet else 0.0
            line = {
                "comparison_id": self.id, "product_id": product_id, "volume": volume, "revenue": revenue,
                "traditional_cost": old, "traditional_unit_cost": sheet.unit_cost_complessivo if sheet else 0.0,
                "traditional_margin": revenue - old if sheet else 0.0, "abc_cost": new,
                "abc_unit_cost": new / activity_based["quantity"] if activity_based and activity_based["quantity"] else 0.0,
                "abc_margin": revenue - new if sheet and activity_based else 0.0,
                "center_ids": sheet.quota_ids.center_id.ids if sheet else [],
                "difference_amount": 0.0, "difference_percent": 0.0, "is_highlighted": False, "costing_flag": False, "quadrant": False,
                "main_activity_id": False, "main_activity_amount": 0.0, "complexity_index": 0.0, "note": False, "only_method": False,
            }
            if not (sheet and activity_based):
                line["note"] = self.env._("present only in the traditional method") if sheet else self.env._("present only in the ABC method")
                line["only_method"] = "traditional" if sheet else "abc"
            else:
                difference = currency.round(new - old)
                percent = difference / old * 100 if old else 0.0
                line.update(
                    difference_amount=difference, difference_percent=percent,
                    is_highlighted=float_compare(abs(percent), self.highlight_percent, precision_digits=4) > 0,
                    costing_flag=("aligned" if abs(percent) < ALIGNED_PERCENT else "over" if percent < 0 else "under") if old else False,
                )
            by_activity = [row for row in rows if row["kind"] == "activity"]
            for row in rows:
                row["is_main_cause"] = False
            if by_activity:
                main = max(by_activity, key=lambda row: abs(row["difference"]))
                main["is_main_cause"] = True
                line.update(main_activity_id=main["activity_id"], main_activity_amount=main["abc_amount"])
            if volume:
                complex_cost = sum(row["abc_amount"] for row in by_activity if activities[row["activity_id"]].cost_level in ("batch", "product"))
                line["complexity_index"] = complex_cost / volume
            lines.append(line)
            details.append(rows)
        return lines, details

    def _cmc_detail_vals(self, sheet, activity_based, consumed, activities):
        """Direct cost, activities, centers and other objects: the rows add up to the difference of the product. The traditional
        quota of a base meets the activities with the same driver that the product consumes, split by their driver quantity."""
        currency = self.currency_id
        rows = []

        def add(kind, traditional=0.0, abc=0.0, **vals):
            traditional, abc = currency.round(traditional), currency.round(abc)
            if kind == "activity" or traditional or abc:
                rows.append({"kind": kind, "traditional_amount": traditional, "abc_amount": abc, "difference": currency.round(abc - traditional), **vals})

        same_driver = defaultdict(dict)  # driver id -> {activity id: driver quantity}
        for activity_id, (quantity, _amount) in consumed.items():
            if activities[activity_id].driver_id:
                same_driver[activities[activity_id].driver_id.id][activity_id] = quantity
        charged = defaultdict(float)
        for quota in sheet.quota_ids if sheet else ():
            weights = same_driver.get(quota.driver_id.id)
            if weights:
                for activity_id, part in spread(quota.amount, weights, currency.rounding).items():
                    charged[activity_id] += part
            else:
                add("center", quota.amount, center_id=quota.center_id.id, driver_id=quota.driver_id.id, driver_qty=quota.driver_qty, rate=quota.coefficient)
        add("direct", sheet.cost_primo if sheet else 0.0, activity_based["traced"] if activity_based else 0.0)
        if sheet:
            add("center", sheet.cost_comm_admin)
        for activity_id, (quantity, amount) in consumed.items():
            cost = activities[activity_id]
            add("activity", charged[activity_id], amount, activity_id=activity_id, center_id=cost.center_id.id, driver_id=cost.driver_id.id,
                driver_qty=quantity, rate=cost.rate)
        if activity_based:
            add("object", abc=activity_based["object"])
        return rows

    def _cmc_item_vals(self, lines):
        """(rows of the perimeter reconciliation, header totals). Each side is read from its own run."""
        currency = self.currency_id
        costing, abc = self.costing_run_id, self.abc_run_id
        products = self.env["product.product"].browse([line["product_id"] for line in lines])
        jobs = self._cmc_job_transfers()
        items = [
            ("product", product.display_name, line["traditional_cost"], line["abc_cost"], product.id)
            for line, product in zip(lines, products, strict=True)
        ]
        old_products = currency.round(sum(line["traditional_cost"] for line in lines))
        new_products = currency.round(sum(line["abc_cost"] for line in lines))
        # the period cost that no level of the sheet, or the spread by units, has brought to a product
        if costing._cmc_is_sheet():
            reached = sum(costing.result_ids.sheet_line_ids.filtered(lambda row: row.kind == "functional" and row.center_id).mapped("amount"))
        else:
            reached = sum(costing.result_ids.mapped("cost_comm_admin"))
        capacity = costing.capacity_ids
        perimeter = [
            ("period", self.env._("Period costs"), costing._period_pool()[0] - reached, 0.0),
            ("jobs", self.env._("Timesheet hours transferred to jobs"), jobs, jobs),
            ("structure", self.env._("Business-sustaining cost"), 0.0, abc.sustaining_cost),
            ("unused", self.env._("Unused capacity"), costing.unabsorbed_cost - sum(capacity.mapped("over_absorbed_cost")), abc.unused_capacity_cost),
            ("unallocated", self.env._("Not allocated"), 0.0, abc.unallocated_amount + abc.unassigned_cost),
            ("other_objects", self.env._("Borne by other cost objects"), sum(capacity.mapped("other_absorbed_cost")), abc.total_object_cost - new_products - jobs),
        ]
        perimeter = [(code, label, currency.round(old), currency.round(new)) for code, label, old, new in perimeter]
        old_total = currency.round(old_products + sum(row[2] for row in perimeter))
        new_total = currency.round(new_products + sum(row[3] for row in perimeter))
        unexplained = currency.round(old_total - new_total)
        if float_compare(abs(unexplained), self.company_id.cmc_abc_tolerance, precision_rounding=currency.rounding) > 0:
            raise UserError(self.env._(
                "In the common perimeter the totals differ by %s. Check that both runs read the same period and the same cost base;"
                " the tolerance is set in the Settings.", formatLang(self.env, abs(unexplained), currency_obj=currency)))
        revenue = currency.round(sum(line["revenue"] for line in lines) + costing.other_revenue)
        perimeter += [
            ("total", self.env._("Total cost"), old_total, new_total),
            ("revenue", self.env._("Revenue"), revenue, revenue),
            ("result", self.env._("Result"), currency.round(revenue - old_total), currency.round(revenue - new_total)),
        ]
        items += [(*row, False) for row in perimeter]
        vals = [
            {"comparison_id": self.id, "code": code, "label": label, "traditional_amount": old, "abc_amount": new, "product_id": product_id}
            for code, label, old, new, product_id in items
        ]
        return vals, {
            "traditional_product_cost": old_products, "abc_product_cost": new_products, "traditional_total": old_total, "abc_total": new_total,
            "difference_total": currency.round(sum(line["difference_amount"] for line in lines)), "unexplained_difference": unexplained,
            "traditional_result": currency.round(revenue - old_total), "abc_result": currency.round(revenue - new_total),
        }

    def _cmc_job_transfers(self):
        """Cost a labour transfer moved from the final centers to the jobs. A full costing without cost sheets reads the centers
        after that relief and only the direct lines of products, so the job side reaches the ABC run alone."""
        costing = self.costing_run_id
        if costing._cmc_is_sheet() or not self.abc_run_id.trace_direct:
            return 0.0
        # why sudo: the transfers read the ledger of every center; the figure is the company's, not the user's share
        legs = costing._final_centers().sudo()._cmc_transfer_legs(costing.date_from, costing.date_to, costing.company_id)
        # why sudo: a certified figure must not depend on whose lines the user can see; company and period are the scope
        Line = self.env["account.analytic.line"].sudo()
        ((booked,),) = Line._cmc_cost_read_group(Domain(Line._cmc_transfer_leg_domain()) & Domain([
            ("company_id", "=", costing.company_id.id), ("date", ">=", costing.date_from), ("date", "<=", costing.date_to),
            ("cmc_cost_object_id", "!=", False), ("cmc_cost_object_id.res_model", "!=", "product.product"),
        ]))
        relieved = -sum(total for total, *_rest in legs.values())
        return costing.company_id.currency_id.round(max(min(relieved, booked), 0.0))

    def _cmc_set_quadrants(self, lines):
        """Put the products of both methods in the volume/complexity matrix. A volume at the limit is low, a complexity at it is high."""
        both = [line for line in lines if not line["note"]]
        volume = self.volume_threshold or (median(line["volume"] for line in both) if both else 0.0)
        complexity = self.complexity_threshold or (median(line["complexity_index"] for line in both) if both else 0.0)
        for line in both:
            line["quadrant"] = "%s_volume_%s_complexity" % (
                "high" if line["volume"] > volume else "low", "high" if line["complexity_index"] >= complexity else "low")
        return {"volume_limit": volume, "complexity_limit": complexity}
