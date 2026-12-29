from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class CmcStandardCostProposal(models.Model):
    """FS-0209: the management unit cost proposed as standard cost. The approval hands it to the core, which revalues the stock."""

    _name = "cmc.standard.cost.proposal"
    _inherit = ["mail.thread"]
    # read only for everyone, figures and state are written by the methods below: a reader may still comment
    _mail_post_access = "read"
    _description = "Standard Cost Proposal"
    _order = "id desc"
    _rec_name = "product_id"

    # why set null: resetting the valuation deletes its lines, the trace of an applied cost stays
    line_id = fields.Many2one("cmc.inventory.valuation.line", readonly=True, ondelete="set null", index=True)
    valuation_id = fields.Many2one("cmc.inventory.valuation", string="Inventory Valuation", readonly=True, ondelete="set null", index=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, readonly=True, ondelete="restrict", index=True)
    current_cost = fields.Float(string="Current Standard Cost", digits="Product Price", readonly=True)
    proposed_cost = fields.Float(string="Proposed Standard Cost", digits="Product Price", readonly=True)
    quantity = fields.Float(string="Quantity in Stock", digits="Product Unit", compute="_compute_revaluation", store=True)
    revaluation = fields.Monetary(string="Expected Revaluation", compute="_compute_revaluation", store=True)
    state = fields.Selection([("proposed", "Proposed"), ("done", "Applied"), ("refused", "Refused")], default="proposed", readonly=True, copy=False, tracking=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    approved_on = fields.Datetime(readonly=True, copy=False)
    product_value_id = fields.Many2one("product.value", string="Revaluation", readonly=True, copy=False, ondelete="set null")

    @api.depends("current_cost", "proposed_cost")
    def _compute_revaluation(self):
        for proposal in self:
            proposal.quantity, proposal.revaluation = proposal._cmc_revaluation()

    def _cmc_revaluation(self):
        # today's quantity, the one the core revalues
        product = self._cmc_product().with_context(allowed_company_ids=self.company_id.ids)
        return product.qty_available, self.currency_id.round(product.qty_available * (self.proposed_cost - self.current_cost))

    def _cmc_product(self):
        # why sudo: the cost and the stock of the product in the run company, for who has no right on them
        return self.product_id.sudo().with_company(self.company_id)

    def _cmc_check_controller(self):
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager decides on the standard cost."))
        self.check_access("read")
        self.lock_for_update()
        if self.filtered(lambda proposal: proposal.state != "proposed"):
            raise UserError(self.env._("This proposal was already decided."))

    def action_approve(self):
        self._cmc_check_controller()
        for proposal in self:
            run = proposal.valuation_id.costing_run_id
            if not run.cmc_confirmed:
                raise UserError(self.env._("Confirm the full costing run of %s first.", run._cmc_period_text()))
            product = proposal._cmc_product()
            if product.cost_method != "standard" or product.currency_id.compare_amounts(product.standard_price, proposal.current_cost):
                raise UserError(self.env._("The cost of %s in Odoo changed after the proposal: refuse it and propose again.", product.display_name))
            quantity, revaluation = proposal._cmc_revaluation()
            # the core revalues the stock and books what the valuation of the category asks for: no entry of our own
            product.standard_price = proposal.proposed_cost
            value = self.env["product.value"].sudo().search([  # why sudo: a link to the core record just made, not an access to stock
                ("product_id", "=", product.id), ("company_id", "=", proposal.company_id.id), ("move_id", "=", False), ("lot_id", "=", False)], order="id desc", limit=1)
            # why sudo: the state follows this method only
            proposal.sudo().write({
                "state": "done", "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now(), "product_value_id": value.id, "quantity": quantity,
                "revaluation": revaluation,
            })

    def action_refuse(self):
        self._cmc_check_controller()
        # why sudo: the state follows this method only
        self.sudo().write({"state": "refused", "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now()})
