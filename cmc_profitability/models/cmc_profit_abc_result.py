"""Rows the ABC statement adds (FS-0408): activities behind a customer, segments, orders, full service cost, checks."""
from odoo import fields, models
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
    rate = fields.Float(digits=(16, 4), aggregator="avg")
    amount = fields.Monetary()
    process_unit_cost = fields.Float(string="Process Cost per Unit", digits=(16, 6), aggregator="avg")
    process_unit_cost_company = fields.Float(string="Company Cost per Unit", digits=(16, 6), aggregator="avg")

    def action_cmc_open_documents(self):
        """The orders the cost came through, else the documents the counting rules of the driver read for this customer."""
        self.ensure_one()
        self.check_access("read")
        # why sudo: the row is the user's to read; the run and the documents behind it only build the domain of the action
        row = self.sudo()
        model, ids = "sale.order", row._cmc_order_documents()
        if not ids:
            model, ids = row._cmc_rule_documents()
        if not ids:
            raise UserError(self.env._("No document behind this activity: its quantity was not counted from the documents."))
        return {
            "type": "ir.actions.act_window", "name": self.env._("Documents"), "res_model": model, "view_mode": "list,form",
            "domain": [("id", "in", ids)],
        }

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
    _inherit = ["cmc.profit.result"]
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
    _inherit = ["cmc.profit.result"]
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
