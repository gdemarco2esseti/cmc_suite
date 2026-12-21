from odoo import api, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcCogeStatement(models.TransientModel):
    _inherit = "cmc.coge.statement"

    @api.model
    def _cmc_statement_contributions(self, company, date_from, date_to):
        legs = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to)
            & Domain("cmc_labour_transfer_id", "!=", False)
        )
        # why sudo: aggregate of the transfer legs, read inside the gate of the statement
        ((total,),) = self.env["account.analytic.line"].sudo()._read_group(legs, [], ["amount:sum"])
        return [
            *super()._cmc_statement_contributions(company, date_from, date_to),
            {
                "code": "L", "sequence": 120, "name": self.env._("Internal transfers (informative)"),
                "amount": company.currency_id.round(-(total or 0.0)), "res_model": "account.analytic.line", "domain": legs,
            },
        ]
