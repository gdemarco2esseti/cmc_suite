from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _cmc_revenue_salesperson(self):
        """The salesperson of the revenue: on a deferral entry, the one of the invoices it defers, when they agree."""
        self.ensure_one()
        if "deferred_original_move_ids" in self._fields and self.deferred_original_move_ids:
            users = self.deferred_original_move_ids.invoice_user_id
            return users if len(users) == 1 else users.browse()
        return self.invoice_user_id

    def button_draft(self):
        # why sudo: the queue is CdG data; the accountant who resets the entry has no right on it. The items are born again by
        # the posting, like the analytic lines the core deletes here; a closed month keeps its item archived (DL-090)
        self.env["cmc.unclassified.item"].sudo().search([("move_id", "in", self.ids)])._cmc_retire()
        self.line_ids._cmc_release_open_home_months()
        return super().button_draft()
