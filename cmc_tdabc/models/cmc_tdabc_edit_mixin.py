from odoo import api, fields, models


class CmcTdabcEditMixin(models.AbstractModel):
    _name = "cmc.tdabc.edit.mixin"
    _description = "TDABC list editing right"

    cmc_tdabc_can_edit = fields.Boolean(compute="_compute_cmc_tdabc_can_edit", groups="cmc_base.group_cmc_direction")

    @api.depends_context("uid")
    def _compute_cmc_tdabc_can_edit(self):
        # why: the form hides "Add a line" of the TDABC lists when the ACL of the lines is read-only (M133)
        can = self.env["cmc.tdabc.char.value"].has_access("write") and self.env["cmc.tdabc.term"].has_access("write")
        self.cmc_tdabc_can_edit = can
