from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# why an object(): it cannot travel over RPC, so only action_approve can write the state of an approved rate
APPROVE_STATE = object()


class CmcLabourRate(models.Model):
    _name = "cmc.labour.rate"
    _inherit = ["cmc.month.mixin"]
    _description = "Center Labour Rate"
    _order = "date desc, center_id"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", required=True, index=True, check_company=True)
    personnel_cost = fields.Monetary(help="Personnel cost of the center in the month.")
    practical_hours = fields.Float(help="Practical capacity of the center in the month, in hours.")
    hourly_rate = fields.Float(compute="_compute_hourly_rate", store=True, digits=(16, 4))
    state = fields.Selection([("proposed", "Proposed"), ("approved", "Approved")], default="proposed", required=True, readonly=True, copy=False)

    _center_month_uniq = models.UniqueIndex(
        "(company_id, center_id, date)", "A center has one labour rate per month."
    )

    @api.depends("personnel_cost", "practical_hours")
    def _compute_hourly_rate(self):
        for rate in self:
            rate.hourly_rate = rate.personnel_cost / rate.practical_hours if rate.practical_hours else 0.0

    @api.constrains("practical_hours")
    def _check_practical_hours(self):
        if any(rate.practical_hours <= 0 for rate in self):
            raise ValidationError(self.env._("The practical hours of a labour rate must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        # why: separation of duties (AD-134), only action_approve (Controller) approves; create(state="approved") is refused, not downgraded
        if not self.env.su and any(vals.get("state", "proposed") != "proposed" for vals in vals_list):
            raise UserError(self.env._("A labour rate is created as proposed: only the Controller approves it."))
        return super().create(vals_list)

    def write(self, vals):
        # why: the readonly flag only binds the UI; without this an Analyst approves his own rate through write()
        if "state" in vals and not self.env.su and self.env.context.get("cmc_labour_rate_state") is not APPROVE_STATE:
            raise AccessError(self.env._("Only the Controller approves a labour rate."))
        if self.env.context.get("cmc_labour_rate_state") is not APPROVE_STATE and self.filtered(lambda r: r.state == "approved"):
            raise UserError(self.env._("An approved labour rate is locked: the transfers read it."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda r: r.state == "approved"):
            raise UserError(self.env._("An approved labour rate is locked: the transfers read it."))
        return super().unlink()

    def action_approve(self):
        if not (self.env.su or self.env.user.has_group("cmc_base.group_cmc_manager")):
            raise AccessError(self.env._("Only the Controller approves a labour rate."))
        self.with_context(cmc_labour_rate_state=APPROVE_STATE).write({"state": "approved"})
        return True
