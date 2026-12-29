from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class ProjectProject(models.Model):
    _inherit = "project.project"

    cmc_timesheet_usage = fields.Selection(
        [("job", "Job"), ("internal", "Internal activity"), ("excluded", "Excluded")],
        string="Timesheet Usage", compute="_compute_cmc_timesheet_usage", store=True, readonly=False,
        groups="cmc_base.group_cmc_user",
        help="Job: the hours are labour of the job and are transferred from the center of the employee. "
        "Internal: activity of a center, nothing is transferred. Excluded: not read at all.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        projects = super().create(vals_list)
        # why the value, not the key: the manager defaults to the user who creates the project
        if projects.user_id:
            self.env["res.users"]._cmc_perimeter_reset()
        return projects

    def write(self, vals):
        res = super().write(vals)
        if vals.keys() & {"user_id", "account_id"}:
            self.env["res.users"]._cmc_perimeter_reset()
        return res

    def unlink(self):
        res = super().unlink()
        self.env["res.users"]._cmc_perimeter_reset()
        return res

    @api.depends("account_id", "company_id.internal_project_id")
    def _compute_cmc_timesheet_usage(self):
        # why: AD-140, a project on a center is an internal activity of that center; the user may still pick another value
        for project in self:
            account = project.account_id
            # why: the core «Internal» project (leave, training) is no job, whatever its own analytic account
            is_internal = account.cmc_center_type or account.cmc_is_period or project == project.company_id.internal_project_id
            project.cmc_timesheet_usage = "internal" if is_internal else "job"

    @api.constrains("cmc_timesheet_usage", "account_id")
    def _check_cmc_timesheet_usage(self):
        # why only account_id: a job may carry its center on another plan column (AD-140)
        for project in self.filtered(lambda p: p.cmc_timesheet_usage == "job"):
            account = project.account_id
            if account.cmc_center_type or account.cmc_is_period:
                raise ValidationError(self.env._(
                    "Project %(project)s sits on the cost center %(center)s: it is an internal activity, not a job.",
                    project=project.display_name, center=account.display_name,
                ))

    def _get_domain_aal_with_no_move_line(self):
        # why: the legs of the labour transfer are not costs or revenues of the project (AD-137, one predicate)
        line = self.env["account.analytic.line"]
        return Domain(super()._get_domain_aal_with_no_move_line()) & ~Domain(line._cmc_labour_transfer_domain())
