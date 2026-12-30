"""DL-367 / DL-432: the stand-alone TDABC copied into a model version; its own runs keep computing."""
from odoo import fields, models
from odoo.fields import Command


class CmcTdabcCarry(models.TransientModel):
    _name = "cmc.tdabc.carry"
    _inherit = ["cmc.abc.time.reader"]
    _description = "Carry the Stand-alone TDABC into a Model Version"

    model_id = fields.Many2one("cmc.abc.model", string="Model Version", required=True)
    activity_ids = fields.Many2many("cmc.tdabc.activity", string="Activities", help="Empty: every active one of the company.")
    responsibility_id = fields.Many2one("cmc.responsibility.center", string="Owner of the Unused Capacity", required=True)
    document_model = fields.Selection(required=True)
    date_field = fields.Char(required=True)
    object_path = fields.Char(string="Path to the Cost Object", required=True, default="partner_id")

    def action_cmc_carry(self):
        """One group per resource, one activity and equation per activity; codes already in the version are left alone."""
        self.ensure_one()
        version = self.model_id
        version._cmc_check_editable()
        company = version.company_id
        activities = self.activity_ids or self.env["cmc.tdabc.activity"].search([("company_id", "in", [False, company.id])])
        Activity = self.env["cmc.abc.activity"]
        taken = set(version.with_context(active_test=False).activity_ids.mapped("code"))
        activities = activities.filtered(lambda a: a.code not in taken)
        Group = self.env["cmc.abc.time.group"]
        groups = {group.name: group.id for group in version.time_group_ids}
        resources = activities.resource_id.filtered(lambda r: r.name not in groups)
        created = Group.create([{
            "name": resource.name, "model_id": version.id, "unit_count": 1.0, "theoretical_minutes": resource.theoretical_time,
            "practical_percent": resource.util_factor, "standard_cost": resource.cost, "responsibility_id": self.responsibility_id.id,
        } for resource in resources])
        groups.update({group.name: group.id for group in created})
        new_activities = Activity.create([{
            "name": activity.name, "code": activity.code, "model_id": version.id, "company_id": company.id, "cost_level": "batch",
        } for activity in activities])
        self.env["cmc.abc.time.equation"].create([{
            "name": activity.name, "activity_id": new.id, "group_id": groups[activity.resource_id.name],
            "document_model": self.document_model, "document_domain": self.document_domain, "date_field": self.date_field,
            "object_path": self.object_path, "base_minutes": activity.base_time,
            # without any time it stays archived until the Controller completes it
            "active": bool(activity.base_time or any(activity.term_ids.mapped("coefficient"))),
            "term_ids": [Command.create({
                "name": term.characteristic_id.name, "kind": "characteristic", "characteristic_id": term.characteristic_id.id,
                "minutes": term.coefficient,
            }) for term in activity.term_ids],
        } for activity, new in zip(activities, new_activities)])
        return {"type": "ir.actions.act_window", "res_model": version._name, "res_id": version.id, "view_mode": "form"}
