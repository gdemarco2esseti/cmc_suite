"""FS-0412 US-07: representative models. A type of branch is modelled once; every branch costs what its type costs (DL-455)."""
from odoo import api, fields, models


class CmcAbcBranchType(models.Model):
    _name = "cmc.abc.branch.type"
    _description = "ABC Branch Type"
    _order = "name, id"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    cost_object_id = fields.Many2one(
        "cmc.cost.object", string="Cost Object", readonly=True, copy=False, index=True, help="Its cost is the cost of one branch.")
    branch_ids = fields.One2many("cmc.abc.branch", "type_id", string="Branches")

    @api.model_create_multi
    def create(self, vals_list):
        types = super().create(vals_list)
        for company, group in types.grouped("company_id").items():
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(group, company=company, object_type="channel")
            for branch_type, obj in zip(group, objects):
                branch_type.cost_object_id = obj
        return types

    def write(self, vals):
        res = super().write(vals)
        if "name" in vals:
            self.cost_object_id.invalidate_recordset(["display_name"])
        return res


class CmcAbcBranch(models.Model):
    _name = "cmc.abc.branch"
    _description = "ABC Branch"
    _order = "type_id, name, id"

    name = fields.Char(required=True)
    type_id = fields.Many2one("cmc.abc.branch.type", string="Type", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="type_id.company_id", store=True, index=True)
    active = fields.Boolean(default=True)


class CmcAbcBranchCost(models.Model):
    _name = "cmc.abc.branch.cost"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Cost of a Branch"
    _order = "run_id, type_id, branch_id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    branch_id = fields.Many2one("cmc.abc.branch", required=True, ondelete="restrict", index=True)
    type_id = fields.Many2one("cmc.abc.branch.type", string="Type", index=True)
    amount = fields.Monetary(string="Cost")


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    branch_cost_ids = fields.One2many("cmc.abc.branch.cost", "run_id", string="Branches")
    branch_count = fields.Integer(string="Number of Branches", readonly=True, copy=False)
    branch_total_cost = fields.Monetary(
        string="Cost of the Network", readonly=True, copy=False, groups="cmc_base.group_cmc_direction",
        help="Extrapolation to every branch, outside the conservation of the run.")

    _cmc_output_fields = ("branch_count", "branch_total_cost")

    def _cmc_build_results(self):
        super()._cmc_build_results()
        amounts = {result.cost_object_id.id: result.amount for result in self.result_ids}
        branches = self.env["cmc.abc.branch"].search(
            [("company_id", "=", self.company_id.id), ("type_id.cost_object_id", "in", list(amounts))])
        vals_list = [
            {"run_id": self.id, "branch_id": branch.id, "type_id": branch.type_id.id, "amount": amounts[branch.type_id.cost_object_id.id]}
            for branch in branches
        ]
        self.env["cmc.abc.branch.cost"].create(vals_list)
        self.write({"branch_count": len(vals_list), "branch_total_cost": sum(vals["amount"] for vals in vals_list)})
