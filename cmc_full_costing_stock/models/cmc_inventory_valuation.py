from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.cmc_base.models.cmc_utils import company_bounds

PRECISE = (16, 6)


class CmcInventoryValuation(models.Model):
    _inherit = "cmc.inventory.valuation"

    # proposals are made and decided after the computation
    _cmc_editable_when_done = ("proposal_ids",)

    proposal_ids = fields.One2many("cmc.standard.cost.proposal", "valuation_id", string="Standard Cost Proposals", readonly=True, copy=False)
    odoo_value = fields.Monetary(string="Odoo Value", compute="_compute_odoo_value")

    @api.depends("line_ids.odoo_value")
    def _compute_odoo_value(self):
        for run in self:
            run.odoo_value = sum(run.line_ids.mapped("odoo_value"))

    def _cmc_valuation_lines(self, previous, warnings):
        """Next to the management figures, what Odoo says at the same date: frozen, as the rest of the run."""
        vals_list = super()._cmc_valuation_lines(previous, warnings)
        # why an instant: Odoo ends a plain date at midnight UTC, not at that of the company (DL-547)
        _start, stop = company_bounds(self.company_id, self.date_to, self.date_to)
        # why sudo: an analyst has no right on stock; the quantities and values of the run company only
        products = self.env["product.product"].sudo().with_company(self.company_id).with_context(
            allowed_company_ids=self.company_id.ids, to_date=stop - timedelta(microseconds=1)).browse([vals["product_id"] for vals in vals_list])
        for vals, product in zip(vals_list, products, strict=True):
            quantity, value = product.qty_available, product.total_value
            unit = value / quantity if quantity else product.standard_price
            difference = vals["unit_cost"] - unit
            vals.update({
                "odoo_quantity": quantity, "odoo_unit_cost": unit, "odoo_value": value, "difference_value": self.currency_id.round(vals["value"] - value),
                "difference_unit": difference if vals["unit_cost"] else 0.0, "difference_percent": difference / unit * 100 if unit and vals["unit_cost"] else 0.0,
            })
        return vals_list

    def action_propose_standard_costs(self):
        """The products at standard cost whose difference is above the threshold; the others keep the comparison only."""
        self.ensure_one()
        threshold = self.company_id.cmc_standard_cost_threshold
        lines = self.line_ids.filtered(
            lambda line: abs(line.difference_percent) > threshold and line._cmc_product().cost_method == "standard"
            and not line.proposal_ids.filtered(lambda proposal: proposal.state in ("proposed", "done")))
        if not lines:
            raise UserError(self.env._("No product at standard cost differs by more than %g%%, or its update is already proposed.", threshold))
        refused = [reason for reason in lines.mapped(lambda line: line._cmc_origin_refusal()) if reason]
        good = lines.filtered(lambda line: not line._cmc_origin_refusal())
        if not good:
            raise UserError("\n".join(refused))
        good._cmc_propose()
        action = self.action_open_proposals()
        if not refused:
            return action
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"type": "warning", "sticky": True, "title": self.env._("Products not proposed"), "message": "\n".join(refused), "next": action},
        }

    def action_reset_to_draft(self):
        # why sudo: an open proposal rests on figures the reset deletes; the decided ones stay
        self.sudo().proposal_ids.filtered(lambda proposal: proposal.state == "proposed").unlink()
        return super().action_reset_to_draft()

    def action_open_proposals(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Standard Cost Proposals"), "res_model": "cmc.standard.cost.proposal", "view_mode": "list,form",
            "domain": [("valuation_id", "=", self.id)],
        }


class CmcInventoryValuationLine(models.Model):
    _inherit = "cmc.inventory.valuation.line"

    odoo_quantity = fields.Float(string="Odoo Quantity", digits="Product Unit")
    odoo_unit_cost = fields.Float(string="Odoo Unit Cost", digits=PRECISE, aggregator=None)
    odoo_value = fields.Monetary(string="Odoo Value")
    difference_unit = fields.Float(string="Difference per Unit", digits=PRECISE, aggregator=None)
    difference_value = fields.Monetary(string="Difference")
    difference_percent = fields.Float(string="Difference %", digits=(16, 2), aggregator=None)
    proposal_ids = fields.One2many("cmc.standard.cost.proposal", "line_id")

    def _cmc_product(self):
        # why sudo: the cost method and the cost of the product in the run company, for who has no right on stock
        return self.product_id.sudo().with_company(self.company_id)

    def _cmc_origin_refusal(self):
        """Why the unit cost of the line cannot become a standard cost, or False."""
        self.ensure_one()
        result = self.result_id.sudo()  # why sudo: engine figures of the run company
        name = self.product_id.display_name
        if not result.produced_qty:
            return self.env._("%s was not produced in the period: its cost comes from an earlier one.", name)
        if result.prime_cost_origin != "actual":
            return self.env._(
                "The prime cost of %s is its standard cost, not the costs booked: updating the standard with it would add the center costs again every month.", name)
        return False

    def _cmc_propose(self):
        if not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only an analyst proposes a standard cost."))
        vals_list = []
        for line in self:
            product = line._cmc_product()
            if product.cost_method != "standard":
                raise UserError(self.env._(
                    "%(product)s is valued in Odoo at %(method)s: the update of the standard cost does not apply.", product=product.display_name,
                    method=dict(product.categ_id._fields["property_cost_method"]._description_selection(self.env))[product.cost_method],
                ))
            if not line.unit_cost:
                raise UserError(self.env._("%s has no management unit cost in this period.", product.display_name))
            refusal = line._cmc_origin_refusal()
            if refusal:
                raise UserError(refusal)
            vals_list.append({
                "line_id": line.id, "valuation_id": line.valuation_id.id, "company_id": line.company_id.id, "product_id": product.id, "current_cost": product.standard_price, "proposed_cost": line.currency_id.round(line.unit_cost),
            })
        # why sudo: the figures of a proposal come from the valuation only, nobody types them
        return self.env["cmc.standard.cost.proposal"].sudo().create(vals_list).sudo(self.env.su)

    def action_propose_standard_cost(self):
        self.ensure_one()
        proposal = self._cmc_propose()
        return {"type": "ir.actions.act_window", "res_model": proposal._name, "res_id": proposal.id, "view_mode": "form", "name": self.env._("Standard Cost Proposal")}
