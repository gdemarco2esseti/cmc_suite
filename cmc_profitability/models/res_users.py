from odoo import models
from odoo.fields import Domain


class ResUsers(models.Model):
    _inherit = "res.users"

    def _cmc_profit_perimeter_domain(self, keys):
        """Domain of a profitability row in the perimeter of the user; `keys` = {row field: field of cmc.responsibility.center}.
        What a responsibility center gives holds in its own company only."""
        # why sudo: the rules need his centers whatever he can read of them
        owned = self.env["cmc.responsibility.center"].sudo().search([("owner_id", "=", self.id), ("active", "=", True)])
        return list(Domain.OR(
            Domain("company_id", "=", company.id) & Domain.OR(Domain(field, "in", own[source].ids) for field, source in keys.items())
            for company, own in owned.grouped("company_id").items()
        ))
