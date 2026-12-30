"""ABC profitability statement (FS-0408): what the layered engine of FS-0312 reads differently from a confirmed ABC run,
and the rows it adds. Every override falls back to the layered one when the statement of the run is not ABC."""
from collections import defaultdict
from datetime import date

from odoo import models
from odoo.exceptions import UserError
from odoo.tools import float_compare, formatLang

from odoo.addons.cmc_base.models.cmc_utils import company_day, month_start, spread


class CmcProfitRun(models.Model):
    _inherit = "cmc.profit.run"

    # ---- sources ------------------------------------------------------------

    def _cmc_check_statement_method(self):
        super()._cmc_check_statement_method()
        if self.statement_method != "abc":
            return
        abc = self.abc_run_id
        if not (abc and abc.cmc_confirmed):
            raise UserError(self.env._("Use a confirmed ABC run."))
        costs = abc.activity_cost_ids
        structure = costs.activity_id.filtered(lambda activity: activity.cmc_profit_layer and activity._cmc_is_structure())
        if structure:
            raise UserError(structure[:1]._cmc_company_level_message())
        for row in costs.filtered(lambda row: not self.currency_id.is_zero(row.total_cost)):
            activity = row.activity_id
            if not (activity.cost_level or activity.cmc_profit_layer or activity.is_sustaining):
                raise UserError(self.env._("Activity %s is not assigned to any layer of the statement.", activity.name))

    def _cmc_check_abc(self, abc):
        # why: orders, products or segments are enough for the ABC statement, the period rules still hold
        if self.statement_method != "abc":
            return super()._cmc_check_abc(abc)
        return self._cmc_check_abc_span(abc)

    def _cmc_orders(self, ids):
        # why sudo: the orders are read for users with no right on the sales documents, as the ABC document reader does
        return self.env["sale.order"].sudo().browse(ids).exists()

    def _cmc_abc_costs(self):
        """What the ABC run left on each object, net of what the object passed on."""
        if self.statement_method != "abc":
            return super()._cmc_abc_costs()
        abc = self.abc_run_id
        costs = {name: defaultdict(float) for name in ("product", "customer", "channel", "supplier", "traced")}
        costs.update(
            sustaining=abc.sustaining_cost, unused=abc.unused_capacity_cost, traced_total=0.0, kept={}, partner_of={}, orders={},
            whole=0.0, segment=defaultdict(lambda: [0.0, 0.0]),
        )
        # why the guard: the peak capacity held for a segment comes with the capacity engine of the ABC run
        extra = ["capacity_cost"] if "capacity_cost" in self.env["cmc.abc.result"]._fields else []
        results = abc.result_ids.read(["cost_object_id", "amount", "forwarded_amount", "traced_cost", *extra], load=False)
        # why sudo: the objects of the run are read whole for the engine, whoever presses Compute
        objects = self.env["cmc.cost.object"].sudo().browse([row["cost_object_id"] for row in results if row["cost_object_id"]])
        info = {row["id"]: row for row in objects.read(["object_type", "res_model", "res_id"], load=False)}

        def ids_of(model, object_type=None):
            return [o["res_id"] for o in info.values() if o["res_model"] == model and object_type in (None, o["object_type"])]

        orders = self._cmc_orders(ids_of("sale.order")) if "sale.order" in self.env else []
        order_partner = {row["id"]: row["partner_id"] for row in orders.read(["partner_id"], load=False)} if orders else {}
        commercial = self._cmc_commercial_map({*order_partner.values(), *ids_of("res.partner", "customer")})
        values = self.env["cmc.attribute.value"].browse(ids_of("cmc.attribute.value"))
        channels = set(values.filtered(lambda value: value.attribute_id.code == "CHANNEL").ids)
        for row in results:
            obj = info.get(row["cost_object_id"])
            if not obj:
                continue
            object_type, model, res_id = obj["object_type"], obj["res_model"], obj["res_id"]
            net = row["amount"] - row["forwarded_amount"]
            ratio = net / row["amount"] if row["amount"] else 0.0
            costs["kept"][obj["id"]] = ratio
            if object_type == "supplier":
                costs["supplier"][res_id] += net
                continue
            costs["whole"] += net
            partner = None
            if object_type == "customer" and model == "res.partner":
                partner = commercial.get(res_id, res_id)
            elif model == "sale.order" and res_id in order_partner:
                partner = commercial[order_partner[res_id]]
                costs["orders"][res_id] = (obj["id"], net)
            if partner:
                costs["partner_of"][obj["id"]] = partner
                if net:
                    costs["customer"][partner] += net
            elif model == "product.product":
                costs["product"][res_id] += net
                if abc.trace_direct:
                    costs["traced"][res_id] += row["traced_cost"] * ratio
            elif not net:
                continue
            elif model == "cmc.attribute.value" and res_id in channels:
                costs["channel"][res_id] += net
            elif model == "cmc.attribute.value":
                costs["segment"][res_id][0] += net
                costs["segment"][res_id][1] += row.get("capacity_cost", 0.0) * ratio
            else:
                # nothing is lost: what no layer names sits with the unassigned customer
                costs["customer"][0] += net
        costs["extra_products"] = set(self.env["product.product"].browse(list(costs["product"])).exists().ids)
        if orders:
            costs["extra_products"] |= set(orders.order_line.product_id.ids)
        return costs

    def _cmc_served_object_types(self):
        if self.statement_method != "abc":
            return super()._cmc_served_object_types()
        return ("customer", "order")

    def _cmc_object_partners(self, objects, abc):
        if self.statement_method != "abc":
            return super()._cmc_object_partners(objects, abc)
        return abc["partner_of"]

    def _cmc_spread_product_costs(self, facts, abc, missing, product_obj, sbu_of, unassigned_obj):
        """Whole ABC cost of each product on its units sold: the traced part replaces the standard variable cost."""
        if self.statement_method != "abc":
            return super()._cmc_spread_product_costs(facts, abc, missing, product_obj, sbu_of, unassigned_obj)
        rounding = self.currency_id.rounding
        by_product, weights = defaultdict(list), defaultdict(dict)
        for index, fact in enumerate(facts):
            by_product[fact["product_id"]].append(fact)
            if fact["quantity"] > 0:
                weights[fact["product_id"]][index] = fact["quantity"]
        for pid in [pid for pid in product_obj if abc["product"].get(pid) and pid not in weights]:
            # a product with ABC cost and no unit sold keeps its row, on no customer
            weights[pid] = {len(facts): 1.0}
            facts.append(self._cmc_cost_fact(pid, product_obj, sbu_of, unassigned_obj))
        for pid in product_obj:
            is_traced = pid in abc["traced"]
            total, traced = self._cmc_round(abc["product"].get(pid, 0.0)), self._cmc_round(abc["traced"].get(pid, 0.0))
            if is_traced:
                for fact in by_product[pid]:
                    fact["variable_cost"] = fact["variable_unit_cost"] = 0.0
                missing.discard(pid)
            if pid not in weights:
                continue
            if is_traced and traced:
                for index, share in spread(traced, weights[pid], rounding).items():
                    facts[index]["variable_cost"] = -share
                abc["traced_total"] -= traced
            rest = self._cmc_round(total - traced)
            shares = spread(rest, weights[pid], rounding) if rest else {}
            for index in weights[pid]:
                fact = facts[index]
                fact["product_sustaining_cost"] = -shares.get(index, 0.0)
                quantity = fact["quantity"]
                if not quantity:
                    continue
                if is_traced:
                    fact["variable_unit_cost"] = -fact["variable_cost"] / quantity
                fact["full_unit_cost"] = fact["variable_unit_cost"] + shares.get(index, 0.0) / quantity
        for fact in facts:
            if fact["product_id"]:
                fact["contribution_margin"] = self._cmc_round(fact["revenue"] + fact["variable_cost"])
                fact["floor_status"] = self._cmc_floor_status(
                    fact["unit_price"], fact["variable_unit_cost"], fact["full_unit_cost"], fact["quantity"])

    def _cmc_cost_fact(self, product_id, product_obj, sbu_of, unassigned_obj):
        return {
            **dict.fromkeys((
                "quantity", "revenue", "list_amount", "discount_amount", "unit_price", "variable_unit_cost", "full_unit_cost",
                "variable_cost", "contribution_margin", "product_sustaining_cost",
            ), 0.0),
            "date": date(self.date_to.year, self.date_to.month, 1), "product_id": product_id, "partner_id": 0, "salesperson_id": 0,
            "segment_value_id": False, "channel_value_id": False, "sbu_value_id": sbu_of.get(product_id, False),
            "product_object_id": product_obj[product_id], "customer_object_id": unassigned_obj, "floor_status": "ok",
        }

    def _cmc_product_abc(self, rows, abc, product_info):
        super()._cmc_product_abc(rows, abc, product_info)
        for row in rows:
            row["categ_id"] = product_info.get(row["product_id"], {}).get("categ_id", False)
        if self.statement_method != "abc":
            return
        for row in rows:
            cost = self._cmc_round(abc["product"].get(row["product_id"], 0.0))
            quantity = row["quantity"]
            unit = cost / quantity if quantity > 0 else 0.0
            row.update(abc_cost=cost, abc_unit_cost=unit, unit_margin=row["avg_price"] - unit if quantity > 0 else 0.0)

    # ---- rows read from the results ------------------------------------------

    def _cmc_compute_extra(self, abc):
        super()._cmc_compute_extra(abc)
        if self.statement_method != "abc":
            return
        engine = {"run_id": self.id}
        for model, rows in (
            ("cmc.profit.segment", self._cmc_segment_rows(abc)), ("cmc.profit.activity", self._cmc_activity_rows(abc)),
            ("cmc.profit.order", self._cmc_order_rows(abc)), ("cmc.profit.full.service", self._cmc_full_service_rows()),
            ("cmc.profit.check", self._cmc_check_rows(abc)),
        ):
            # why sudo: results are read-only for users; the engine writes them under the run sentinel
            self.env[model].sudo().create([{**row, **engine} for row in rows])
        self._cmc_abc_header()

    def _cmc_segment_rows(self, abc):
        if not abc["segment"]:
            return []
        rnd = self._cmc_round
        customers = self.customer_ids.filtered("partner_id")
        rows_of = {row.partner_id.id: row for row in customers}
        values = self.env["cmc.attribute.value"].browse(list(abc["segment"]))
        members = {}
        for code in set(values.attribute_id.mapped("code")):
            members.update(customers.partner_id._cmc_group_by_attribute(code))
        rows = []
        for value_id, (cost, capacity) in abc["segment"].items():
            served = [rows_of[pid] for pid in members.get(value_id, [])]
            margin = rnd(sum(row.served_margin for row in served))
            rows.append({
                "segment_value_id": value_id, "revenue": rnd(sum(row.revenue for row in served)), "served_margin": margin,
                "segment_cost": -rnd(cost), "capacity_cost": -rnd(capacity), "segment_margin": rnd(margin - cost),
            })
        return rows

    def _cmc_activity_rows(self, abc):
        """One row per customer and activity, from the flows of the ABC run that reach the customer or his orders."""
        groups = self.env["cmc.abc.flow"]._read_group(
            [("run_id", "=", self.abc_run_id.id), ("stage", "=", "object"), ("source_activity_id", "!=", False),
             ("target_object_id.object_type", "in", self._cmc_served_object_types())],
            ["source_activity_id", "target_object_id"], ["amount:sum", "driver_qty:sum", "rate:max"],
        )
        costs = {row.activity_id: row for row in self.abc_run_id.activity_cost_ids}
        # DL-535: a process adds up quantities of one driver, in the units of that driver
        mute = {activity.process_id.id for activity, row in costs.items() if row.used_qty and not row._cmc_driver_qty()}

        def driver_units(activity, quantity):
            row = costs.get(activity)
            return quantity * row._cmc_driver_qty() / row.used_qty if row and row.in_minutes and row.used_qty else quantity

        executions = self.abc_run_id._cmc_object_executions()
        totals = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])  # (partner, activity) -> [amount, quantity, rate, quantity in driver units]
        for activity, obj, amount, quantity, rate in groups:
            partner, kept = abc["partner_of"].get(obj.id), abc["kept"].get(obj.id, 1.0)
            if partner and kept:
                total = totals[partner, activity]
                total[0] += amount * kept
                total[1] += quantity * kept
                total[2] = rate
                total[3] += executions.get((activity.id, obj.id), driver_units(activity, quantity)) * kept
        customer_row = {row.partner_id.id: row.id for row in self.customer_ids.filtered("partner_id")}
        # [amount, quantity] of each process, for one customer and for all of them
        own, company = defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [0.0, 0.0])
        drivers = defaultdict(set)
        for (partner, activity), (amount, _quantity, _rate, units) in totals.items():
            process = activity.process_id.id
            # documents only assumed to be the units of the driver do not add up with real ones
            drivers[process].add((activity.driver_id.id or -activity.id, activity in costs and costs[activity].driver_unit_assumed))
            for total in (own[partner, process], company[process]):
                total[0] += amount
                total[1] += units

        def unit_cost(total, process):
            # why: quantities of different drivers do not add up
            return total[0] / total[1] if total[1] and len(drivers[process]) == 1 and process not in mute else 0.0

        return [
            {
                "customer_row_id": customer_row[partner], "partner_id": partner, "activity_id": activity.id,
                "process_id": activity.process_id.id,
                "layer": "distribution" if activity.cmc_profit_layer == "distribution" else "service",
                "driver_qty": quantity, "rate": rate, "per_minute": activity in costs and costs[activity].in_minutes, "amount": -self._cmc_round(amount),
                "process_unit_cost": unit_cost(own[partner, activity.process_id.id], activity.process_id.id),
                "process_unit_cost_company": unit_cost(company[activity.process_id.id], activity.process_id.id),
            }
            for (partner, activity), (amount, quantity, rate, _units) in totals.items() if partner in customer_row
        ]

    def _cmc_order_rows(self, abc):
        if not abc["orders"]:
            return []
        rnd = self._cmc_round
        orders = self._cmc_orders(list(abc["orders"]))
        info = orders.read(["partner_id", "date_order", "amount_untaxed", "currency_rate"], load=False)
        commercial = self._cmc_commercial_map({row["partner_id"] for row in info})
        lines = orders.env["sale.order.line"]._read_group(
            [("order_id", "in", orders.ids), ("product_id", "!=", False), ("is_downpayment", "=", False)],
            ["order_id", "product_id", "product_uom_id"], ["product_uom_qty:sum"],
        )
        day_of = {row["id"]: company_day(self.company_id, row["date_order"]) for row in info}
        month_of = {order_id: month_start(day) for order_id, day in day_of.items()}
        unit_cost = self._cmc_order_unit_costs(orders.env["product.product"].union(*[line[1] for line in lines]), set(month_of.values()))
        cost = defaultdict(float)
        for order, product, uom, quantity in lines:
            if uom:
                quantity = uom._compute_quantity(quantity, product.uom_id, round=False)
            cost[order.id] += quantity * unit_cost(product.id, month_of[order.id])
        rows = []
        for row in info:
            obj_id, activity_cost = abc["orders"][row["id"]]
            # the untaxed amount at the rate of the date of the order
            revenue = rnd(row["amount_untaxed"] / (row["currency_rate"] or 1.0))
            product_cost = -rnd(cost[row["id"]])
            margin = rnd(revenue + product_cost)
            rows.append({
                "cost_object_id": obj_id, "partner_id": commercial[row["partner_id"]], "date": day_of[row["id"]],
                "revenue": revenue, "product_cost": product_cost, "product_margin": margin, "activity_cost": -rnd(activity_cost),
                "order_profit": rnd(margin - activity_cost),
            })
        return rows

    def _cmc_order_unit_costs(self, products, months):
        """(product id, month) -> cost per unit: that of the units sold in the run, else the standard of the month of the order."""
        sold = {
            row.product_id.id: -(row.variable_cost + row.product_sustaining_cost) / row.quantity
            for row in self.product_ids if row.quantity > 0
        }
        unsold = products.filtered(lambda product: product.id not in sold)
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(unsold, company=self.company_id)
        object_of = dict(zip(unsold.ids, objects.ids))
        rates = self._cmc_unit_rates(objects, sorted(months))
        return lambda pid, month: sold[pid] if pid in sold else rates.get((object_of.get(pid), month, "variable"), 0.0)

    def _cmc_full_service_rows(self):
        """Frost: ABC rate + unused capacity + SG&A, both on the ABC cost. Sets the unused capacity rate of the header."""
        abc = self.abc_run_id
        if not (self.full_service_cost and abc.total_object_cost):
            return []
        rnd = self._cmc_round
        idle, sga = abc.unused_capacity_cost / abc.total_object_cost, self.sga_rate / 100
        self.write({"unused_capacity_rate": idle * 100})
        rows = []
        for row in abc.activity_cost_ids.filtered("rate"):
            one = row.rate * abc._cmc_executions_qty(row, 1)  # the rate of a timed activity is per minute
            cost, unused, general = rnd(one), rnd(one * idle), rnd(one * sga)
            rows.append({
                "activity_id": row.activity_id.id, "abc_cost": cost, "unused_cost": unused, "sga_cost": general,
                "full_service_cost": rnd(cost + unused + general),
            })
        return rows

    def _cmc_check_rows(self, abc):
        """The statement closes on the company: what the layers add up to against revenue, standard cost and the whole ABC run."""
        rnd, rounding = self._cmc_round, self.currency_id.rounding
        expected = rnd(self.contribution_total - self.abc_traced_cost - abc["whole"] - abc["sustaining"] - abc["unused"])
        difference = rnd(expected - self.operating_profit)
        if difference:
            raise UserError(self.env._(
                "The statement does not reconcile with the company result: difference %s.",
                formatLang(self.env, difference, currency_obj=self.currency_id),
            ))
        named = rnd(sum(self.customer_ids.filtered("partner_id").mapped("revenue")))
        unexplained = rnd(self.gl_revenue - named)
        return [
            {
                "code": "operating_profit", "label": self.env._("Customers + channels + segments + structure + unused capacity = company result"),
                "expected": expected, "actual": self.operating_profit, "difference": difference, "status": "ok",
            },
            {
                "code": "revenue", "label": self.env._("Revenue of the customers = revenue of the general ledger"),
                "expected": self.gl_revenue, "actual": named, "difference": unexplained,
                "status": "warning" if float_compare(unexplained, 0.0, precision_rounding=rounding) else "ok",
            },
        ]

    def _cmc_abc_header(self):
        served = self.activity_line_ids.partner_id
        silent = self.customer_ids.filtered(lambda row: row.partner_id and row.revenue > 0 and row.partner_id not in served)
        warnings = [
            self.env._("Customer %s has revenue but no activity: check the customer drivers.", name)
            for name in sorted(silent.mapped("partner_id.name"))
        ]
        values = {"compute_warning": "\n".join(warnings) or False}
        if self.abc_run_id.trace_direct and not self.booked_variable_cost:
            values["variable_cost_method"] = self.env._("Variable product costs traced by the ABC run.")
        self.write(values)
