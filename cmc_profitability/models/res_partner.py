from odoo import api, fields, models
from odoo.exceptions import AccessError

CAUTION_LABELS = [
    ("none", "None"), ("new", "New"), ("prestige", "Prestige"), ("strategic", "Strategic"), ("learning", "To learn from"),
]


class ResPartner(models.Model):
    _inherit = "res.partner"

    cmc_caution_label = fields.Selection(
        CAUTION_LABELS, string="Caution Label", default="none", copy=False,
        help="Why this customer is not to be judged on the margin of one period only.",
    )

    # why not groups= on the field: the Direction reads the label and does not write it
    def _cmc_check_caution_writer(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only a controlling analyst sets the caution label of a customer."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("cmc_caution_label") not in (None, False, "none") for vals in vals_list):
            self._cmc_check_caution_writer()
        return super().create(vals_list)

    def write(self, vals):
        if "cmc_caution_label" in vals:
            self._cmc_check_caution_writer()
        return super().write(vals)
