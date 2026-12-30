"""Rows the ABC statement adds (FS-0408): activities behind a customer, segments, orders, full service cost, checks."""
from odoo import api, fields, models
from odoo.exceptions import UserError

from .cmc_abc_activity import PROFIT_LAYERS


class CmcProfitActivity(models.Model):
    _name = "cmc.profit.activity"
    _inherit = ["cmc.profit.result"]
    _description = "Activity behind a Customer"
    _order = "amount, id"
    _rec_name = "activity_id"

    customer_row_id = fields.Many2one("cmc.profit.customer", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", string="Customer", index=True)
    activity_id = fields.Many2one("cmc.abc.activity", index=True)
    process_id = fields.Many2one("cmc.abc.activity", string="Process")
    layer = fields.Selection(PROFIT_LAYERS)
    driver_qty = fields.Float(string="Driver Quantity")
    rate = fields.Float(digits=(16, 4), aggregator=None)
    per_minute = fields.Boolean()
    unit = fields.Char(compute="_compute_unit", compute_sudo=True, help="Unit of the quantity; the rate is per one of it.")
    can_open = fields.Boolean(string="Has Documents to Open", compute="_compute_can_open")
    amount = fields.Monetary()
    process_unit_cost = fields.Float(string="Process Cost per Unit", digits=(16, 6), aggregator=None)
    process_unit_cost_company = fields.Float(string="Company Cost per Unit", digits=(16, 6), aggregator=None)

    @api.depends("per_minute", "activity_id.driver_id.name", "activity_id.driver_id.uom_id")
    @api.depends_context("lang")
    def _compute_unit(self):
        for row in self:
            driver = row.activity_id.driver_id
            row.unit = self.env._("min") if row.per_minute else driver.uom_id.name or driver.name

    @api.depends("activity_id", "run_id")
    @api.depends_context("uid")
    def _compute_can_open(self):
        """A button only for who can read the documents behind the activity."""
        models_of = {}  # (run, activity) -> document models the action may open
        for row in self:
            key = row.run_id.id, row.activity_id.id
            if key not in models_of:
                # why sudo: only the names of the document models are read
                models_of[key] = row.sudo()._cmc_document_model_names()
            names = models_of[key]
            row.can_open = bool(names) and all(name in self.env and self.env[name].has_access("read") for name in names)

    def _cmc_document_model_names(self):
        abc = self.run_id.abc_run_id
        if "time_cost_ids" in abc._fields:
            timed = abc.time_cost_ids.filtered(lambda cost: cost.activity_id == self.activity_id)
            if timed:
                return set(timed.mapped("document_model"))
        if self.env["cmc.abc.flow"].search_count([
            ("run_id", "=", abc.id), ("source_activity_id", "=", self.activity_id.id), ("target_object_id.res_model", "=", "sale.order"),
        ], limit=1):
            return {"sale.order"}
        return set(self.activity_id.driver_id.count_rule_ids.mapped("document_model"))

    def action_cmc_open_documents(self):
        """The documents a time equation timed, else the orders the cost came through, else what the counting rules of the driver read."""
        self.ensure_one()
        self.check_access("read")
        # why sudo: the row is the user's to read; the run and the documents behind it only build the domain of the action
        row = self.sudo()
        model, ids = row._cmc_time_documents()
        if model is None:  # not a timed activity
            model, ids = "sale.order", row._cmc_order_documents()
            if not ids:
                model, ids = row._cmc_rule_documents()
        behind = bool(ids)
        if ids and self.env[model].has_access("read"):  # without the right the button is hidden
            # why: an empty list would show the sample rows of Odoo; only what the user reads is listed
            ids = self.env[model].with_context(active_test=False).search([("id", "in", ids)]).ids
        if not ids and behind:
            raise UserError(self.env._("The documents behind this activity are not among those you can read."))
        if not ids:
            raise UserError(self.env._("No document behind this activity: its quantity was not counted from the documents."))
        return {
            "type": "ir.actions.act_window", "name": self.env._("Documents"), "res_model": model, "view_mode": "list,form",
            "domain": [("id", "in", ids)], "context": {"create": False},
        }

    def _cmc_time_documents(self):
        """(model, ids) of the documents timed for this customer; model None when no equation times the activity.
        Documents of several types are listed by their costs per document, each with its own button."""
        abc = self.run_id.abc_run_id
        if "time_cost_ids" not in abc._fields:
            return None, []
        timed = abc.time_cost_ids.filtered(lambda cost: cost.activity_id == self.activity_id)
        if not timed:
            return None, []
        mine = timed.filtered(lambda cost: cost.cost_object_id.res_model in ("res.partner", "sale.order") and self._cmc_commercial_of(
            self.env[cost.cost_object_id.res_model].browse(cost.cost_object_id.res_id)) == self.partner_id)
        names = set(mine.mapped("document_model"))
        if len(names) > 1:
            return "cmc.abc.time.cost", mine.ids
        return (names.pop(), mine.mapped("document_id")) if names else ("cmc.abc.time.cost", [])

    def _cmc_commercial_of(self, record):
        if record._name == "sale.order":
            record = record.partner_id
        return record.commercial_partner_id if record._name == "res.partner" else self.env["res.partner"]

    def _cmc_order_documents(self):
        flows = self.env["cmc.abc.flow"].search([
            ("run_id", "=", self.run_id.abc_run_id.id), ("source_activity_id", "=", self.activity_id.id),
            ("target_object_id.res_model", "=", "sale.order"),
        ])
        if not flows:
            return []
        orders = self.env["sale.order"].browse(flows.target_object_id.mapped("res_id")).exists()
        return orders.filtered(lambda order: self._cmc_commercial_of(order) == self.partner_id).ids

    def _cmc_rule_documents(self):
        abc = self.run_id.abc_run_id
        for rule in self.activity_id.driver_id.count_rule_ids:
            start = abc.date_from.replace(month=1, day=1) if rule.date_window == "year" else abc.date_from
            documents = rule._cmc_documents(start, abc.date_to, self.company_id)
            fixed = rule.cost_object_id
            if fixed:
                if not (fixed.res_model == "res.partner" and fixed.res_id == self.partner_id.id):
                    continue
            else:
                documents = documents.filtered(lambda document: any(
                    self._cmc_commercial_of(record) == self.partner_id for record in rule._cmc_path_records(document, rule.object_path)))
            if documents:
                return rule.document_model, documents.ids
        return False, []


class CmcProfitSegment(models.Model):
    _name = "cmc.profit.segment"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Segment Profitability"
    _order = "id"
    _rec_name = "segment_value_id"

    segment_value_id = fields.Many2one("cmc.attribute.value", string="Segment")
    revenue = fields.Monetary()
    served_margin = fields.Monetary(string="Customer Margin")
    segment_cost = fields.Monetary()
    capacity_cost = fields.Monetary(string="Peak Capacity Held")
    segment_margin = fields.Monetary()

    def action_cmc_open_bill(self):
        self.ensure_one()
        return self._cmc_open_bill(self._cmc_value_objects(self.segment_value_id))


class CmcProfitOrder(models.Model):
    _name = "cmc.profit.order"
    _inherit = ["cmc.profit.result", "cmc.reference.row.mixin"]
    _description = "Order Profitability"
    _order = "order_profit, id"
    _rec_name = "cost_object_id"

    cost_object_id = fields.Many2one("cmc.cost.object", string="Order", index=True)
    partner_id = fields.Many2one("res.partner", string="Customer", index=True)
    date = fields.Date()
    revenue = fields.Monetary()
    product_cost = fields.Monetary()
    product_margin = fields.Monetary()
    activity_cost = fields.Monetary()
    order_profit = fields.Monetary()

    def action_cmc_open_bill(self):
        self.ensure_one()
        return self._cmc_open_bill(self.cost_object_id)


class CmcProfitFullService(models.Model):
    _name = "cmc.profit.full.service"
    _inherit = ["cmc.profit.result"]
    _description = "Full Service Cost of an Activity"
    _order = "id"
    _rec_name = "activity_id"

    activity_id = fields.Many2one("cmc.abc.activity", index=True)
    abc_cost = fields.Monetary(string="ABC Cost")
    unused_cost = fields.Monetary(string="Unused Capacity")
    sga_cost = fields.Monetary(string="SG&A")
    full_service_cost = fields.Monetary()


class CmcProfitCheck(models.Model):
    _name = "cmc.profit.check"
    _inherit = ["cmc.profit.result"]
    _description = "Profitability Run Check"
    _order = "id"
    _rec_name = "label"

    code = fields.Char(required=True)
    label = fields.Char()
    expected = fields.Monetary()
    actual = fields.Monetary()
    difference = fields.Monetary()
    status = fields.Selection([("ok", "OK"), ("warning", "Warning"), ("error", "Error")])
