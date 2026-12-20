from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # not on hr.employee.public: the center of an employee is payroll-adjacent information
    cmc_center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center (labour)", check_company=True, index="btree_not_null",
        groups="cmc_base.group_cmc_user", tracking=True,
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
        help="The center relieved when the hours of this employee are transferred to the jobs.",
    )
