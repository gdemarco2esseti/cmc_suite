from odoo import models
from odoo.exceptions import UserError


class CmcOfferCheck(models.Model):
    _inherit = "cmc.offer.check"

    def action_cmc_open_special_order(self):
        """FS-0211 §8.3: the special order analysis with product, quantity and price of the check."""
        self.ensure_one()
        if not self.outcome:
            raise UserError(self.env._("Check the offer first."))
        costs = {level.level: level.unit_cost for level in self.level_ids}
        # the tightest center says how many units still fit; without capacity rows the analyst types it
        free_units = [row.free / row.required * self.quantity for row in self.capacity_ids if row.required]
        decision = self.env["cmc.decision"].create({
            "name": self.env._("Special order: %s", self.display_name), "company_id": self.company_id.id, "decision_type": "special_order",
            "volume": self.quantity, "quote_price": self.price, "variable_unit": costs.get("variable", 0.0), "full_cost_unit": costs.get("full", 0.0),
            # only the free capacity is offered to the order: what is already committed is outside it
            "capacity_qty": min(free_units, default=0.0),
        })
        return {"type": "ir.actions.act_window", "res_model": decision._name, "res_id": decision.id, "view_mode": "form", "name": self.env._("Special Order")}
