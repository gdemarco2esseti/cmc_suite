from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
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

    @api.model
    def _cmc_figurative_gl_error(self):
        # DL-222: one refusal for every way of giving a ledger cost a figurative nature
        return ValidationError(self.env._("A figurative nature cannot classify a cost of the general ledger."))

    @api.constrains("cmc_kind")
    def _check_cmc_figurative_gl(self):
        ids = self.filtered(lambda element: element.cmc_kind == "figurative").ids
        if not ids:
            return
        by_line = Domain("cmc_cost_element_id", "in", ids)
        # why sudo: what uses the nature in any company, whoever turns it figurative
        if any(self.env[model].sudo().search_count(domain, limit=1) for model, domain in (
            ("cmc.classification.rule", by_line),
            ("cmc.account.mapping", Domain("element_id", "in", ids)),
            ("cmc.manual.classification", by_line),
            ("account.analytic.line", by_line & Domain("general_account_id", "!=", False)),
        )):
            raise self._cmc_figurative_gl_error()

    @api.constrains("cmc_kind")
    def _check_cmc_figurative_settings(self):
        # why sudo: the settings of every company that use the nature, or the next run would post it as a real cost
        if self.env["cmc.figurative.setting"].sudo().search_count(
            Domain("element_id", "in", self.filtered(lambda element: element.cmc_kind != "figurative").ids), limit=1,
        ):
            raise ValidationError(self.env._("The nature of a figurative cost must be a figurative nature."))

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
