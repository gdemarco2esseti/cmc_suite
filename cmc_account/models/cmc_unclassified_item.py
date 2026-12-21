from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcUnclassifiedItem(models.Model):
    _name = "cmc.unclassified.item"
    _description = "Unclassified Journal Item"
    _order = "date, id"
    _check_company_auto = True

    move_line_id = fields.Many2one("account.move.line", required=True, ondelete="cascade", index=True)
    move_id = fields.Many2one("account.move", related="move_line_id.move_id", store=True, index=True)
    account_id = fields.Many2one("account.account", related="move_line_id.account_id", store=True, index=True)
    partner_id = fields.Many2one("res.partner", related="move_line_id.partner_id", store=True)
    company_id = fields.Many2one("res.company", related="move_line_id.company_id", store=True, index=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id")
    date = fields.Date(required=True, index=True, help="The date the cost counts in: the first open month when its own is closed.")
    amount = fields.Monetary(help="The share of the cost that has no destination, as a positive cost.")
    reason = fields.Selection(
        selection=[
            ("unmapped", "Account not mapped"),
            ("no_rule", "No rule"),
            ("closed_center", "Closed center"),
            ("asset_without_center", "Asset without center"),
            ("employee_without_center", "Employees without center"),
            ("no_employee_cost", "No employee cost"),
        ],
        required=True, index=True,
    )
    reason_detail = fields.Char()
    age = fields.Integer(compute="_compute_age", help="Days since the date of the item.")
    is_old = fields.Boolean(compute="_compute_age")
    user_id = fields.Many2one("res.users", string="Assigned to", index="btree_not_null")
    active = fields.Boolean(default=True, help="An item that is not needed any more, in a closed month, is archived: the photograph remembers it.")

    @api.depends("date", "company_id.cmc_queue_old_days")
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for item in self:
            item.age = (today - item.date).days if item.date else 0
            item.is_old = item.age > item.company_id.cmc_queue_old_days

    @api.model
    def _cmc_default_user(self, company, reason):
        return (company.cmc_queue_accountant_id if reason == "unmapped" else company.cmc_queue_analyst_id).id

    def _cmc_in_closed_month(self):
        """The items dated in a closed Actual month."""
        closed = self.env["cmc.control.period"]._cmc_closed_keys([(item.company_id.id, False, item.date) for item in self])
        return self.filtered(lambda item: (item.company_id.id, False, month_start(item.date)) in closed)

    def _cmc_retire(self):
        """DL-090: items that are not needed any more go: deleted in an open month, archived in a closed one (its photograph remembers
        them). Called with sudo by the engine."""
        archived = self._cmc_in_closed_month()
        archived.write({"active": False})
        (self - archived).unlink()

    def write(self, vals):
        # the queue is written by the engine (sudo) only; the user assigns
        if not self.env.su and set(vals) - {"user_id"}:
            raise UserError(self.env._("Only the assignee of a queue item can be changed."))
        return super().write(vals)
