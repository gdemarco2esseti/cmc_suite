from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain


class CmcCostElement(models.Model):
    _inherit = "cmc.cost.element"

    cmc_mapping_count = fields.Integer(string="Mapped Accounts", compute="_compute_cmc_mapping_count")

    @api.model
    def _cmc_mapping_counts(self, elements):
        today = fields.Date.context_today(self)
        # why sudo: the count says whether a nature can be archived, whoever asks (the mapping is CdG data)
        rows = self.env["cmc.account.mapping"].sudo()._read_group(
            Domain("element_id", "in", elements.ids) & Domain("state", "=", "confirmed") & Domain("date_from", "<=", today)
            & (Domain("date_to", "=", False) | Domain("date_to", ">=", today)),
            ["element_id"], ["__count"],
        )
        return {element.id: count for element, count in rows}

    def _compute_cmc_mapping_count(self):
        counts = self._cmc_mapping_counts(self)
        for element in self:
            element.cmc_mapping_count = counts.get(element.id, 0)

    def write(self, vals):
        if vals.get("active") is False:
            counts = self._cmc_mapping_counts(self)
            for element in self:
                if counts.get(element.id):
                    raise UserError(self.env._(
                        "The nature %(code)s has %(count)s valid mapped accounts: close the mappings before archiving it.",
                        code=element.code or element.name, count=counts[element.id],
                    ))
        return super().write(vals)
