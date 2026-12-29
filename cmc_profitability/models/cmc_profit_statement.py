"""Display payloads of the run form and of its PDF (FS-0312): layered statement and whale curve."""
from collections import defaultdict

from odoo import api, fields, models

# beyond these the customers are summed in one column: the table stays readable and its totals still close
STATEMENT_CUSTOMERS = 8
LAYER_FIELDS = (
    "revenue", "variable_cost", "product_sustaining_cost", "product_margin", "distribution_cost", "cost_to_serve", "capital_charge",
)


class CmcProfitRun(models.Model):
    _name = "cmc.profit.run"
    _inherit = ["cmc.profit.run", "cmc.reclass.mixin"]

    cmc_whale_json = fields.Json(string="Whale Curve", compute="_compute_cmc_whale_json")
    cmc_product_whale_json = fields.Json(string="Product Whale Curve", compute="_compute_cmc_whale_json")

    @api.depends("state", "operating_profit")
    @api.depends_context("lang")
    def _compute_cmc_reclass_json(self):
        return super()._compute_cmc_reclass_json()

    def _cmc_reclass(self):
        self.ensure_one()
        if self.state != "done":
            return False
        totals = {line["key"]: line["amount"] for line in self._cmc_layered_statement()}
        views = [
            {"key": key, "label": label, **self._cmc_statement_view(key, columns, totals)}
            for key, label, columns in (
                ("customer", self.env._("Customers"), self._cmc_statement_customers()),
                ("channel", self.env._("Channels"), self._cmc_statement_channels()),
                ("area", self.env._("Areas"), self._cmc_statement_areas()),
                ("agent", self.env._("Agents"), self._cmc_statement_agents()),
            )
        ]
        payload = self._reclass_payload(self.env._("Layered profitability"), views[0]["columns"], views[0]["rows"])
        return {**payload, "views": views, "note": self.service_cost_method or ""}

    def _cmc_statement_column(self, key, label, rows):
        amounts = {name: sum(rows.mapped(name)) if name in rows._fields else 0.0 for name in LAYER_FIELDS}
        return {"key": str(key), "label": label, "amounts": amounts}

    def _cmc_statement_customers(self):
        rows = self.customer_ids.sorted(lambda row: (not row.partner_id, row.rank, row.id))
        ranked = rows.filtered("partner_id")
        columns = [self._cmc_statement_column(row.id, row.partner_id.display_name, row) for row in ranked[:STATEMENT_CUSTOMERS]]
        others = ranked[STATEMENT_CUSTOMERS:]
        if others:
            columns.append(self._cmc_statement_column("others", self.env._("Other customers (%s)", len(others)), others))
        if rows - ranked:
            columns.append(self._cmc_statement_column("none", self.env._("Unassigned"), rows - ranked))
        return columns

    def _cmc_statement_channels(self):
        # why from the customer rows: the channel row keeps the margin and the channel cost, not the layers above them
        by_channel = self.customer_ids.grouped("channel_value_id")
        costs = {row.channel_value_id: row.channel_cost for row in self.channel_ids}
        empty = self.env["cmc.profit.customer"]
        columns = []
        for channel in [*costs, *(channel for channel in by_channel if channel not in costs)]:
            column = self._cmc_statement_column(
                channel.id or "none", channel.name or self.env._("Unassigned"), by_channel.get(channel, empty),
            )
            column["channel_cost"] = costs.get(channel, 0.0)
            columns.append(column)
        return columns

    def _cmc_statement_areas(self):
        unassigned = self.env._("Unassigned")
        return [
            self._cmc_statement_column(row.id, row.country_state_id.name or row.country_id.name or unassigned, row)
            for row in self.area_ids
        ]

    def _cmc_statement_agents(self):
        unassigned = self.env._("Unassigned")
        # why sudo: the names of the salespersons of a run the user may read
        return [
            self._cmc_statement_column(row.id, row.salesperson_id.sudo().name or unassigned, row) for row in self.agent_ids
        ]

    def _cmc_statement_view(self, dimension, columns, totals):
        """Rows of the transposed table: a column per object, the company levels in the total column only."""
        table = []

        def add(label, kind, total, value=None, optional=False):
            if optional and not total:
                return
            values = {column["key"]: value(column) for column in columns} if value else None
            table.append({"label": label, "kind": kind, "values": values, "total": total})

        def of(*names):
            return lambda column: sum(column["amounts"][name] for name in names)

        def margin(column):
            return column["amounts"]["product_margin"] + column["amounts"]["cost_to_serve"]

        def off_invoice(column):
            amounts = column["amounts"]
            return amounts["product_margin"] - amounts["revenue"] - amounts["variable_cost"] - amounts["product_sustaining_cost"]

        add(self.env._("Revenue"), "revenue", totals["revenue"], of("revenue"))
        add(self.env._("Off-invoice adjustments"), "subtract", totals["off_invoice"], off_invoice, optional=True)
        add(self.env._("Variable product costs"), "subtract", totals["variable_cost"], of("variable_cost"))
        add(self.env._("Product-sustaining costs"), "subtract", totals["product_sustaining"], of("product_sustaining_cost"), optional=True)
        add(self.env._("Product margin"), "subtotal", totals["product_margin"], of("product_margin"))
        add(self.env._("Distribution activities"), "subtract", totals["distribution_cost"], of("distribution_cost"))
        add(self.env._("Margin after distribution"), "subtotal", totals["distribution_margin"],
            of("product_margin", "distribution_cost"))
        add(self.env._("Customer service activities"), "subtract", totals["service_cost"],
            lambda column: column["amounts"]["cost_to_serve"] - column["amounts"]["distribution_cost"])
        add(self.env._("Customer margin"), "result", totals["customer_margin"], margin)
        add(self.env._("Customer margin %"), "percent", totals["customer_margin"] / totals["revenue"] * 100 if totals["revenue"] else 0.0,
            lambda column: margin(column) / column["amounts"]["revenue"] * 100 if column["amounts"]["revenue"] else None)
        by_channel = dimension == "channel"
        add(self.env._("Channel-specific costs"), "subtract", totals["channel_cost"],
            (lambda column: column["channel_cost"]) if by_channel else None)
        if by_channel:
            add(self.env._("Channel margin"), "subtotal", self.currency_id.round(totals["customer_margin"] + totals["channel_cost"]),
                lambda column: margin(column) + column["channel_cost"])
        add(self.env._("Segment costs"), "subtract", totals.get("segment_cost", 0.0), optional=True)
        add(self.env._("Business-sustaining costs"), "subtract", totals["business_sustaining_cost"])
        add(self.env._("Unused capacity"), "subtract", totals.get("unused_capacity_cost", 0.0), optional=True)
        add(self.env._("Operating profit"), "result", totals["operating_profit"])
        add(self.env._("Capital charge"), "subtract", totals["capital_charge"], of("capital_charge"))
        add(self.env._("Economic Profit"), "result", totals["economic_profit"])
        reconciliation = (
            (self.env._("ABC cost of the suppliers"), totals["supplier_activity"]),
            (self.env._("Booked variable cost less standard"), totals.get("variable_cost_adjustment", 0.0)),
            (self.env._("Costs assigned to no layer"), totals["unassigned_cost"]),
        )
        for label, amount in reconciliation:
            add(label, "subtract", amount, optional=True)
        if any(amount for _label, amount in reconciliation):
            add(self.env._("Operating profit reconciled with the ledger"), "result", totals["reconciled_profit"])
        return {"columns": [{"key": column["key"], "label": column["label"]} for column in columns], "rows": table}

    # ---- whale curve ------------------------------------------------------------

    @api.depends("state", "operating_profit", "cmc_confirmed")
    @api.depends_context("lang")
    def _compute_cmc_whale_json(self):
        for run in self:
            done = run.state == "done"
            run.cmc_whale_json = run._cmc_whale_payload() if done else False
            run.cmc_product_whale_json = run._cmc_whale_payload("product") if done and run.statement_method == "abc" else False

    def _cmc_whale_step_labels(self):
        return {
            "unassigned": self.env._("Unassigned"),
            "off_invoice": self.env._("Off-invoice adjustments"),
            "cost_to_serve": self.env._("Cost to serve"),
            "channel_cost": self.env._("Channel-specific costs"),
            "segment_cost": self.env._("Segment costs"),
            "business_sustaining_cost": self.env._("Business-sustaining costs"),
            "unused_capacity_cost": self.env._("Unused capacity"),
        }

    def _cmc_whale_payload(self, dimension="customer"):
        points = self._cmc_whale_points(dimension)
        key = "partner_id" if dimension == "customer" else "product_id"
        records = self.env["res.partner" if dimension == "customer" else "product.product"].browse(
            [point[key] for point in points if point[key]])
        names = {record.id: record.display_name for record in records}
        labels = dict(self.env["res.partner"]._fields["cmc_caution_label"]._description_selection(self.env))
        steps = self._cmc_whale_step_labels()
        hints = {row.caution_label: row.caution_hint for row in self.customer_ids if row.caution_hint} if dimension == "customer" else {}
        # why amounts and not percentages: on a loss the percentages are all 0 and the curve keeps its shape
        top = max([point["cumulative_profit"] for point in points] or [0.0])
        symbol = self._reclass_ccy()
        payload = {
            "rows": [
                {
                    "label": names.get(point[key]) or steps.get(point.get("step")) or self.env._("Operating profit"),
                    "arrival": not point[key] and not point.get("step"),
                    "caution": labels[point["caution_label"]] if point["caution_label"] not in (False, "none") else False,
                    "amount": self._reclass_fmt(point["cumulative_profit"], "amount", symbol),
                    "pct": False if point["pct"] is False else self._reclass_fmt(point["pct"], "percent", symbol),
                    "width": round(max(point["cumulative_profit"], 0.0) / top * 100, 1) if top > 0 else 0.0,
                    "peak": bool(point[key]) and top > 0 and point["cumulative_profit"] == top,
                }
                for point in points
            ],
            "legend": list(hints.values()),
        }
        if self.statement_method == "abc":
            total = self.whale_total if dimension == "customer" else self.operating_profit
            payload.update(
                message=total <= 0 and self.env._("Total profit ≤ 0: the percentages of the profit are not meaningful."),
                warning=not self.cmc_confirmed and self.env._("Run not confirmed: the values can change."),
                note=self.env._("Information is not a decision: no action on the customers is automatic."),
            )
        return payload

    def _cmc_whale_points(self, dimension="customer"):
        """The ranked customers (or products). Layered statement: then the arrival point, the operating profit.
        ABC statement: then one step per company cost, the last one being the operating profit."""
        self.ensure_one()
        self.check_access("read")
        customer = dimension == "customer"
        model, key = ("cmc.profit.customer", "partner_id") if customer else ("cmc.profit.product", "product_id")
        rows = self.env[model].search([("run_id", "=", self.id), ("rank", ">", 0)], order="rank")
        abc = self.statement_method == "abc"
        base = self.whale_total if customer else self.operating_profit
        points = [
            {
                key: row[key].id, "cumulative_profit": row.cumulative_profit,
                "pct": False if abc and base <= 0 else row.cumulative_profit_pct,
                "caution_label": row.caution_label if customer else False,
                **({"step": False} if abc else {}),
            }
            for row in rows
        ]
        if not abc:
            arrival = 100.0 if self.operating_profit > 0 else 0.0
            return [*points, {key: False, "cumulative_profit": self.operating_profit, "pct": arrival, "caution_label": False}]
        nobody = self.env[model].search([("run_id", "=", self.id), (key, "=", False)])
        steps = [("unassigned", sum(nobody.mapped("customer_profit" if customer else "product_margin")))]
        if not customer:
            steps += [
                ("off_invoice", self.contribution_total - self.revenue_total - self.variable_cost_total),
                ("cost_to_serve", self.cost_to_serve_total),
            ]
        steps += [
            ("channel_cost", self.channel_cost_total), ("segment_cost", self.segment_cost_total),
            ("business_sustaining_cost", self.business_sustaining_cost), ("unused_capacity_cost", self.unused_capacity_cost),
        ]
        cumulative = points[-1]["cumulative_profit"] if points else 0.0
        for step, amount in steps:
            if self.currency_id.is_zero(amount):
                continue
            cumulative = self.currency_id.round(cumulative + amount)
            points.append({
                key: False, "step": step, "amount": amount, "cumulative_profit": cumulative,
                "pct": cumulative / base * 100 if base > 0 else False, "caution_label": False,
            })
        return points

