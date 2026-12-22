from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_closed_period_count = fields.Integer(
        readonly=True, copy=False, help="Closed control periods of the company: lets the period guards skip the lookup when it is 0.",
    )

    cmc_perimeter_subcenters = fields.Boolean(
        string="Managers See Sub-centers", default=True,
        help="The manager of a cost center also sees its sub-centers.",
    )

    cmc_group_natures = fields.Boolean(
        string="Group Natures", help="Every nature of the company must be linked to a group nature shared by the companies.",
    )

    def write(self, vals):
        res = super().write(vals)
        if "cmc_perimeter_subcenters" in vals:
            self.env["res.users"]._cmc_perimeter_reset()
        return res
