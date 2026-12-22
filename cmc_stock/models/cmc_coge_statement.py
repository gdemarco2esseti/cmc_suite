from odoo import api, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcCogeStatement(models.TransientModel):
    _inherit = "cmc.coge.statement"

    @api.model
    def _cmc_statement_contributions(self, company, date_from, date_to):
        # why the source and not the move: a core estimate of a move not done is not a consumption yet
        consumptions = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to)
            & Domain("cmc_stock_source", "!=", False) & Domain("general_account_id", "=", False)
        )
        # why sudo: aggregate of the consumption lines, read inside the gate of the statement
        ((total,),) = self.env["account.analytic.line"].sudo()._read_group(consumptions, [], ["amount:sum"])
        return [
            *super()._cmc_statement_contributions(company, date_from, date_to),
            {
                "code": "H", "sequence": 80, "name": self.env._("Consumptions from operational sources"),
                "amount": company.currency_id.round(-(total or 0.0)), "res_model": "account.analytic.line", "domain": consumptions,
            },
        ]
