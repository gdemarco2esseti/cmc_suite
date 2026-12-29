from collections import defaultdict

from odoo import api, models
from odoo.fields import Domain
from odoo.tools import split_every

from odoo.addons.cmc_account.models.account_move_line import REVENUE_TYPES
from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.model
    def _cmc_revenue_dim_readers(self):
        return {**super()._cmc_revenue_dim_readers(), "cmc_team_id": lambda item, partner: item.move_id._cmc_revenue_team()}

    @api.model
    def _cmc_fill_revenue_team(self, batch=1000):
        """The sales team on the revenue lines that have none, closed months included: descriptive data, nothing else changes.
        Read from the invoice and not from what the other lines hold: they were posted before the team was recorded."""
        # why sudo + CMC_AUTO: system fill of descriptive data, also on closed months, without opening them
        Analytic = self.env["account.analytic.line"].sudo().with_context(cmc_auto_classify=CMC_AUTO, skip_analytic_sync=True)
        ids = Analytic.search(
            Domain("move_line_id", "!=", False) & Domain("general_account_id.account_type", "in", REVENUE_TYPES)
            & Domain("cmc_team_id", "=", False),
            order="move_line_id, id",
        ).ids
        for lines in split_every(batch, ids, Analytic.browse):
            sources = lines.move_line_id._cmc_revenue_sources()
            teams = defaultdict(list)
            for line in lines:
                team = sources[line.move_line_id.id].move_id._cmc_revenue_team()
                if team:
                    teams[team.id].append(line.id)
            for team_id, line_ids in teams.items():
                Analytic.browse(line_ids).write({"cmc_team_id": team_id})
            # the cache of a batch is not carried into the next one
            self.env.flush_all()
            self.env.invalidate_all()
