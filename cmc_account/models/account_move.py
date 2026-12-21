from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        # why sudo: the queue is CdG data; the accountant who resets the entry has no right on it. The items are born again by
        # the posting, like the analytic lines the core deletes here; a closed month keeps its item archived (DL-090)
        self.env["cmc.unclassified.item"].sudo().search([("move_id", "in", self.ids)])._cmc_retire()
        self.line_ids._cmc_release_open_home_months()
        return super().button_draft()
