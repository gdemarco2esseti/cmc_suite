from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

GROUPS = "cmc_full_costing_sale.group_cmc_offer_outcome,cmc_base.group_cmc_direction"
WORST = ("red", "yellow", "green")
OUTCOME_FIELDS = {"cmc_offer_outcome", "cmc_offer_message"}


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cmc_offer_check_ids = fields.One2many("cmc.offer.check", "sale_order_id", string="Offer Checks", groups="cmc_base.group_cmc_direction", copy=False)
    cmc_offer_outcome = fields.Selection(
        [("green", "Green"), ("yellow", "Yellow"), ("red", "Red")], string="Cost Check", readonly=True, copy=False, groups=GROUPS)
    cmc_offer_message = fields.Text(string="Cost Check Message", readonly=True, copy=False, groups=GROUPS)

    def _cmc_refuse_outcome(self, names):
        if not self.env.su and OUTCOME_FIELDS & set(names):
            raise AccessError(self.env._("The outcome of an offer check is written by the check only."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_refuse_outcome({
            *(name for vals in vals_list for name in vals), *(key.removeprefix("default_") for key in self.env.context if key.startswith("default_"))})
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_refuse_outcome(vals)
        result = super().write(vals)
        if {"currency_id", "pricelist_id", "company_id"} & vals.keys():
            self._cmc_forget_outcome()
        return result

    def _cmc_forget_outcome(self):
        """An outcome holds for the quantities and prices it was read on."""
        # why sudo: the outcome is hidden from the salespeople without the profile, their change makes it old all the same
        # once confirmed, the outcome stays as the record of what was known: a down payment adds lines too
        orders = self.sudo().filtered(lambda order: order.cmc_offer_outcome and order.state in ("draft", "sent"))
        if orders:
            orders.write(dict.fromkeys(OUTCOME_FIELDS, False))

    def action_cmc_check_offer(self):
        """Check every product line. The analysis stays with management control: the order keeps the outcome and a message with no cost in it."""
        self.ensure_one()
        if not any(self.env.user.has_group(group) for group in GROUPS.split(",")):
            raise AccessError(self.env._("You are not allowed to check the cost of an offer."))
        self.check_access("write")
        if self.state not in ("draft", "sent"):
            raise UserError(self.env._("Only a quotation can be checked."))
        lines = self.order_line.filtered(lambda line: not line.display_type and line.product_id.type == "consu" and line.product_uom_qty > 0)
        if not lines:
            raise UserError(self.env._("The quotation has no product to check."))
        # why sudo: a salesperson sees the outcome and never the costs it comes from
        order = self.sudo()
        order.cmc_offer_check_ids.unlink()
        date = order.date_order or fields.Datetime.now()
        vals_list = []
        for line in lines:
            quantity = line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id, round=False)
            amount = order.currency_id._convert(line.price_subtotal, order.company_id.currency_id, order.company_id, date, round=False)
            vals_list.append({
                "sale_order_id": order.id, "company_id": order.company_id.id, "product_id": line.product_id.id, "quantity": quantity, "price": max(amount / quantity, 0.0)})
        checks = self.env["cmc.offer.check"].sudo().with_company(order.company_id).create(vals_list)
        checks.action_check()
        messages = [
            "%s: %s" % (check.product_id.display_name, check.outcome_message) if len(checks) > 1 else check.outcome_message for check in checks]
        order.write({"cmc_offer_outcome": min(checks.mapped("outcome"), key=WORST.index), "cmc_offer_message": "\n".join(messages)})
        return True

    def action_cmc_open_checks(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Offer Check"), "res_model": "cmc.offer.check", "view_mode": "list,form",
            "domain": [("sale_order_id", "=", self.id)],
        }


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.order_id._cmc_forget_outcome()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if {"product_id", "product_uom_qty", "product_uom_id", "price_unit", "discount", "tax_ids"} & vals.keys():
            self.order_id._cmc_forget_outcome()
        return result

    def unlink(self):
        orders = self.order_id
        result = super().unlink()
        orders._cmc_forget_outcome()
        return result
