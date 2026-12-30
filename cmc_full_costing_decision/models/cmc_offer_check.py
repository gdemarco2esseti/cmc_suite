from odoo import models
from odoo.exceptions import UserError

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE


class CmcOfferCheck(models.Model):
    _inherit = "cmc.offer.check"

    def _cmc_tightest_center(self):
        """(practical capacity, committed volume) in units of the product, on the center with the least room; zeros without capacity rows."""
        use = {(line.center_id, line.driver_id): line.base_quantity for line in self.result_id.sheet_line_ids if line.kind == "center"}
        rows = []
        for row in self.capacity_ids:
            per_unit = use.get((row.center_id, row.driver_id))
            if per_unit:
                # the other lines of the quotation ask for the same hours: they are committed as well
                committed = row.practical - row.free + row.required - per_unit * self.quantity
                rows.append((row.practical / per_unit, committed / per_unit))
        return min(rows, key=lambda pair: pair[0] - pair[1], default=(0.0, 0.0))

    def action_cmc_open_special_order(self):
        """FS-0211 §8.3: the special order analysis with product, quantity and price of the check."""
        self.ensure_one()
        if not self.outcome:
            raise UserError(self.env._("Check the offer first."))
        costs = {level.level: level.unit_cost for level in self.level_ids}
        capacity, committed = self._cmc_tightest_center()
        # why a soft test: the quotation is known only where cmc_full_costing_sale is installed
        order = self.sale_order_id if "sale_order_id" in self._fields else False
        decision = self.env["cmc.decision"].create({
            "product_id": self.product_id.id, "cost_sheet_run_id": self.result_id.sudo().run_id.id,  # why sudo: see action_check
            # why sudo: the analyst needs no sales right to know whom the order is for
            "partner_id": order.sudo().partner_id.id if order else False,
            "name": self.env._("Special order: %s", self.display_name), "company_id": self.company_id.id, "decision_type": "special_order",
            "volume": self.quantity, "quote_price": self.price, "variable_unit": costs.get("variable", 0.0), "full_cost_unit": costs.get("full", 0.0),
            "capacity_qty": capacity, "committed_qty": committed,
        })
        # why: read for this product, not typed: they leave with it
        figures = ("variable_unit", "full_cost_unit", "capacity_qty", "committed_qty")
        decision.with_context(cmc_run_state=CMC_RUN_STATE).figure_origins = {fname: "offer_check" for fname in figures if decision[fname]}
        return {"type": "ir.actions.act_window", "res_model": decision._name, "res_id": decision.id, "view_mode": "form", "name": self.env._("Special Order")}
