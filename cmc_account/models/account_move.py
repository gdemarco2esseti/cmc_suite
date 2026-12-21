from collections import defaultdict

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        # why sudo: the queue is CdG data; the accountant who resets the entry has no right on it. The items are born
        # again by the posting, like the analytic lines the core deletes here
        Item = self.env["cmc.unclassified.item"].sudo()
        open_items, frozen = Item.search([("move_id", "in", self.ids)])._cmc_split_frozen()
        open_items.unlink()
        # DL-058: a closed month keeps its items; the reversal of each goes to the first open month, with its sign
        Period = self.env["cmc.control.period"]
        reversals = defaultdict(lambda: [0.0, False])
        for item in frozen:
            total = reversals[item.move_line_id, item.reason, item.reason_detail or False]
            total[0] += item.amount
            total[1] = max(item.date, total[1] or item.date)
        # DL-083: the reversal lives in the effective month of the line, never before it
        months = frozen.move_line_id._cmc_effective_months()
        Item.create([
            {
                "move_line_id": ml.id, "reason": reason, "reason_detail": detail, "amount": -amount,
                "date": max(Period._cmc_first_open_date(ml.company_id, day), months[ml.id][0]), "user_id": Item._cmc_default_user(ml.company_id, reason),
            }
            for (ml, reason, detail), (amount, day) in reversals.items() if amount
        ])
        self.line_ids._cmc_release_open_home_months()
        return super().button_draft()
