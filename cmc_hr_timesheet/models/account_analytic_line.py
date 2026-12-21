from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import float_is_zero

MOD_XMLID = "cmc_base.cmc_element_mod"


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    @api.model
    def _cmc_perimeter_neutral_domain(self):
        return super()._cmc_perimeter_neutral_domain() & Domain("project_id", "=", False)

    @api.depends("project_id")
    def _compute_cmc_perimeter_neutral(self):
        super()._compute_cmc_perimeter_neutral()

    def _cmc_perimeter_job(self):
        return self.project_id

    cmc_labour_transfer_id = fields.Many2one(
        "cmc.labour.transfer", string="Labour Transfer", index="btree_not_null", ondelete="restrict", readonly=True, copy=False,
        help="Labour transfer run that posted this system line.",
    )

    _cmc_labour_transfer_requires_relocation = models.Constraint(
        "CHECK(cmc_labour_transfer_id IS NULL OR cmc_is_relocation IS TRUE)",
        "A line linked to a labour transfer must be a relocation posting.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._cmc_stamp_project_object()
        return lines

    def write(self, vals):
        # why here too: hr_timesheet refuses foreign lines first, hiding the CMC allocation lock message
        self._cmc_check_relocation_lock([vals])
        # must sit above hr_timesheet in the MRO: its checks refuse foreign writes
        if self._cmc_classification_gate(vals):
            return True
        res = super().write(vals)
        # why task_id: project_id is a stored compute on task_id, a task-only write moves the line
        if "project_id" in vals or "task_id" in vals:
            self._cmc_stamp_project_object()
        return res

    def _cmc_stamp_project_object(self):
        """Hours on a project are cost of that project (AD-106); one batch per company."""
        # why sudo: employees logging hours have no CMC group nor rights on the registry
        # M61: only an empty or project-type object is the bridge's own; a hand-set object of another type stays
        lines = self.sudo().filtered(
            lambda line: line.project_id
            and (not line.cmc_cost_object_id or line.cmc_cost_object_id.object_type == "project")
        )
        for company in lines.company_id:
            company_lines = lines.filtered(lambda line: line.company_id == company)
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(
                company_lines.project_id, company=company, object_type="project"
            )
            by_project = dict(zip(company_lines.project_id.ids, objects.ids, strict=True))
            for project, group in company_lines.grouped("project_id").items():
                group.write({"cmc_cost_object_id": by_project[project.id]})

    @api.model
    def _cmc_classify_trigger_fields(self):
        # the timesheet grid, the portal and most imports create the row first
        # and write project/employee/hours afterwards.
        return super()._cmc_classify_trigger_fields() | {
            "project_id", "employee_id", "unit_amount",
            # M60: directness depends on the resolved object, which the stamp writes after create
            "cmc_cost_object_id",
        }

    def _cmc_is_timesheet_mod(self):
        """Direct labour (K12): hours with a project, an employee, and the shared direct-labour predicate."""
        self.ensure_one()
        return bool(
            self.project_id and self.employee_id
            and not float_is_zero(self.unit_amount, precision_digits=2)
            and self._cmc_is_direct_labour()
        )

    @api.model
    def _cmc_bridge_profiles(self):
        # direct labor (MOD): hours on a productive center, scaling with the hours
        return super()._cmc_bridge_profiles() + [{
            "key": "timesheet_mod",
            "match": "_cmc_is_timesheet_mod",
            "element": MOD_XMLID,
            "behavior": "variable",
            "directness": "direct",
        }]

    @api.model
    def _cmc_relocation_link_fields(self):
        return (*super()._cmc_relocation_link_fields(), "cmc_labour_transfer_id")

    @api.model
    def _cmc_labour_transfer_domain(self):
        # one predicate for every reader that must not count the legs of the transfer (AD-137)
        return Domain("cmc_labour_transfer_id", "!=", False)

    @api.model
    def _cmc_cost_base_domain(self):
        # why: AD-135, the core timesheet amounts are the payroll already booked on the centers; the hours enter the
        # suite only through the labour transfer
        return super()._cmc_cost_base_domain() + [("project_id", "=", False)]

    @api.model
    def _cmc_capacity_excluded_domain(self):
        return Domain(super()._cmc_capacity_excluded_domain()) | self._cmc_labour_transfer_domain()

    @api.model
    def _cmc_revenue_excluded_domain(self):
        # why: AD-135, only the lines the base cost domain used to hold (not income) and the transfer now ignores
        return (
            Domain(super()._cmc_cost_base_domain()) & Domain("project_id", "!=", False)
            & ~self._cmc_labour_transfer_domain()
        ) | Domain(super()._cmc_revenue_excluded_domain())
