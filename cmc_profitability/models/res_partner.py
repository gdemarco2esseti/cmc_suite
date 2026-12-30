from odoo import api, fields, models
from odoo.exceptions import AccessError

CAUTION_LABELS = [
    ("none", "None"), ("new", "New"), ("prestige", "Prestige"), ("strategic", "Strategic"), ("learning", "To learn from"),
]


class ResPartner(models.Model):
    _inherit = "res.partner"

    cmc_caution_label = fields.Selection(
        CAUTION_LABELS, string="Caution Label", default="none", copy=False, groups="cmc_base.group_cmc_responsible",
        help="Why this customer is not to be judged on the margin of one period only.",
    )

    # the Direction reads the label and does not write it: the group of the field cannot say who writes
    def _cmc_check_caution_writer(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only a controlling analyst sets the caution label of a customer."))

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        # checked on the records: a default_ in the context fills the label only inside super().create()
        # why sudo: the creator may not even read the label
        if any(partner.cmc_caution_label not in (False, "none") for partner in partners.sudo()):
            self._cmc_check_caution_writer()
        return partners

    def write(self, vals):
        if "cmc_caution_label" in vals:
            self._cmc_check_caution_writer()
        return super().write(vals)
