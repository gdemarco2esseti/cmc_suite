from datetime import date, timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain


class AccountAccount(models.Model):
    _inherit = "account.account"

    # facade (DL-033): the mapping valid today for the company in use; account.account is company-shared in v19,
    # the dated mapping per company lives in cmc.account.mapping
    cmc_cost_element_id = fields.Many2one(
        "cmc.cost.element",
        string="Cost Element (nature)",
        compute="_compute_cmc_cost_element_id",
        groups="cmc_base.group_cmc_user",
        inverse="_inverse_cmc_cost_element_id",
        help="Nature of the cost of this account, from the account mapping valid today for the company in use.",
    )

    @api.depends_context("company")
    def _compute_cmc_cost_element_id(self):
        # why sudo: the account form is read by accountants who have no right on the CdG configuration
        mappings = self.env["cmc.account.mapping"].sudo()._cmc_mappings_for(self.env.company, self)
        today = fields.Date.context_today(self)
        for account in self:
            mapping = self.env["cmc.account.mapping"]._cmc_pick(mappings.get(account.id, ()), today)
            account.cmc_cost_element_id = mapping.element_id if mapping.outcome == "mapped" else False

    def _inverse_cmc_cost_element_id(self):
        # DL-057 W1: the field group already refuses the others; the check stays for the writes that skip the ORM guard
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only the Controlling users can map an account."))
        # why sudo: the account form is written by accounting administrators; the mapping guards (periods,
        # overlap) apply to the record all the same
        Mapping = self.env["cmc.account.mapping"].sudo()
        company = self.env.company
        today = fields.Date.context_today(self)
        open_from = Mapping._cmc_open_from(company)
        open_mappings = Mapping.search(
            Domain("company_id", "=", company.id) & Domain("account_id", "in", self.ids) & Domain("date_to", "=", False)
        ).grouped("account_id")
        to_create = []
        for account in self:
            current = open_mappings.get(account, Mapping)[:1]
            if current.outcome == "excluded":
                # an exclusion is changed from the mapping (approval and dates), never from the account
                raise UserError(self.env._("The account %s is excluded: change its exclusion from the account mapping.", account.display_name))
            element = account.cmc_cost_element_id
            if current and current.outcome == "mapped" and current.element_id == element:
                continue
            # a change closes the open mapping the day before the new one starts (DL-049)
            start = max(open_from or today, today) if current else (open_from or date(2000, 1, 1))
            if current and current.date_from >= start:
                # it never applied before today: rewrite it, or drop it when the nature is cleared
                if element:
                    current.write({"outcome": "mapped", "element_id": element.id, "exclusion_reason": False})
                else:
                    current.unlink()
                continue
            if current:
                current.date_to = start - timedelta(days=1)
            if element:
                to_create.append({
                    "company_id": company.id, "account_id": account.id, "outcome": "mapped", "element_id": element.id,
                    "date_from": start,
                })
        Mapping.create(to_create)
