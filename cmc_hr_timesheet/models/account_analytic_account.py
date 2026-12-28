from odoo import api, fields, models
from odoo.fields import Domain


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    cmc_is_job_account = fields.Boolean(
        string="Job Account", compute="_compute_cmc_is_job_account", search="_search_cmc_is_job_account", compute_sudo=True,
        help="The analytic account of a project, archived ones included.",
    )

    @api.depends("project_ids")
    def _compute_cmc_is_job_account(self):
        for account in self:
            account.cmc_is_job_account = bool(account.with_context(active_test=False).project_ids)

    def _search_cmc_is_job_account(self, operator, value):
        if operator != "in":
            return NotImplemented
        # why sudo: a project the user cannot see still makes its account a job
        projects = self.env["project.project"].sudo().with_context(active_test=False)._search(Domain("account_id", "!=", False))
        domain = Domain("id", "in", projects.subselect("account_id"))
        return domain if True in value else ~domain
