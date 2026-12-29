"""FS-0308: dropping a customer or a channel, with the figures of the layered profitability (FS-0312)."""

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.cmc_direct_costing.models.cmc_decision_proposal import CmcDecision as ProposalDecision

# dimensions a profitability run has lines for, and the model of their objects
PROFIT_DIMENSIONS = {"customer": "res.partner", "channel": "cmc.attribute.value"}


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    _cmc_input_fields = (*ProposalDecision._cmc_input_fields, "profit_run_id")

    # the same type drops customers and channels from here: the label says so
    decision_type = fields.Selection(selection_add=[("drop_line", "Eliminate Product, Customer or Channel")])

    profit_run_id = fields.Many2one(
        "cmc.profit.run", string="Profitability Run", check_company=True, index="btree_not_null", domain="[('state', '=', 'done')]",
    )

    @api.depends("profit_run_id")
    def _compute_drop_model(self):
        profit = self.filtered("profit_run_id")
        super(CmcDecision, self - profit)._compute_drop_model()
        for decision in profit:
            decision.drop_model = PROFIT_DIMENSIONS.get(decision.drop_dimension, False)

    @api.constrains("margin_run_id", "profit_run_id")
    def _check_one_source(self):
        if any(decision.margin_run_id and decision.profit_run_id for decision in self):
            raise ValidationError(self.env._(
                "A decision reads its figures from one source: remove the direct costing run or the profitability run.",
            ))

    def _cmc_source_run(self):
        if self.decision_type == "drop_line" and self.profit_run_id:
            return self.profit_run_id
        return super()._cmc_source_run()

    def _cmc_drop_figures(self):
        self.ensure_one()
        run = self.profit_run_id
        if not run:
            return super()._cmc_drop_figures()
        model = PROFIT_DIMENSIONS.get(self.drop_dimension)
        if not model:
            raise UserError(self.env._("A profitability run gives the figures of customers and channels only."))
        if set(self.drop_object_ids.mapped("res_model")) - {model}:
            raise UserError(self.env._("The objects to drop do not belong to the chosen dimension."))
        run.check_access("read")
        ids = self.drop_object_ids.mapped("res_id")
        by_channel = self.drop_dimension == "channel"
        key = "channel_value_id" if by_channel else "partner_id"
        objects = {}
        for record, rows in run.customer_ids.filtered(lambda row: row[key].id in ids).grouped(key).items():
            # off-invoice adjustments go with the revenue: the 1st margin of the run
            revenue = sum(rows.mapped("revenue")) + sum(rows.mapped("off_invoice_amount"))
            objects[record.id] = {"revenue": revenue, "variable": -sum(rows.mapped("variable_cost")), "fixed": []}
        if by_channel:
            for row in run.channel_ids.filtered(lambda row: row.channel_value_id.id in ids):
                values = objects.setdefault(row.channel_value_id.id, {"revenue": 0.0, "variable": 0.0, "fixed": []})
                values["fixed"].append({"key": "specific", "name": self.env._("Specific channel costs"), "amount": -row.channel_cost})
        else:
            distribution, service = self.env._("Distribution costs"), self.env._("Customer service costs")
            layers = (("distribution", "distribution_cost", distribution), ("service", "service_cost", service))
            for row in run.customer_ids.filtered(lambda row: row.partner_id.id in ids):
                objects[row.partner_id.id]["fixed"] = [
                    {"key": source_key, "name": name, "amount": -row[fname]} for source_key, fname, name in layers
                ]
        return {"company": {"cm1": run.contribution_total, "result": run.operating_profit}, "objects": objects}

    def _cmc_drop_cautions(self):
        partners = self.env["res.partner"].browse(
            self.drop_object_ids.filtered(lambda obj: obj.res_model == "res.partner").mapped("res_id"))
        labels = dict(partners._fields["cmc_caution_label"]._description_selection(self.env))
        return super()._cmc_drop_cautions() + [
            {"name": partner.display_name, "label": labels[partner.cmc_caution_label].lower()}
            for partner in partners if partner.cmc_caution_label not in (False, "none")
        ]


class CmcProfitRun(models.Model):
    _inherit = "cmc.profit.run"

    def _cmc_evaluate_drop(self, dimension, records):
        """A decision to drop the objects of the lines, already proposed."""
        Decision = self.env["cmc.decision"]
        Decision.check_access("create")
        self.ensure_one()
        self.check_access("read")
        if not records:
            raise UserError(self.env._("Choose the objects to drop."))
        decision = Decision.create({
            "name": self.env._("Elimination - %s", self.name), "decision_type": "drop_line", "company_id": self.company_id.id,
            "profit_run_id": self.id, "drop_dimension": dimension,
            "drop_object_ids": [Command.create({"res_model": records._name, "res_id": record.id}) for record in records],
        })
        decision.action_propose_entries()
        return {"type": "ir.actions.act_window", "res_model": Decision._name, "res_id": decision.id, "view_mode": "form", "views": [(False, "form")]}


class CmcProfitCustomer(models.Model):
    _inherit = "cmc.profit.customer"

    def action_cmc_evaluate_drop(self):
        return self.run_id._cmc_evaluate_drop("customer", self.partner_id)


class CmcProfitChannel(models.Model):
    _inherit = "cmc.profit.channel"

    def action_cmc_evaluate_drop(self):
        return self.run_id._cmc_evaluate_drop("channel", self.channel_value_id)
