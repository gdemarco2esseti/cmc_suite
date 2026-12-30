from itertools import pairwise

from odoo import api, fields, models
from odoo.exceptions import UserError

STATEMENT_TYPES = [("reconciliation", "Reconciliation"), ("contribution", "Contribution statement")]


class CmcCostingReconciliation(models.Model):
    """The two tables of FS-0302, shown on the run and cumulated by the statement."""

    _inherit = "cmc.costing.reconciliation"

    def _cmc_check_cumulable(self):
        runs = self.sorted("date_from")
        if len(runs.company_id) > 1 or len({run.version_id.id for run in runs}) > 1:
            raise UserError(self.env._("Cumulate reconciliations of one company and one version."))
        draft = runs.filtered(lambda run: run.state != "done")
        if draft:
            raise UserError(self.env._("Compute %s first.", ", ".join(draft.mapped("display_name"))))
        if any(later.date_from <= earlier.date_to for earlier, later in pairwise(runs)):
            raise UserError(self.env._("The periods overlap: a result would be counted twice."))
        return runs

    def _cmc_reconciliation_rows(self):
        """[(key, label, kind, {run id: amount}, total)]"""
        runs = self

        def flow(key, label, kind, getter=None):
            values = {run.id: getter(run) if getter else run[key] for run in runs}
            return (key, label, kind, values, sum(values.values()))

        def stock(key, label, edge):
            values = {run.id: sum(run.line_ids.mapped(key)) for run in runs}
            return (key, label, "amount", values, values[runs[edge].id])

        rows = [
            flow("direct_result", self.env._("Direct costing result"), "subtotal"),
            flow("suspended_fixed", self.env._("+ Fixed industrial costs suspended in the closing inventories"), "amount"),
            flow("released_fixed", self.env._("− Fixed industrial costs released from the opening inventories"), "amount"),
        ]
        if any(runs.mapped("internal_margin")):
            rows.append(flow("internal_margin", self.env._("− Internal margin held in inventories"), "amount"))
        rows += [
            flow("full_result", self.env._("= Full costing result"), "result"),
            flow("unexplained_difference", self.env._("Unexplained difference"), "amount"),
            stock("opening_variable", self.env._("Opening inventories at variable cost"), 0),
            stock("opening_industrial", self.env._("Opening inventories at industrial cost"), 0),
            stock("closing_variable", self.env._("Closing inventories at variable cost"), -1),
            stock("closing_industrial", self.env._("Closing inventories at industrial cost"), -1),
        ]
        if any(runs.mapped("unused_capacity")):
            rows.append(flow("unused_capacity", self.env._("Unused capacity, already a cost of both results"), "info"))
        if "odoo_value" in self.env["cmc.inventory.valuation"]._fields:  # cmc_full_costing_stock
            values = {run.id: run.valuation_id.odoo_value for run in runs}
            gaps = {run.id: sum(run.line_ids.mapped("closing_industrial")) - values[run.id] for run in runs}
            rows += [
                ("odoo_value", self.env._("Closing inventories of the Odoo stock"), "info", values, values[runs[-1].id]),
                ("odoo_difference", self.env._("Difference from the Odoo stock"), "info", gaps, gaps[runs[-1].id]),
            ]
        return rows

    def _cmc_contribution_rows(self):
        runs = self
        # why sudo: the runs were read as the user and lock their direct costing run
        margins = runs.margin_run_id.sudo()
        costs = {
            (margin.id, bucket): amount
            for margin, bucket, amount in self.env["cmc.margin.fact"].sudo()._read_group(
                [("run_id", "in", margins.ids)], ["run_id", "bucket"], ["amount:sum"])
        }
        figures = {}
        for run in runs:
            margin = run.margin_run_id.sudo()
            production = costs.get((margin.id, "variable_industrial"), 0.0) + costs.get((margin.id, "variable_indirect"), 0.0)
            commercial = costs.get((margin.id, "variable_commercial"), 0.0)
            change = sum(line.opening_variable - line.closing_variable for line in run.line_ids)
            contribution = margin.revenue_total - production - change - commercial
            figures[run.id] = {
                "revenue": margin.revenue_total, "variable_production": production, "inventory_change": change, "variable_sold": production + change,
                "variable_commercial": commercial, "contribution": contribution, "fixed": contribution - run.direct_result, "result": run.direct_result,
            }
        rows = []

        def add(key, label, kind):
            values = {run_id: figure[key] for run_id, figure in figures.items()}
            rows.append((key, label, kind, values, sum(values.values())))

        add("revenue", self.env._("Revenue"), "revenue")
        add("variable_production", self.env._("Variable production costs"), "amount")
        add("inventory_change", self.env._("Change of inventories at variable cost"), "amount")
        add("variable_sold", self.env._("Variable cost of the goods sold"), "subtract")
        if any(figure["variable_commercial"] for figure in figures.values()):
            add("variable_commercial", self.env._("Variable commercial costs"), "subtract")
        add("contribution", self.env._("Contribution margin"), "subtotal")
        add("fixed", self.env._("Fixed costs"), "subtract")
        add("result", self.env._("Operating result"), "result")
        return rows

    def _cmc_payload(self, statement_type):
        runs = self._cmc_check_cumulable()
        title = dict(self.env["cmc.costing.reconciliation.statement"]._fields["statement_type"]._description_selection(self.env))[statement_type]
        currency = runs.currency_id
        rows = runs._cmc_contribution_rows() if statement_type == "contribution" else runs._cmc_reconciliation_rows()
        periods = [run._cmc_period_label() for run in runs]
        return {
            "title": title,
            "subtitle": " · ".join([
                runs.company_id.name, " – ".join(dict.fromkeys([periods[0], periods[-1]])),
                runs.version_id.display_name or self.env._("Actual"), *dict.fromkeys(runs.mapped("header_text")),
            ]),
            "currency": currency.symbol or "",
            "digits": currency.decimal_places,
            "columns": [{"key": str(run.id), "label": period} for run, period in zip(runs, periods, strict=True)],
            "rows": [{
                "key": key, "label": label, "kind": kind, "total": currency.round(total),
                "values": {str(run_id): currency.round(amount) for run_id, amount in values.items()},
            } for key, label, kind, values, total in rows],
        }


class CmcCostingReconciliationStatement(models.TransientModel):
    """FS-0302 AC-03 and AC-07: one or more periods side by side, with their cumulated figures."""

    _name = "cmc.costing.reconciliation.statement"
    _inherit = ["cmc.reclass.mixin"]
    _description = "Reconciliation Statement"

    reconciliation_ids = fields.Many2many(
        "cmc.costing.reconciliation", "cmc_reconciliation_statement_rel", "statement_id", "reconciliation_id", string="Periods", required=True)
    statement_type = fields.Selection(STATEMENT_TYPES, string="Statement", required=True, default="reconciliation")

    @api.depends("reconciliation_ids", "statement_type")
    def _compute_display_name(self):
        for statement in self:
            statement.display_name = self.env._("Cumulated View")

    @api.constrains("reconciliation_ids")
    def _check_reconciliation_ids(self):
        for statement in self:
            statement.reconciliation_ids._cmc_check_cumulable()

    @api.depends("reconciliation_ids", "statement_type")
    def _compute_cmc_reclass_json(self):
        return super()._compute_cmc_reclass_json()

    def _cmc_reclass(self):
        self.ensure_one()
        return self.reconciliation_ids._cmc_payload(self.statement_type) if self.reconciliation_ids else False

    def action_print(self):
        return self.env.ref("cmc_full_costing_margin.action_report_costing_reconciliation").report_action(self)
