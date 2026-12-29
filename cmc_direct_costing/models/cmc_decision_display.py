"""Read-only wrappers of the decision form: figures already computed elsewhere, laid out for the screen."""

from odoo import api, fields, models
from odoo.tools import formatLang

from .cmc_decision_entry import EXCLUDED
from .cmc_decision_replacement import INFLOWS

CHART_WIDTH, CHART_HEIGHT, CHART_LEFT, CHART_BOTTOM = 640, 260, 90, 30


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    verdict_amount = fields.Monetary(string="Advantage", compute="_compute_verdict_amount")
    proposed_outcome_name = fields.Char(string="Outcome Proposed", related="proposed_alternative_id.name")
    comparison_html = fields.Html(compute="_compute_comparison_html", sanitize=False)
    items_html = fields.Html(compute="_compute_items_html", sanitize=False)
    statement_html = fields.Html(compute="_compute_statement_html", sanitize=False)

    @api.depends("differential")
    def _compute_verdict_amount(self):
        for decision in self:
            decision.verdict_amount = abs(decision.differential)

    def _cmc_money(self, value):
        return formatLang(self.env, value, currency_obj=self.currency_id)

    def _cmc_grid(self, blocks):
        return self.env["ir.qweb"]._render("cmc_direct_costing.decision_grid", {"blocks": blocks}) if blocks else False

    def _cmc_total_row(self, label, values, kind="total"):
        return {"cells": [label, *("" if value is None else self._cmc_money(value) for value in values)], "kind": kind}

    # ---- comparison of the alternatives, relevant items only ----------------

    @api.depends(
        "state", "differential", "entry_ids.classification", "entry_ids.amount_ids.amount", "alternative_ids.differential",
        "line_ids.amount_current", "line_ids.amount_alternative", "flow_ids.amount", "flow_ids.relevant",
    )
    def _compute_comparison_html(self):
        for decision in self:
            saved = decision._origin
            decision.comparison_html = saved._cmc_grid(saved._cmc_comparison_blocks()) if saved else False

    def _cmc_comparison_blocks(self):
        self.ensure_one()
        alternatives = self.alternative_ids
        head = [self.env._("Item"), *alternatives.mapped("name")]
        rows = []
        if self._cmc_from_flows():
            labels = dict(self.env["cmc.decision.flow"]._fields["kind"]._description_selection(self.env))
            flows = self.flow_ids.filtered("relevant")
            for kind in dict.fromkeys(flows.mapped("kind")):
                of_kind = flows.filtered(lambda flow: flow.kind == kind)
                sums = [sum(of_kind.filtered(lambda flow: flow.alternative_id == alt).mapped("amount")) for alt in alternatives]
                rows.append(self._cmc_total_row("%s (+)" % labels[kind] if kind in INFLOWS else labels[kind], sums, ""))
        elif self.entry_ids:
            relevant = self.entry_ids.filtered(lambda entry: entry.classification not in EXCLUDED)
            revenues = relevant.filtered(lambda entry: entry.entry_type == "revenue")
            for title, entries in ((self.env._("Revenues"), revenues), (self.env._("Costs"), relevant - revenues)):
                # headings only when both kinds are there to be told apart
                if revenues and entries:
                    rows.append({"cells": [title] + [""] * len(alternatives), "kind": "section"})
                for entry in entries:
                    amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
                    rows.append(self._cmc_total_row(entry.name, [amounts.get(alt, 0.0) for alt in alternatives], ""))
            if rows and revenues:
                margins = [0.0 - cost for cost in alternatives.mapped("relevant_cost")]
                rows.append(self._cmc_total_row(self.env._("Relevant margin"), margins))
            elif rows:
                rows.append(self._cmc_total_row(self.env._("Relevant cost"), alternatives.mapped("relevant_cost")))
        else:
            lines = self.line_ids.filtered("relevant")
            head = [self.env._("Item"), self.env._("Current situation"), self.env._("Alternative")]
            rows = [self._cmc_total_row(line.name, [line.amount_current, line.amount_alternative], "") for line in lines]
        if not rows:
            return []
        # the figure of an engine type exists only once computed
        if len(head) == len(alternatives) + 1 and (self.state == "done" or self._cmc_from_entries() or self._cmc_from_flows()):
            rows.append(self._cmc_total_row(
                self.env._("Differential result"), [None if alt.is_current else alt.differential for alt in alternatives], "result",
            ))
        return [{"title": False, "head": head, "nums": len(head) - 1, "rows": rows}]

    # ---- items: relevant and excluded ---------------------------------------

    @api.depends(
        "entry_ids.classification", "entry_ids.amount_ids.amount", "entry_ids.classification_reason", "alternative_ids.name",
        "book_value", "flow_ids.relevant",
    )
    def _compute_items_html(self):
        for decision in self:
            saved = decision._origin
            decision.items_html = saved._cmc_grid(saved._cmc_items_blocks()) if saved else False

    def _cmc_items_blocks(self):
        self.ensure_one()
        labels = self._cmc_classification_labels()
        alternatives = self.alternative_ids
        head = [self.env._("Item"), *alternatives.mapped("name"), self.env._("Proposed"), self.env._("Chosen"), self.env._("Reason")]

        def row(entry):
            amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
            return {"cells": [
                entry.name, *(self._cmc_money(amounts.get(alt, 0.0)) for alt in alternatives),
                labels.get(entry.proposed_classification, ""), labels.get(entry.classification, ""), entry.classification_reason or "",
            ], "kind": "changed" if entry.is_reclassified else ""}

        blocks = []
        relevant = self.entry_ids.filtered(lambda entry: entry.classification not in EXCLUDED)
        if relevant:
            blocks.append({
                "title": self.env._("Relevant items"), "head": head, "nums": len(alternatives), "rows": [row(e) for e in relevant],
            })
        excluded_entries = self.entry_ids - relevant
        excluded_title = self.env._("Shown and left out of the result (irrelevant and sunk)")
        if excluded_entries:
            blocks.append({
                "title": excluded_title, "head": head, "nums": len(alternatives), "muted": True,
                "rows": [row(e) for e in excluded_entries],
            })
        elif items := self._cmc_excluded_items():
            blocks.append({
                "title": excluded_title, "head": [self.env._("Item"), self.env._("Amount"), self.env._("Classification")], "nums": 1,
                "muted": True,
                "rows": [{"cells": [i["name"], self._cmc_money(i["amount"]), labels[i["classification"]]], "kind": ""} for i in items],
            })
        return blocks

    # ---- statement of the type ----------------------------------------------

    @api.depends(
        "state", "decision_type", "result_with", "result_without", "min_price", "target_price", "quote_price", "full_cost_unit",
        "has_target_price", "indifference_qty", "unit_cost_ids.unit_cost", "volume", "buy_price_unit", "opportunity_cost",
    )
    def _compute_statement_html(self):
        for decision in self:
            saved = decision._origin
            html = False
            if saved and saved.state == "done":
                if saved.decision_type == "drop_line":
                    html = saved._cmc_grid(saved._cmc_with_without_blocks())
                elif saved.decision_type == "special_order":
                    html = self.env["ir.qweb"]._render("cmc_direct_costing.decision_price_levels", {"levels": saved._cmc_price_boxes()})
                elif saved.decision_type == "make_or_buy" and saved.unit_cost_ids and saved.volume:
                    html = self.env["ir.qweb"]._render("cmc_direct_costing.decision_cost_lines", saved._cmc_cost_chart())
            decision.statement_html = html

    def _cmc_with_without_blocks(self):
        rows = self._cmc_with_without()
        if not rows:
            return []
        labels = {
            "cm1": self.env._("1st contribution margin"), "fixed": self.env._("Fixed costs"), "result": self.env._("Result"),
        }
        return [{
            "title": False, "nums": 3,
            "head": ["", self.env._("With the object"), self.env._("Without the object"), self.env._("Change")],
            "rows": [
                self._cmc_total_row(
                    labels[r["key"]], [r["with"], r["without"], r["without"] - r["with"]], "result" if r["key"] == "result" else "",
                ) for r in rows
            ],
        }]

    def _cmc_price_boxes(self):
        """The price levels from the lowest to the highest, the offered price among them."""
        labels = {
            "min": self.env._("Minimum price"), "offered": self.env._("Offered price"), "full": self.env._("Full cost"),
            "target": self.env._("Target price"),
        }
        levels = sorted(self._cmc_price_levels(), key=lambda level: (not level["available"], level["price"] or 0.0))
        return [{
            "key": level["key"], "label": labels[level["key"]],
            "price": self._cmc_money(level["price"]) if level["available"] else self.env._("Not available"),
        } for level in levels]

    def _cmc_cost_chart(self):
        """Coordinates of the two straight cost lines, up to past the volume and the indifference quantity."""
        top_qty = 1.5 * max(self.volume, self.indifference_qty)
        quantities = [0.0, self.volume, top_qty]
        if self.has_indifference and self.indifference_qty:
            quantities.insert(1, self.indifference_qty)
        points = self.cmc_cost_lines(sorted(set(quantities)))
        top_cost = max(max(p["make"], p["buy"]) for p in points) or 1.0

        def x(qty):
            return round(CHART_LEFT + qty / top_qty * (CHART_WIDTH - CHART_LEFT - 10), 1)

        def y(cost):
            return round(CHART_HEIGHT - CHART_BOTTOM - cost / top_cost * (CHART_HEIGHT - CHART_BOTTOM - 10), 1)

        def number(qty):
            return self._cmc_number(round(qty))

        return {
            "width": CHART_WIDTH, "height": CHART_HEIGHT, "left": CHART_LEFT, "base": CHART_HEIGHT - CHART_BOTTOM,
            "make": " ".join("%s,%s" % (x(p["quantity"]), y(p["make"])) for p in points),
            "buy": " ".join("%s,%s" % (x(p["quantity"]), y(p["buy"])) for p in points),
            "marks": [
                {"x": x(qty), "label": label, "row": row} for row, (qty, label) in enumerate([
                    (self.volume, self.env._("Volume %s", number(self.volume))),
                    *([(self.indifference_qty, self.env._("Indifference %s", number(self.indifference_qty)))]
                      if self.has_indifference and self.indifference_qty else []),
                ])
            ],
            "ticks": [{"y": y(top_cost * share), "label": self._cmc_money(top_cost * share)} for share in (0.0, 0.5, 1.0)],
            "head": [self.env._("Quantity"), self.env._("Make"), self.env._("Buy")],
            "rows": [[number(p["quantity"]), self._cmc_money(p["make"]), self._cmc_money(p["buy"])] for p in points],
        }


class CmcDecisionEntry(models.Model):
    _inherit = "cmc.decision.entry"

    amounts_label = fields.Char(string="Amounts per Alternative", compute="_compute_amounts_label")

    @api.depends("amount_ids.amount", "amount_ids.alternative_id.name", "decision_id.alternative_ids")
    def _compute_amounts_label(self):
        for entry in self:
            amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
            entry.amounts_label = " · ".join(
                "%s: %s" % (alt.name, entry.decision_id._cmc_money(amounts.get(alt, 0.0))) for alt in entry.decision_id.alternative_ids
            )
