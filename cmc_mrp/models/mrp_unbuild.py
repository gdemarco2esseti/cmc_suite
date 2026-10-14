from odoo import models


class MrpUnbuild(models.Model):
    _inherit = "mrp.unbuild"

    def action_unbuild(self):
        res = super().action_unbuild()
        # M89: symmetric to the consumption, the returned components leave the cost center
        self.mo_id.filtered(lambda mo: mo.state == "done")._cmc_create_material_lines()
        return res
