from odoo import fields, models
from odoo.exceptions import AccessError, UserError


class CmcWorkcenterRate(models.Model):
    """FS-0206: the rate of a pool proposed as the hourly cost of a work center. Nothing changes until a controller approves."""

    _name = "cmc.workcenter.rate"
    _description = "Hourly Cost Proposal"
    _inherit = ["mail.thread"]
    # read only for everyone, figures and state are written by the methods below: a reader may still comment
    _mail_post_access = "read"
    _order = "id desc"
    _rec_name = "workcenter_id"
    _check_company_auto = True

    pool_id = fields.Many2one("cmc.cost.pool", required=True, readonly=True, ondelete="restrict")
    company_id = fields.Many2one(related="pool_id.company_id", store=True, index=True)
    workcenter_id = fields.Many2one("mrp.workcenter", required=True, readonly=True, ondelete="cascade", check_company=True)
    capacity_id = fields.Many2one("cmc.costing.capacity", string="Rate", readonly=True, ondelete="set null")
    current_cost = fields.Float(string="Current Hourly Cost", readonly=True)
    proposed_cost = fields.Float(string="Proposed Hourly Cost", readonly=True)
    state = fields.Selection([("proposed", "Proposed"), ("done", "Applied"), ("refused", "Refused")], default="proposed", readonly=True, copy=False, tracking=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    approved_on = fields.Datetime(readonly=True, copy=False)

    def _cmc_check_controller(self):
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves the hourly cost of a work center."))
        self.check_access("read")
        self.lock_for_update()
        if self.filtered(lambda proposal: proposal.state != "proposed"):
            raise UserError(self.env._("This proposal was already decided."))

    def action_approve(self):
        self._cmc_check_controller()
        for proposal in self:
            # why sudo: the approval is the right to change this one figure, a controller has none on manufacturing
            proposal.workcenter_id.sudo().costs_hour = proposal.proposed_cost
        # why sudo: the state follows this method only
        self.sudo().write({"state": "done", "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now()})

    def action_refuse(self):
        self._cmc_check_controller()
        # why sudo: the state follows this method only
        self.sudo().write({"state": "refused", "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now()})
