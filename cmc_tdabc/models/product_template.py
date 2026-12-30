from odoo import fields, models


class ProductTemplate(models.Model):
    _name = "product.template"
    _inherit = ["product.template", "cmc.tdabc.edit.mixin"]

    tdabc_char_value_ids = fields.One2many(
        "cmc.tdabc.char.value", "product_tmpl_id",
        string="TDABC Characteristics",
        groups="cmc_base.group_cmc_user",
    )
