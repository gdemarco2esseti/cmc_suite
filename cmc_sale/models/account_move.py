from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _cmc_revenue_team(self):
        """The sales team of the revenue: on a deferral entry, the one of the invoices it defers, when they agree."""
        self.ensure_one()
        if "deferred_original_move_ids" in self._fields and self.deferred_original_move_ids:
            teams = self.deferred_original_move_ids.team_id
            return teams if len(teams) == 1 else teams.browse()
        return self.team_id
