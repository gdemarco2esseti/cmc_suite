from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    cmc_perimeter_job_ids = fields.Many2many(
        "project.project", string="Job Perimeter", compute="_compute_cmc_perimeter_job_ids", compute_sudo=True,
        help="Jobs the user sees as Controlling Project Manager: the projects he manages.",
    )

    cmc_perimeter_job_account_ids = fields.Many2many(
        "account.analytic.account", string="Job Accounts", compute="_compute_cmc_perimeter_job_ids", compute_sudo=True,
        help="Analytic accounts of those jobs; a project on a cost center is an internal activity, not a job.",
    )

    # why no depends: see cmc_perimeter_center_ids, project.project calls _cmc_perimeter_reset() when its manager changes
    @api.depends()
    def _compute_cmc_perimeter_job_ids(self):
        projects = self.env["project.project"].with_context(active_test=False).search([("user_id", "in", self.ids)])
        for user in self:
            own = projects.filtered(lambda project: project.user_id == user)
            user.cmc_perimeter_job_ids = own
            user.cmc_perimeter_job_account_ids = own.account_id.filtered(lambda a: not (a.cmc_center_type or a.cmc_is_period))
