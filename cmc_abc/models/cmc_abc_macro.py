from odoo import api, fields, models


class CmcAbcMacro(models.Model):
    _name = "cmc.abc.macro"
    _description = "ABC Macro-activity"
    _order = "name, id"
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    model_id = fields.Many2one(
        "cmc.abc.model", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="model_id.company_id", store=True, precompute=True, index=True)
    activity_ids = fields.One2many("cmc.abc.activity", "macro_id", string="Activities")

    @api.model_create_multi
    def create(self, vals_list):
        macros = super().create(vals_list)
        macros.model_id._cmc_check_editable()
        return macros

    def write(self, vals):
        self.model_id._cmc_check_editable()
        res = super().write(vals)
        if "model_id" in vals:
            self.model_id._cmc_check_editable()
        return res

    def unlink(self):
        self.model_id._cmc_check_editable()
        return super().unlink()
