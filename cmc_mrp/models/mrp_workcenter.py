from odoo import fields, models


class MrpWorkcenter(models.Model):
    _inherit = "mrp.workcenter"

    cmc_center_id = fields.Many2one(
        "account.analytic.account", string="CMC Cost Center", index="btree_not_null", check_company=True,
        groups="cmc_base.group_cmc_manager",
        domain="['&', ('company_id', 'in', [False, company_id]),"
        " '|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
        help="Cost center relieved by the work orders run on this work center: hours x hourly cost are transferred "
        "from the manufacturing order to it. Without it nothing is transferred and the work order is reported.",
    )
