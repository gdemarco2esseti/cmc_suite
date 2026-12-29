"""The ABM judgements of an activity, one labelled field each (FS-0401 mock-up); they read and write ``cmc_attribute_value_ids``."""
from odoo import api, fields, models
from odoo.fields import Command

from .cmc_abc_campaign import OLD_VALUE_ADDED

ATTRIBUTE_FIELDS = {
    "cmc_value_added_id": "VA_CLASS", "cmc_coq_id": "COQ", "cmc_importance_id": "IMPORTANCE", "cmc_performance_id": "PERFORMANCE",
    "cmc_improvement_id": "IMPROVEMENT", "cmc_variability_id": "VARIABILITY",
}


def _judgement(label, fname, extra=""):
    code = ATTRIBUTE_FIELDS[fname]
    return fields.Many2one(
        "cmc.attribute.value", string=label, compute="_compute_cmc_judgements",
        inverse=lambda records: records._cmc_inverse_judgement(fname),
        domain="[('attribute_id.code', '=', '%s'), ('company_id', 'in', [False, company_id])%s]" % (code, extra),
    )


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    cmc_value_added_id = _judgement(
        "Value Added", "cmc_value_added_id", ", ('code', 'not in', model_id and %s or [])" % list(OLD_VALUE_ADDED))
    cmc_coq_id = _judgement("Cost of Quality", "cmc_coq_id")
    cmc_importance_id = _judgement("Importance", "cmc_importance_id")
    cmc_performance_id = _judgement("Performance", "cmc_performance_id")
    cmc_improvement_id = _judgement("Room for Improvement", "cmc_improvement_id")
    cmc_variability_id = _judgement("Short-term Variability", "cmc_variability_id")
    cmc_other_value_ids = fields.Many2many(
        "cmc.attribute.value", string="Other Attributes", compute="_compute_cmc_judgements",
        inverse=lambda records: records._cmc_inverse_other(),
        domain="[('attribute_id.code', 'not in', %s), ('company_id', 'in', [False, company_id])]" % list(ATTRIBUTE_FIELDS.values()),
    )

    @api.depends("cmc_attribute_value_ids")
    def _compute_cmc_judgements(self):
        for activity in self:
            value_of = {value.attribute_id.code: value for value in activity.cmc_attribute_value_ids}
            for fname, code in ATTRIBUTE_FIELDS.items():
                activity[fname] = value_of.get(code, False)
            activity.cmc_other_value_ids = activity.cmc_attribute_value_ids.filtered(
                lambda v: v.attribute_id.code not in ATTRIBUTE_FIELDS.values())

    def _cmc_inverse_judgement(self, fname):
        code = ATTRIBUTE_FIELDS[fname]
        for activity in self:
            value = activity[fname]
            kept = activity.cmc_attribute_value_ids.filtered(lambda v: v.attribute_id.code != code)
            activity.cmc_attribute_value_ids = [Command.set((kept | value).ids)]

    def _cmc_inverse_other(self):
        for activity in self:
            kept = activity.cmc_attribute_value_ids.filtered(lambda v: v.attribute_id.code in ATTRIBUTE_FIELDS.values())
            activity.cmc_attribute_value_ids = [Command.set((kept | activity.cmc_other_value_ids).ids)]
