from collections import defaultdict
from statistics import median

from odoo import api, models
from odoo.exceptions import UserError
from odoo.fields import Command, Domain
from odoo.tools import float_compare, float_round, format_date, formatLang

from odoo.addons.cmc_account.models.account_move_line import REVENUE_TYPES
from odoo.addons.cmc_base.models.cmc_utils import month_range, month_start, spread

from .cmc_abc_activity import PROFIT_LAYERS

REFUND_TYPES = ("out_refund", "in_refund")
# what a customer row hands to the area and agent rows
LAYER_BASE = (
    "revenue", "off_invoice_amount", "variable_cost", "product_sustaining_cost", "distribution_cost", "service_cost", "capital_charge",
)


class CmcProfitRun(models.Model):
    _inherit = "cmc.profit.run"

    # ---- helpers ------------------------------------------------------------

    def _cmc_round(self, amount):
        return float_round(amount, precision_rounding=self.currency_id.rounding)

    def _cmc_commercial_map(self, partner_ids):
        """{partner id: commercial partner id} in one read."""
        rows = self.env["res.partner"].browse(list(partner_ids)).read(["commercial_partner_id"], load=False)
        return {row["id"]: row["commercial_partner_id"] for row in rows}

    def _cmc_attribute_map(self, records, code):
        """{record id: attribute value id}, in one query."""
        return {rid: value_id for value_id, ids in records._cmc_group_by_attribute(code).items() if value_id for rid in ids}

    def _cmc_by_commercial(self, rows, commercial):
        """Sum the (partner, amount) rows by commercial partner id (0 = none)."""
        total = defaultdict(float)
        for partner, amount in rows:
            total[commercial.get(partner.id, partner.id) or 0] += amount or 0.0
        return total

    # ---- sources ------------------------------------------------------------

    def _cmc_check_sources(self):
        abc, version, fin = self.abc_run_id, self.cost_version_id, self.fin_analysis_id
        self._cmc_check_statement_method()
        for origin in (abc, version, fin):
            if origin and origin.state != "done":
                raise UserError(origin._cmc_not_computed_message())
        self._cmc_check_capital_keys()
        if abc:
            self._cmc_check_abc(abc)
        source = self._cmc_service_source()
        if source == "none" and not self.without_service_costs:
            raise UserError(self.env._(
                "The source of the service costs is missing: link an ABC run, define the simplified service drivers, "
                "or tick \"Without Service Costs\" to compute the product margins only.",
            ))
        if source == "drivers":
            centers = [center.id for pool in self.service_pool_ids for center in pool.center_ids]
            if len(centers) != len(set(centers)):
                raise UserError(self.env._("A cost center sits in two service pools: its cost would be charged twice."))
        for origin in (abc, version, fin):
            if origin:
                self._cmc_record_usage(origin)

    def _cmc_check_statement_method(self):
        """Extension point of the ABC statement."""

    def _cmc_check_capital_keys(self):
        # the keys split the capital of the financial analysis: a total off 100 leaves part of it nowhere (or counts it twice)
        if self.fin_analysis_id and self.sbu_line_ids:
            total = sum(self.sbu_line_ids.mapped("capital_key"))
            if abs(total - 100.0) > 0.01 + 1e-9:
                raise UserError(self.env._("The capital keys of the SBUs must add up to 100%% (now %s%%).", round(total, 2)))

    def _cmc_check_abc_span(self, abc):
        if not (abc.date_from and abc.date_to):
            raise UserError(self.env._(
                "The ABC run \"%s\" has no period: link an ABC run whose dates lie inside the span of this run.", abc.display_name,
            ))
        if not (self.date_from <= abc.date_from and abc.date_to <= self.date_to):
            raise UserError(self.env._(
                "The ABC run \"%(run)s\" (%(date_from)s - %(date_to)s) lies outside the span of this run: link an ABC run inside it.",
                run=abc.display_name, date_from=format_date(self.env, abc.date_from), date_to=format_date(self.env, abc.date_to),
            ))

    def _cmc_check_abc(self, abc):
        self._cmc_check_abc_span(abc)
        # existence only: a run serving cost to no product, customer nor channel gives the same margin at every layer
        Result = self.env["cmc.abc.result"]
        serves_objects = Result.search_count([
            ("run_id", "=", abc.id), ("cost_object_id.object_type", "in", ("customer", "channel")),
        ], limit=1)
        if not (serves_objects or self.env["cmc.abc.flow"].search_count(self._cmc_product_flow_domain(abc), limit=1)):
            raise UserError(self.env._(
                "The ABC run \"%s\" assigns no cost to products, customers or channels: every margin layer would be the same. "
                "Check the cost level of its activities, or remove the ABC run from this run.", abc.display_name,
            ))

    @api.model
    def _cmc_product_flow_domain(self, abc):
        return Domain([
            ("run_id", "=", abc.id), ("stage", "=", "object"), ("source_activity_id.cost_level", "=", "product"),
            ("target_object_id.res_model", "=", "product.product"),
        ])

    # ---- readers (AD-111 / AD-114: grouped, never per line) -------------------

    def _cmc_read_facts(self):
        """{(product id, commercial partner id, user id, month): {revenue, quantity}}."""
        Line = self.env["account.move.line"]
        company = self.company_id
        groupby = ("product_id", "partner_id", "move_id.invoice_user_id", "date:month")
        revenue = Line._cmc_revenue_read_group(company, self.date_from, self.date_to, groupby)
        domain = (
            Line._cmc_posted_domain(company, self.date_from, self.date_to)
            & Domain("account_id.account_type", "in", REVENUE_TYPES)
            & Domain("product_id", "!=", False)
        )
        quantity = Line._cmc_reader_scope(company)._read_group(domain, [*groupby, "move_id.move_type", "product_uom_id"], ["quantity:sum"])
        partners = {row[1].id for row in revenue if row[1]} | {row[1].id for row in quantity if row[1]}
        commercial = self._cmc_commercial_map(partners)

        def key(product, partner, user, month):
            return product.id or 0, commercial.get(partner.id, partner.id) or 0, user.id or 0, month

        facts = defaultdict(lambda: {"revenue": 0.0, "quantity": 0.0})
        for product, partner, user, month, amount in revenue:
            facts[key(product, partner, user, month)]["revenue"] += amount
        for product, partner, user, month, move_type, uom, qty in quantity:
            # RN-001: a packaging UoM (Dozen) counts in the product UoM
            qty = uom._compute_quantity(qty or 0.0, product.uom_id, round=False) if uom else (qty or 0.0)
            facts[key(product, partner, user, month)]["quantity"] += -qty if move_type in REFUND_TYPES else qty
        return facts

    def _cmc_unit_rates(self, objects, months):
        """{(object id, month, component): value}: one search for every product (AD-108, same rule as cmc.rate lookup)."""
        driver = self.unit_cost_driver_id
        if not (driver and objects):
            return {}
        keys = [("cmc.cost.object", obj.id, driver.id, month) for obj in objects for month in months]
        found = self.env["cmc.rate"]._cmc_lookup_batch(
            keys, origin=self.cost_version_id, component=("variable", "total"), company=self.company_id,
        )
        rates = {(key[1], key[3], key[4]): rate.value for key, rate in found.items()}
        return rates

    def _cmc_abc_costs(self):
        """ABC costs as positive figures: product/customer/channel/supplier keyed by record id, sustaining as a number."""
        costs = {"product": defaultdict(float), "customer": defaultdict(float), "channel": defaultdict(float),
                 "supplier": defaultdict(float), "sustaining": 0.0, "unused": 0.0, "segment": {}, "extra_products": set(),
                 "traced_total": 0.0, "kept": {}}
        abc = self.abc_run_id
        if not abc:
            return costs
        results = abc.result_ids.read(["cost_object_id", "amount"], load=False)
        flows = self.env["cmc.abc.flow"]._read_group(
            self._cmc_product_flow_domain(abc), ["target_object_id"], ["amount:sum"],
        )
        ids = {row["cost_object_id"] for row in results if row["cost_object_id"]} | {obj.id for obj, _amount in flows}
        info = {row["id"]: row for row in self.env["cmc.cost.object"].browse(list(ids)).read(["object_type", "res_model", "res_id"], load=False)}
        for obj, amount in flows:
            costs["product"][info[obj.id]["res_id"]] += amount
        for row in results:
            obj = info.get(row["cost_object_id"])
            if obj and obj["object_type"] in ("customer", "supplier"):
                costs[obj["object_type"]][obj["res_id"]] += row["amount"]
            elif obj and obj["object_type"] == "channel" and obj["res_model"] == "cmc.attribute.value":
                costs["channel"][obj["res_id"]] += row["amount"]
        costs["sustaining"] = abc.sustaining_cost
        return costs

    # ---- service costs (FS-0312) ------------------------------------------------

    def _cmc_service_source(self):
        """A bridge with its own source (TDABC) extends this and `_cmc_service_costs`."""
        return "abc" if self.abc_run_id else "drivers" if self.service_pool_ids else "none"

    def _cmc_service_costs(self, abc):
        """(method shown in the header, {partner id: (distribution, service)}) as positive figures, conserved or UserError."""
        source = self._cmc_service_source()
        if source == "abc":
            return self.env._("Service costs from the ABC run %s", self.abc_run_id.display_name), self._cmc_abc_service_costs(abc)
        if source == "drivers":
            names = ", ".join(dict.fromkeys(pool.driver_id.name for pool in self.service_pool_ids))
            method = self.env._("Service costs from simplified drivers (%s), not from ABC", names)
            return method, self._cmc_pool_service_costs()
        return self.env._("Without service costs: product margins only"), {}

    def _cmc_check_conserved(self, assigned, cost):
        if float_compare(assigned, cost, precision_rounding=self.currency_id.rounding):
            def money(amount):
                return formatLang(self.env, abs(amount), currency_obj=self.currency_id)

            raise UserError(self.env._(
                "The service costs assigned (%(assigned)s) do not match the costs of the period (%(cost)s): difference %(difference)s",
                assigned=money(assigned), cost=money(cost), difference=money(cost - assigned),
            ))

    def _cmc_abc_service_costs(self, abc):
        run = self.abc_run_id
        served = [key for key, _label in PROFIT_LAYERS]
        layered = [("run_id", "=", run.id), ("source_activity_id.cmc_profit_layer", "in", served)]
        Flow = self.env["cmc.abc.flow"]
        flows = Flow._read_group(
            [*layered, ("stage", "=", "object"), ("target_object_id.object_type", "in", self._cmc_served_object_types())],
            ["source_activity_id", "target_object_id"], ["amount:sum"],
        )
        objects = self.env["cmc.cost.object"].browse([obj.id for _activity, obj, _amount in flows])
        partner_of = self._cmc_object_partners(objects, abc)
        distribution, assigned = defaultdict(float), 0.0
        for activity, obj, amount in flows:
            assigned += amount
            if activity.cmc_profit_layer == "distribution":
                distribution[partner_of[obj.id]] += amount * abc["kept"].get(obj.id, 1.0)
        # why unused out of the source: idle capacity is reported by the ABC run, no customer is meant to take it
        total, unused = self.env["cmc.abc.activity.cost"]._read_group(
            [("run_id", "=", run.id), ("activity_id.cmc_profit_layer", "in", served)], [], ["total_cost:sum", "unused_cost:sum"],
        )[0]
        passed = Flow._read_group(
            [*layered, ("stage", "=", "activity"), ("target_activity_id.cmc_profit_layer", "in", served)], [], ["amount:sum"],
        )[0][0]
        # peak capacity held for a segment is charged by the activity and is in no object flow
        peak = Flow._read_group([*layered, ("stage", "=", "peak")], [], ["amount:sum"])[0][0]
        self._cmc_check_conserved(
            self._cmc_round(assigned), self._cmc_round((total or 0.0) - (unused or 0.0) - (passed or 0.0) - (peak or 0.0)),
        )
        return {
            pid: (self._cmc_round(distribution[pid]), self._cmc_round(amount - distribution[pid]))
            for pid, amount in abc["customer"].items()
        }

    def _cmc_served_object_types(self):
        return ("customer",)

    def _cmc_object_partners(self, objects, abc):
        """{cost object id: partner id} of the objects the service costs rest on."""
        return {row["id"]: row["res_id"] for row in objects.read(["res_id"], load=False)}

    def _cmc_cost_base(self):
        """Domain of the analytic cost base of the span."""
        return Domain(self.env["account.analytic.line"]._cmc_cost_base_domain()) & Domain([
            ("company_id", "in", [False, *self.company_id.ids]), ("date", ">=", self.date_from), ("date", "<=", self.date_to),
        ])

    def _cmc_lines_by_center(self, centers):
        """{center id: domain of the lines it holds} over any analytic plan."""
        Line = self.env["account.analytic.line"]
        domains = {}
        # why sudo: the plan of a center is structure, read whatever the analytic accounts the user may see
        for plan, group in centers.sudo().grouped("plan_id").items():
            column = plan._column_name()
            first = Line._cmc_first_center_domain(column)
            domains.update({center.id: Domain(column, "=", center.id) & first for center in group})
        return domains

    def _cmc_pool_costs(self):
        """{center id: cost of the span} of the centers of the pools, one read per analytic plan."""
        # why sudo: the cost base is a company figure whatever the analytic lines the user may see
        Line = self.env["account.analytic.line"].sudo()
        costs = {}
        for plan, centers in self.service_pool_ids.center_ids.sudo().grouped("plan_id").items():
            column = plan._column_name()
            scope = self._cmc_cost_base() & Domain(column, "in", centers.ids) & Line._cmc_first_center_domain(column)
            costs.update({center.id: cost for center, cost in Line._cmc_cost_read_group(scope, [column])})
        return costs

    def _cmc_pool_service_costs(self):
        pools = self.service_pool_ids
        # why sudo: facts of the run company are engine input, whoever presses Compute
        groups = self.env["cmc.measure.quantity"].sudo()._read_group(
            [
                ("version_id", "=", False), ("company_id", "=", self.company_id.id), ("driver_id", "in", pools.driver_id.ids),
                ("date", ">=", month_start(self.date_from)), ("date", "<=", self.date_to),
                ("cost_object_id.object_type", "=", "customer"),
            ],
            ["driver_id", "cost_object_id"], ["quantity:sum"],
        )
        objects = self.env["cmc.cost.object"].browse([obj.id for _driver, obj, _qty in groups])
        partner_of = {row["id"]: row["res_id"] for row in objects.read(["res_id"], load=False)}
        commercial = self._cmc_commercial_map(set(partner_of.values()))
        weights = defaultdict(lambda: defaultdict(float))
        for driver, obj, quantity in groups:
            weights[driver.id][commercial[partner_of[obj.id]]] += quantity
        costs = self._cmc_pool_costs()
        served = defaultdict(lambda: [0.0, 0.0])
        for pool in pools:
            cost = self._cmc_round(sum(costs.get(center.id, 0.0) for center in pool.center_ids))
            counted = {pid: quantity for pid, quantity in weights[pool.driver_id.id].items() if quantity > 0}
            shares = spread(cost, counted, self.currency_id.rounding) if cost and counted else {}
            self._cmc_check_conserved(self._cmc_round(sum(shares.values())), cost)
            for pid, share in shares.items():
                served[pid][pool.layer == "service"] += share
        return {pid: tuple(pair) for pid, pair in served.items()}

    def _cmc_read_by_source(self):
        """Domain of the cost lines that the source of the service costs carries to the statement."""
        source = self._cmc_service_source()
        if source == "drivers":
            return Domain.OR(self._cmc_lines_by_center(self.service_pool_ids.center_ids).values())
        if source != "abc":
            return Domain.FALSE
        abc = self.abc_run_id
        # why the flows too: in a model version a resource driven by a time survey, timesheets or a measure has no line
        flowed = self.env["cmc.abc.flow"]._read_group(
            [("run_id", "=", abc.id), ("source_resource_id", "!=", False)], ["source_resource_id"])
        resources = abc.resource_line_ids.resource_id.union(*[resource for (resource,) in flowed])
        on_center = self._cmc_lines_by_center(resources.center_id)
        pooled = Domain.OR(
            on_center[res.center_id.id] & Domain("cmc_cost_element_id", "in", res.cost_element_ids.ids)
            if res.cost_element_ids else on_center[res.center_id.id]
            for res in resources
        )
        stamped = Domain([("cmc_directness", "=", "direct"), ("cmc_cost_object_id", "!=", False)])
        read = (Domain("cmc_activity_id", "=", False) & ~stamped & pooled) | Domain("cmc_activity_id", "!=", False)
        if abc.trace_direct:
            # why not the products: the layered statement prices them at standard, their traced cost never reaches it
            read |= stamped if self.statement_method == "abc" else stamped & Domain("cmc_cost_object_id.object_type", "!=", "product")
        return read & Domain("date", ">=", abc.date_from) & Domain("date", "<=", abc.date_to)

    def _cmc_booked_variable_cost(self):
        """Variable product cost booked in the cost base and not read by the source (natural sign, negative)."""
        # why sudo: the cost base is a company figure whatever the analytic lines the user may see
        lines = self.env["account.analytic.line"].sudo()
        domain = (
            self._cmc_cost_base() & Domain("cmc_behavior", "=", "variable")
            & (Domain("product_id", "!=", False) | Domain("cmc_cost_object_id.object_type", "=", "product"))
            & ~self._cmc_read_by_source()
        )
        return -self._cmc_round(lines._cmc_cost_read_group(domain)[0][0])

    def _cmc_order_counts(self, below=0.0):
        """{commercial partner id: posted out_invoice count of the span (untaxed amount < below when given)}."""
        domain = Domain([
            ("move_type", "=", "out_invoice"), ("state", "=", "posted"), ("company_id", "=", self.company_id.id),
            ("date", ">=", self.date_from), ("date", "<=", self.date_to),
        ])
        if below:
            domain &= Domain("amount_untaxed", "<", below)
        moves = self.env["account.move.line"]._cmc_reader_scope(self.company_id).env["account.move"]
        return {partner.id: count for partner, count in moves._read_group(domain, ["commercial_partner_id"], ["__count"])}

    def _cmc_whatif_surcharge(self, surcharge, min_order_amount=0.0):
        self.ensure_one()
        counts = self._cmc_order_counts(min_order_amount)
        return {
            row.partner_id.id: row.customer_profit + surcharge * counts.get(row.partner_id.id, 0)
            for row in self.customer_ids.filtered("partner_id")
        }

    def _cmc_reconciliation(self):
        self.ensure_one()
        live = self._cmc_round(self.env["account.move.line"]._cmc_revenue_read_group(self.company_id, self.date_from, self.date_to)[0][-1])
        return {"gl_revenue": live, "run_revenue": self.revenue_total, "difference": self._cmc_round(live - self.revenue_total)}

    # ---- compute ------------------------------------------------------------

    def _cmc_compute(self):
        self.ensure_one()
        self._cmc_check_sources()
        company = self.company_id
        Line = self.env["account.move.line"]
        Object = self.env["cmc.cost.object"]
        rnd = self._cmc_round
        gl_revenue = rnd(Line._cmc_revenue_read_group(company, self.date_from, self.date_to)[0][-1])
        raw_facts = self._cmc_read_facts()
        abc = self._cmc_abc_costs()
        method, served = self._cmc_service_costs(abc)

        # ---- cost objects and snapshots
        product_ids = sorted({key[0] for key in raw_facts if key[0]} | abc["extra_products"])
        products = self.env["product.product"].browse(product_ids)
        product_obj = dict(zip(product_ids, Object._cmc_ensure_objects(products, company=company).ids))
        # a partner with only off-invoice amounts (no sale) still gets its row: the amount is part of the result
        waterfall, off_invoice = self._cmc_waterfall()
        partner_ids = sorted({key[1] for key in raw_facts if key[1]} | {pid for pid in served if pid} | {pid for pid in off_invoice if pid})
        partners = self.env["res.partner"].browse(partner_ids)
        customer_obj = dict(zip(partner_ids, Object._cmc_ensure_objects(partners, company=company, object_type="customer").ids))
        unassigned_obj = Object._cmc_ensure_objects(company, company=company, object_type="unassigned").id
        segment_of = self._cmc_attribute_map(partners, "SEGMENT")
        channel_of = self._cmc_attribute_map(partners, "CHANNEL")
        product_info = {row["id"]: row for row in products.read(["product_tmpl_id", "lst_price", "categ_id"], load=False)}
        sbu_of_tmpl = self._cmc_attribute_map(products.product_tmpl_id, "SBU")
        sbu_of = {pid: sbu_of_tmpl.get(row["product_tmpl_id"], False) for pid, row in product_info.items()}
        rates = self._cmc_unit_rates(Object.browse(list(product_obj.values())), month_range(self.date_from, self.date_to))

        # ---- facts: revenue, list price, variable cost
        facts, missing = [], set()
        for (pid, cid, uid, month), vals in raw_facts.items():
            qty = vals["quantity"] if pid else 0.0
            fact = {
                "date": month, "product_id": pid, "partner_id": cid, "salesperson_id": uid, "quantity": qty,
                "revenue": rnd(vals["revenue"]), "segment_value_id": segment_of.get(cid, False),
                "channel_value_id": channel_of.get(cid, False), "sbu_value_id": sbu_of.get(pid, False),
                "product_object_id": product_obj.get(pid, False), "customer_object_id": customer_obj.get(cid, unassigned_obj),
                "variable_unit_cost": 0.0, "full_unit_cost": 0.0, "product_sustaining_cost": 0.0,
            }
            list_amount = fact["revenue"]
            if pid:
                variable = rates.get((product_obj[pid], month, "variable"))
                if variable is None:
                    missing.add(pid)
                fact["variable_unit_cost"] = variable or 0.0
                fact["full_unit_cost"] = rates.get((product_obj[pid], month, "total"), 0.0)
                list_amount = rnd(product_info[pid]["lst_price"] * qty)
            fact["list_amount"] = list_amount
            fact["discount_amount"] = rnd(fact["revenue"] - list_amount)
            fact["unit_price"] = fact["revenue"] / qty if qty else 0.0
            fact["variable_cost"] = -rnd(qty * fact["variable_unit_cost"])
            fact["contribution_margin"] = rnd(fact["revenue"] + fact["variable_cost"])
            fact["floor_status"] = self._cmc_floor_status(fact["unit_price"], fact["variable_unit_cost"], fact["full_unit_cost"], qty)
            facts.append(fact)
        self._cmc_spread_product_costs(facts, abc, missing, product_obj, sbu_of, unassigned_obj)

        customers = self._cmc_customer_rows(facts, served, customer_obj, unassigned_obj, segment_of, channel_of, partner_ids, off_invoice)
        products_rows = self._cmc_product_rows(facts, product_obj, sbu_of)
        suppliers = self._cmc_supplier_rows(abc["supplier"])
        self._cmc_rank(customers, "customer_profit", cumulative_key="cumulative_profit")
        self._cmc_rank(products_rows, "product_margin", cumulative_key="cumulative_profit")
        self._cmc_product_abc(products_rows, abc, product_info)
        channels = self._cmc_channel_rows(customers, abc["channel"])
        header = self._cmc_header(facts, customers, channels, abc, gl_revenue)
        self._cmc_cumulative_pct(customers, products_rows, header)
        self._cmc_quadrants(customers, header)
        source = self._cmc_service_source()
        header.update(
            service_cost_source=source, service_cost_method=method,
            compute_warning=source == "none" and self.env._("The source of the service costs is missing: product margins only."),
            variable_cost_method=self.env._(
                "Variable costs at standard unit cost in the margins; the reconciliation takes the booked cost.",
            ) if header["booked_variable_cost"] else self.env._(
                "Variable costs at standard unit cost: the cost base holds no booked variable product cost.",
            ),
        )
        areas = self._cmc_area_rows(customers)
        agents = self._cmc_agent_rows(facts, customers)
        sbus = self._cmc_sbu_rows(products_rows)

        # why sudo: results are read-only for users; the engine writes them under the run sentinel
        run = {"run_id": self.id}
        for model, rows in (
            ("cmc.profit.fact", facts), ("cmc.profit.product", products_rows), ("cmc.profit.customer", customers),
            ("cmc.profit.channel", channels), ("cmc.profit.area", areas), ("cmc.profit.agent", agents),
            ("cmc.profit.waterfall", waterfall), ("cmc.profit.supplier", suppliers), ("cmc.profit.sbu", sbus),
        ):
            # 0 is the grouping key of 'none', never a record id
            self.env[model].sudo().create([{**{k: v or False if k.endswith("_id") else v for k, v in row.items()}, **run} for row in rows])
        self.write({**header, "missing_cost_product_ids": [Command.set(sorted(missing))]})
        self._cmc_compute_extra(abc)

    def _cmc_compute_extra(self, abc):
        """Extension point: rows read from the results just written."""

    def _cmc_product_abc(self, rows, abc, product_info):
        """Extension point: ABC figures of the product rows."""

    # ---- fact helpers ---------------------------------------------------------

    @staticmethod
    def _cmc_floor_status(price, variable_unit, full_unit, quantity):
        if not quantity:
            return "ok"
        if float_compare(price, variable_unit, precision_digits=4) < 0:
            return "below_variable"
        return "below_full" if float_compare(price, full_unit, precision_digits=4) < 0 else "ok"

    def _cmc_spread_product_costs(self, facts, abc, missing, product_obj, sbu_of, unassigned_obj):
        self._cmc_spread_product_sustaining(facts, abc["product"])

    def _cmc_spread_product_sustaining(self, facts, product_cost):
        """Product-level ABC cost, spread over the facts of the product by quantity (largest remainder)."""
        by_product = defaultdict(dict)
        for index, fact in enumerate(facts):
            if fact["product_id"] and fact["quantity"] > 0:
                by_product[fact["product_id"]][index] = fact["quantity"]
        for pid, weights in by_product.items():
            if product_cost.get(pid):
                for index, share in spread(self._cmc_round(product_cost[pid]), weights, self.currency_id.rounding).items():
                    facts[index]["product_sustaining_cost"] = -share

    def _cmc_customer_rows(self, facts, served, customer_obj, unassigned_obj, segment_of, channel_of, partner_ids, off_invoice):
        rnd = self._cmc_round
        by_partner = {pid: defaultdict(float) for pid in [*partner_ids, 0]}
        agents = defaultdict(set)
        for fact in facts:
            row = by_partner[fact["partner_id"]]
            for fname in ("revenue", "variable_cost", "product_sustaining_cost", "list_amount", "discount_amount"):
                row[fname] += fact[fname]
            if fact["salesperson_id"]:
                agents[fact["partner_id"]].add(fact["salesperson_id"])
        ar = self._cmc_receivables(partner_ids)
        orders = self._cmc_order_counts()
        partners = self.env["res.partner"].browse(partner_ids)
        profile = {p.id: (p.country_id.id or p.state_id.country_id.id, p.state_id.id, p.cmc_caution_label) for p in partners}
        months = len(month_range(self.date_from, self.date_to))
        rows = []
        for pid, vals in by_partner.items():
            if not pid and not (vals["revenue"] or vals["variable_cost"] or vals["product_sustaining_cost"] or served.get(pid)):
                continue
            country, state, label = profile.get(pid, (False, False, False))
            # M103 (pocket price): the off-invoice elements are net revenue given back, M1 starts from what is kept
            revenue = rnd(vals["revenue"])
            off = rnd(off_invoice.get(pid, 0.0))
            pocket = rnd(vals["revenue"] + off)
            m1 = rnd(pocket + vals["variable_cost"])
            m2 = rnd(m1 + vals["product_sustaining_cost"])
            distribution, service = (-amount for amount in served.get(pid, (0.0, 0.0)))
            after_distribution = rnd(m2 + distribution)
            margin = rnd(after_distribution + service)
            balance = ar.get(pid, 0.0) if pid else 0.0
            capital = -rnd(balance * self.capital_rate / 100 * months / 12)
            rows.append({
                "partner_id": pid, "cost_object_id": customer_obj.get(pid, unassigned_obj),
                "segment_value_id": segment_of.get(pid, False), "channel_value_id": channel_of.get(pid, False),
                "country_id": country, "country_state_id": state, "salesperson_ids": [Command.set(sorted(agents[pid]))],
                "caution_label": label or "none",
                "revenue": revenue, "variable_cost": rnd(vals["variable_cost"]), "contribution_margin": m1,
                "product_sustaining_cost": rnd(vals["product_sustaining_cost"]), "product_margin": m2,
                "distribution_cost": distribution, "distribution_margin": after_distribution, "service_cost": service,
                "cost_to_serve": rnd(distribution + service), "served_margin": margin, "channel_cost": 0.0, "customer_profit": margin,
                "customer_margin_pct": margin / revenue * 100 if revenue else 0.0,
                "receivable_balance": rnd(balance), "capital_charge": capital, "economic_profit": rnd(margin + capital),
                "order_count": orders.get(pid, 0) if pid else 0, "list_amount": rnd(vals["list_amount"]),
                "discount_amount": rnd(vals["discount_amount"]), "off_invoice_amount": off, "pocket_amount": pocket,
                "rank": 0, "cumulative_profit": 0.0, "cumulative_profit_pct": 0.0,
            })
        return rows

    def _cmc_receivables(self, partner_ids):
        """{commercial partner id: posted receivable balance at date_to, cumulative}."""
        if not partner_ids:
            return {}
        scope = self.env["account.move.line"]._cmc_reader_scope(self.company_id)
        domain = Domain([
            ("parent_state", "=", "posted"), ("company_id", "=", self.company_id.id), ("date", "<=", self.date_to),
            ("account_id.account_type", "=", "asset_receivable"), ("partner_id.commercial_partner_id", "in", partner_ids),
        ])
        rows = scope._read_group(domain, ["partner_id"], ["balance:sum"])
        return self._cmc_by_commercial(rows, self._cmc_commercial_map({partner.id for partner, _balance in rows}))

    def _cmc_product_rows(self, facts, product_obj, sbu_of):
        rnd = self._cmc_round
        by_product = defaultdict(list)
        for fact in facts:
            by_product[fact["product_id"]].append(fact)
        rows = []
        for pid, group in by_product.items():
            qty = sum(f["quantity"] for f in group)
            revenue = rnd(sum(f["revenue"] for f in group))
            variable = rnd(sum(f["variable_cost"] for f in group))
            sustaining = rnd(sum(f["product_sustaining_cost"] for f in group))
            unit_variable = sum(f["quantity"] * f["variable_unit_cost"] for f in group) / qty if qty else 0.0
            unit_full = sum(f["quantity"] * f["full_unit_cost"] for f in group) / qty if qty else 0.0
            price = revenue / qty if qty else 0.0
            rows.append({
                "product_id": pid, "cost_object_id": product_obj.get(pid, False), "sbu_value_id": sbu_of.get(pid, False),
                "quantity": qty, "revenue": revenue, "variable_cost": variable, "contribution_margin": rnd(revenue + variable),
                "product_sustaining_cost": sustaining, "product_margin": rnd(revenue + variable + sustaining),
                "avg_price": price, "variable_unit_cost": unit_variable, "full_unit_cost": unit_full,
                "floor_status": self._cmc_floor_status(price, unit_variable, unit_full, qty if pid else 0.0),
                "rank": 0, "cumulative_profit_pct": 0.0,
            })
        return rows

    def _cmc_rank(self, rows, margin_key, cumulative_key=None):
        """Whale curve: rows with a product/customer ranked by margin desc; the unassigned row keeps rank 0."""
        ranked = sorted((r for r in rows if r.get("partner_id") or r.get("product_id")), key=lambda r: (-r[margin_key], -r["revenue"]))
        total = sum(r[margin_key] for r in ranked)
        cumulative = 0.0
        for rank, row in enumerate(ranked, 1):
            cumulative += row[margin_key]
            row["rank"] = rank
            row["cumulative_profit_pct"] = cumulative / total * 100 if total else 0.0
            if cumulative_key:
                row[cumulative_key] = self._cmc_round(cumulative)

    def _cmc_cumulative_pct(self, customers, products, header):
        """Whale curve: the shares of customers and revenue at each point, and the cumulative profit over its base
        (operating profit; with the ABC statement the total of the customers, and the products over the operating profit)."""
        abc = self.statement_method == "abc"
        ranked = sorted((row for row in customers if row["rank"]), key=lambda row: row["rank"])
        base = header["whale_total" if abc else "operating_profit"]
        total_revenue, revenue = sum(row["revenue"] for row in ranked), 0.0
        for row in ranked:
            revenue += row["revenue"]
            row["cumulative_profit_pct"] = row["cumulative_profit"] / base * 100 if base > 0 else 0.0
            row["cumulative_revenue_pct"] = revenue / total_revenue * 100 if total_revenue else 0.0
            row["cumulative_count_pct"] = row["rank"] / len(ranked) * 100
        if abc:
            operating = header["operating_profit"]
            for row in products:
                if row["rank"]:
                    row["cumulative_profit_pct"] = row["cumulative_profit"] / operating * 100 if operating > 0 else 0.0

    def _cmc_quadrants(self, customers, header):
        abc = self.statement_method == "abc"
        ranked = [r for r in customers if r["partner_id"]]
        for row in ranked:
            row["net_margin_pct"] = row["product_margin"] / row["revenue"] * 100 if row["revenue"] else 0.0
            row["cost_to_serve_pct"] = -row["cost_to_serve"] / row["revenue"] * 100 if row["revenue"] else 0.0
        # with the ABC statement a customer without revenue has no percentage: out of the matrix and of the thresholds
        measured = [r for r in ranked if r["revenue"] > 0] if abc else ranked
        if self.threshold_kind == "fixed":
            margin_threshold, cost_threshold = self.threshold_margin_pct, self.threshold_cost_pct
        elif self.threshold_kind == "median":
            sold = [r for r in measured if r["revenue"]]
            margin_threshold = median([r["net_margin_pct"] for r in sold]) if sold else 0.0
            cost_threshold = median([r["cost_to_serve_pct"] for r in sold]) if sold else 0.0
        else:
            revenue = sum(r["revenue"] for r in measured)
            margin_threshold = sum(r["product_margin"] for r in measured) / revenue * 100 if revenue else 0.0
            cost_threshold = -sum(r["cost_to_serve"] for r in measured) / revenue * 100 if revenue else 0.0
        for row in ranked:
            if abc and row["revenue"] <= 0:
                row["quadrant"] = "no_revenue"
                continue
            high_margin = float_compare(row["net_margin_pct"], margin_threshold, precision_digits=6) >= 0
            high_cost = float_compare(row["cost_to_serve_pct"], cost_threshold, precision_digits=6) >= 0
            if not row["revenue"] and row["cost_to_serve"] < 0:
                # served and nothing sold: no percentage says it, the quadrant does
                high_margin, high_cost = False, True
            row["quadrant"] = {(True, False): "passive", (True, True): "carriage", (False, False): "bargain", (False, True): "aggressive"}[
                (high_margin, high_cost)
            ]
        header.update({"quadrant_margin_threshold": margin_threshold, "quadrant_cost_threshold": cost_threshold})

    def _cmc_channel_rows(self, customers, channel_costs):
        """The whole cost of a channel stays on its row, sales or not."""
        rnd = self._cmc_round
        by_channel = defaultdict(lambda: defaultdict(float))
        for row in customers:
            group = by_channel[row["channel_value_id"] or False]
            for fname in ("revenue", "served_margin"):
                group[fname] += row[fname]
        for channel, cost in channel_costs.items():
            if rnd(cost):
                by_channel[channel]["channel_cost"] -= rnd(cost)
        return [
            {
                "channel_value_id": channel, "revenue": rnd(vals["revenue"]), "served_margin": rnd(vals["served_margin"]),
                "channel_cost": rnd(vals["channel_cost"]), "channel_margin": rnd(vals["served_margin"] + vals["channel_cost"]),
            }
            for channel, vals in by_channel.items()
        ]

    def _cmc_area_rows(self, customers):
        portions = (((row["country_id"], row["country_state_id"]), {f: row[f] for f in LAYER_BASE}) for row in customers)
        return [{"country_id": country, "country_state_id": state, **vals} for (country, state), vals in self._cmc_layer_rows(portions)]

    def _cmc_agent_rows(self, facts, customers):
        """Sales by the salesperson of the invoices; the customer-level amounts follow the revenue of the customer."""
        sold = defaultdict(lambda: defaultdict(float))
        for fact in facts:
            vals = sold[fact["partner_id"], fact["salesperson_id"]]
            for fname in ("revenue", "variable_cost", "product_sustaining_cost"):
                vals[fname] += fact[fname]
        weights = defaultdict(dict)
        for (pid, uid), vals in sold.items():
            if vals["revenue"] > 0:
                weights[pid][uid] = vals["revenue"]
        for row in customers:
            pid = row["partner_id"]
            for fname in ("off_invoice_amount", "distribution_cost", "service_cost", "capital_charge"):
                if row[fname]:
                    for uid, share in spread(row[fname], weights.get(pid) or {0: 1.0}, self.currency_id.rounding).items():
                        sold[pid, uid][fname] += share
        portions = ((uid, vals) for (_pid, uid), vals in sold.items())
        return [{"salesperson_id": uid, **vals} for uid, vals in self._cmc_layer_rows(portions)]

    def _cmc_layer_rows(self, portions):
        """[(key, amounts of a cmc.profit.layer.row)] from (key, {LAYER_BASE amounts}) portions."""
        rnd = self._cmc_round
        totals = defaultdict(lambda: defaultdict(float))
        for key, vals in portions:
            for fname, amount in vals.items():
                totals[key][fname] += amount
        rows = []
        for key, vals in totals.items():
            base = {fname: rnd(vals[fname]) for fname in LAYER_BASE}
            off = base.pop("off_invoice_amount")
            product = rnd(base["revenue"] + off + base["variable_cost"] + base["product_sustaining_cost"])
            distribution = rnd(product + base["distribution_cost"])
            margin = rnd(distribution + base["service_cost"])
            rows.append((key, {
                **base, "product_margin": product, "distribution_margin": distribution,
                "cost_to_serve": rnd(base["distribution_cost"] + base["service_cost"]), "served_margin": margin,
                "economic_profit": rnd(margin + base["capital_charge"]),
            }))
        return rows

    def _cmc_waterfall(self):
        """Waterfall rows (price elements, -balance) and {commercial partner id (0 = none): off-invoice amount}."""
        rnd = self._cmc_round
        elements = self.env["cmc.profit.price.element"].search([("company_id", "=", self.company_id.id)])
        by_account = defaultdict(list)
        for element in elements:
            for account in element.account_ids:
                by_account[account.id].append(element.id)
        rows, off_invoice = [], defaultdict(float)
        if by_account:
            scope = self.env["account.move.line"]._cmc_reader_scope(self.company_id)
            domain = scope._cmc_posted_domain(self.company_id, self.date_from, self.date_to) & Domain("account_id", "in", list(by_account))
            groups = scope._read_group(domain, ["account_id", "partner_id"], ["balance:sum"])
            commercial = self._cmc_commercial_map({partner.id for _account, partner, _balance in groups if partner})
            amounts = defaultdict(float)
            for account, partner, balance in groups:
                for element_id in by_account[account.id]:
                    amounts[commercial.get(partner.id, partner.id) or 0, element_id] -= balance or 0.0
            for (pid, element_id), amount in amounts.items():
                rows.append({"partner_id": pid, "element_id": element_id, "amount": rnd(amount)})
                off_invoice[pid] += amount
        return rows, off_invoice

    def _cmc_supplier_rows(self, activity_costs):
        rnd = self._cmc_round
        scope = self.env["account.move.line"]._cmc_reader_scope(self.company_id)
        domain = scope._cmc_posted_domain(self.company_id, self.date_from, self.date_to) & Domain([
            ("move_id.move_type", "in", ("in_invoice", "in_refund")), ("display_type", "=", "product"),
        ])
        groups = scope._read_group(domain, ["partner_id"], ["balance:sum"])
        commercial = self._cmc_commercial_map({partner.id for partner, _balance in groups if partner})
        purchases = self._cmc_by_commercial(groups, commercial)
        partner_ids = sorted((set(purchases) | set(activity_costs)) - {0})
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(
            self.env["res.partner"].browse(partner_ids), company=self.company_id, object_type="supplier"
        )
        rows = []
        for pid, obj in zip(partner_ids, objects):
            purchase = -rnd(purchases.get(pid, 0.0))
            activity = -rnd(activity_costs.get(pid, 0.0))
            rows.append({
                "partner_id": pid, "cost_object_id": obj.id, "purchase_amount": purchase, "activity_cost": activity,
                "tco": rnd(purchase + activity), "tco_index": (purchase + activity) / purchase if purchase else 0.0, "rank": 0,
            })
        for rank, row in enumerate(sorted((r for r in rows if r["purchase_amount"]), key=lambda r: r["tco_index"]), 1):
            row["rank"] = rank
        return rows

    def _cmc_sbu_rows(self, product_rows):
        """MSLC per SBU (+ corporate) with the capital of the inputs or of the financial analysis."""
        rnd = self._cmc_round
        inputs = {line.sbu_value_id.id: line for line in self.sbu_line_ids}
        values = {}
        if self.fin_analysis_id:
            values = {(v["code"], v["year"]): v["value"] for v in self.fin_analysis_id.value_ids.read(["code", "year", "value"])}
        year = self.date_to.year
        months = len(month_range(self.date_from, self.date_to))
        by_sbu = defaultdict(lambda: defaultdict(float))
        for row in product_rows:
            for fname in ("revenue", "variable_cost", "product_sustaining_cost"):
                by_sbu[row["sbu_value_id"]][fname] += row[fname]
        for sbu in inputs:
            by_sbu[sbu]  # noqa: B018 - an SBU with capital but no sale still gets its row
        rows = []
        for sbu, vals in by_sbu.items():
            line = inputs.get(sbu)
            if line and self.fin_analysis_id:
                key = line.capital_key / 100
                opening, closing, pfn = (values.get(("coin", year - 1), 0.0) * key, values.get(("coin", year), 0.0) * key,
                                         values.get(("pfn", year), 0.0) * key)
            else:
                opening, closing, pfn = (line.coin_open, line.coin_close, line.pfn) if line else (0.0, 0.0, 0.0)
            mslc = rnd(vals["revenue"] + vals["variable_cost"] + vals["product_sustaining_cost"])
            cash_flow = rnd(mslc - (closing - opening))
            charge = -rnd((opening + closing) / 2 * self.capital_rate / 100 * months / 12)
            rows.append({
                "sbu_value_id": sbu, "revenue": rnd(vals["revenue"]), "variable_cost": rnd(vals["variable_cost"]),
                "product_sustaining_cost": rnd(vals["product_sustaining_cost"]), "mslc": mslc, "coin_open": rnd(opening),
                "coin_close": rnd(closing), "pfn": rnd(pfn), "equity": rnd(closing - pfn),
                "roce": mslc / opening * 100 if opening else 0.0, "growth": (closing - opening) / opening * 100 if opening else 0.0,
                "cash_flow": cash_flow, "sustainable": cash_flow > 0, "capital_charge": charge, "economic_profit": rnd(mslc + charge),
            })
        return rows

    def _cmc_header(self, facts, customers, channels, abc, gl_revenue):
        rnd = self._cmc_round
        revenue = rnd(sum(f["revenue"] for f in facts))
        variable = rnd(sum(f["variable_cost"] for f in facts))
        sustaining = rnd(sum(f["product_sustaining_cost"] for f in facts))
        serve = rnd(sum(r["cost_to_serve"] for r in customers))
        channel = rnd(sum(r["channel_cost"] for r in channels))
        business = -rnd(abc["sustaining"])
        segment = -rnd(sum(cost for cost, _capacity in abc["segment"].values()))
        unused = -rnd(abc["unused"])
        traced = rnd(abc["traced_total"])
        operating = rnd(sum(r["customer_profit"] for r in customers) + channel + segment + business + unused)
        capital = rnd(sum(r["capital_charge"] for r in customers))
        supplier = -rnd(sum(abc["supplier"].values()))
        assigned = rnd(traced + sustaining + serve + channel + segment + business + unused + supplier)
        # why sudo: the cost base is a company figure whatever the analytic lines the user may see
        lines = self.env["account.analytic.line"].sudo()
        ledger = rnd(-lines._cmc_cost_read_group(self._cmc_cost_base())[0][0])
        if float_compare(assigned, ledger, precision_rounding=self.currency_id.rounding) < 0:
            raise UserError(self.env._(
                "The cost assigned by the ABC run (%(assigned)s) exceeds the analytic cost base of the span (%(ledger)s): "
                "recompute the ABC run.", assigned=-assigned, ledger=-ledger,
            ))
        ranked = [r for r in customers if r["partner_id"]]
        peak = max((r["cumulative_profit"] for r in ranked), default=0.0)
        total = rnd(sum(r["customer_profit"] for r in ranked))
        contribution = rnd(sum(r["contribution_margin"] for r in customers))
        booked = self._cmc_booked_variable_cost()
        unassigned = rnd(ledger - assigned - booked)
        losses = [r["customer_profit"] for r in ranked if r["customer_profit"] < 0]
        return {
            "revenue_total": revenue, "gl_revenue": gl_revenue, "variable_cost_total": variable,
            "contribution_total": contribution, "product_sustaining_total": sustaining, "cost_to_serve_total": serve,
            "distribution_cost_total": rnd(sum(r["distribution_cost"] for r in customers)),
            "service_cost_total": rnd(sum(r["service_cost"] for r in customers)), "supplier_activity_total": supplier,
            # booked product cost replaces the standard one here, so that no line of the cost base is counted twice
            "reconciled_profit": rnd(contribution - traced - (variable - traced if booked else 0.0) + ledger), "booked_variable_cost": booked,
            "segment_cost_total": segment, "unused_capacity_cost": unused, "abc_traced_cost": traced,
            "loss_count": len(losses), "loss_amount": rnd(sum(losses)),
            "whale_peak_rank": next((r["rank"] for r in sorted(ranked, key=lambda r: r["rank"]) if r["cumulative_profit"] == peak), 0),
            "whale_peak_pct": peak / total * 100 if total > 0 else 0.0,
            "channel_cost_total": channel, "business_sustaining_cost": business, "operating_profit": operating,
            "capital_charge_total": capital, "economic_profit": rnd(operating + capital), "ledger_cost": ledger,
            "assigned_cost": assigned, "unassigned_cost": unassigned, "whale_total": total,
            "whale_peak": peak, "whale_unrealized": rnd(peak - total), "abc_coverage_pct": self._cmc_abc_coverage(),
        }

    def _cmc_abc_coverage(self):
        abc = self.abc_run_id
        if not abc:
            return 0.0
        return len(month_range(abc.date_from, abc.date_to)) / len(month_range(self.date_from, self.date_to)) * 100

    # ---- layered statement (FS-0312) -------------------------------------------

    def _cmc_layered_statement(self):
        """[{"key", "amount"}] from the stored header only, so a run computed before the layers closes the same way."""
        self.ensure_one()
        self.check_access("read")
        rnd = self._cmc_round
        product_margin = rnd(self.contribution_total + self.product_sustaining_total)
        distribution_margin = rnd(product_margin + self.distribution_cost_total)
        booked = self.booked_variable_cost
        standard = rnd(self.variable_cost_total - self.abc_traced_cost)
        reconciled = rnd(self.contribution_total - self.abc_traced_cost - (standard if booked else 0.0) + self.ledger_cost)
        adjustment = rnd(booked - standard) if booked else 0.0
        abc = self.statement_method == "abc"
        rows = [
            ("revenue", self.revenue_total),
            ("off_invoice", rnd(self.contribution_total - self.revenue_total - self.variable_cost_total)),
            ("variable_cost", self.variable_cost_total),
            ("product_sustaining", self.product_sustaining_total),
            ("product_margin", product_margin),
            ("distribution_cost", self.distribution_cost_total),
            ("distribution_margin", distribution_margin),
            ("service_cost", rnd(self.cost_to_serve_total - self.distribution_cost_total)),
            ("customer_margin", rnd(product_margin + self.cost_to_serve_total)),
            ("channel_cost", self.channel_cost_total),
            *([("segment_cost", self.segment_cost_total)] if abc else []),
            ("business_sustaining_cost", self.business_sustaining_cost),
            *([("unused_capacity_cost", self.unused_capacity_cost)] if abc else []),
            ("operating_profit", self.operating_profit),
            ("capital_charge", self.capital_charge_total),
            ("economic_profit", self.economic_profit),
            ("supplier_activity", rnd(reconciled - self.operating_profit - self.unassigned_cost - adjustment)),
            *([("variable_cost_adjustment", adjustment)] if booked else []),
            ("unassigned_cost", self.unassigned_cost),
            ("reconciled_profit", reconciled),
        ]
        return [{"key": key, "amount": amount} for key, amount in rows]

    # ---- direct costing (DC-02) ------------------------------------------------

    def action_cmc_generate_direct_costing(self, dimension="product"):
        self.ensure_one()
        if self.state != "done":
            raise UserError(self.env._("Compute the run before generating a direct costing statement."))
        if dimension not in ("product", "customer", "segment"):
            raise UserError(self.env._("Unknown dimension %s.", dimension))
        name = self.env._("%(run)s - %(dimension)s", run=self.name, dimension=self._cmc_dimension_label(dimension))
        existing = self.env["cmc.direct.costing"].search([("profit_run_id", "=", self.id), ("name", "=", name)], limit=1)
        unassigned = self.env._("Unassigned")
        lines = defaultdict(lambda: defaultdict(float))
        if dimension == "product":
            for row in self.product_ids:
                line = lines[row.product_id.display_name or unassigned]
                line["revenue"] += row.revenue
                line["variable_cost"] -= row.variable_cost
                line["specific_fixed_cost"] -= row.product_sustaining_cost
            # M103 / E13: the off-invoice amounts are a customer-level figure, no product carries them: a line of their
            # own, so the CHECK(revenue >= 0) holds whatever the product-less revenue
            off_invoice = sum(self.customer_ids.mapped("off_invoice_amount"))
            if off_invoice:
                lines[self.env._("Revenue adjustments")].update({"revenue_adjustment": off_invoice, "line_kind": "revenue_adjustment"})
        else:
            for row in self.customer_ids:
                label = (row.partner_id if dimension == "customer" else row.segment_value_id).display_name or unassigned
                line = lines[label]
                line["revenue"] += row.revenue
                line["revenue_adjustment"] += row.off_invoice_amount
                line["variable_cost"] -= row.variable_cost
                line["specific_fixed_cost"] -= row.product_sustaining_cost + row.cost_to_serve + row.channel_cost
        specific = sum(line["specific_fixed_cost"] for line in lines.values())
        vals = {
            "common_fixed_cost": self._cmc_round(self.contribution_total - specific - self.operating_profit),
            "line_ids": [Command.clear()] + [Command.create({"name": label, **line}) for label, line in lines.items()],
        }
        if existing:
            # why: the run may have been recomputed since the statement was generated: never show stale figures
            existing.write(vals)
            return existing
        return self.env["cmc.direct.costing"].create({
            "name": name, "profit_run_id": self.id, "company_id": self.company_id.id,
            "date_from": self.date_from, "date_to": self.date_to, "mode": "evoluto", **vals,
        })

    def _cmc_dimension_label(self, dimension):
        model, fname = {
            "product": ("cmc.profit.product", "product_id"), "customer": ("cmc.profit.customer", "partner_id"),
            "segment": ("cmc.profit.customer", "segment_value_id"),
        }[dimension]
        return self.env["ir.model.fields"]._get(model, fname).field_description.lower()

    def action_cmc_open_whale(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("cmc_profitability.action_cmc_profit_whale")
        return {**action, "name": self.env._("Whale Curve - %s", self.name), "context": {},
                "domain": [("run_id", "=", self.id), ("rank", ">", 0)]}

    def _cmc_open_direct_costing(self, dimension):
        return self.action_cmc_generate_direct_costing(dimension=dimension).get_formview_action()

    def action_cmc_direct_costing_product(self):
        return self._cmc_open_direct_costing("product")

    def action_cmc_direct_costing_customer(self):
        return self._cmc_open_direct_costing("customer")

    def action_cmc_direct_costing_segment(self):
        return self._cmc_open_direct_costing("segment")
