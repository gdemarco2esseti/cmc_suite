from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CmcCostDriver(models.Model):
    _name = "cmc.cost.driver"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Cost Driver (allocation base)"
    _order = "name"
    _check_company_domain = models.check_company_domain_parent_of

    name = fields.Char(required=True, translate=True)
    code = fields.Char(index=True)
    uom_id = fields.Many2one("uom.uom", string="Unit of Measure")
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True
    )
    active = fields.Boolean(default=True)
    note = fields.Text()
    measure_kind = fields.Selection(
        selection=[("allocation", "Allocation base"), ("statistical", "Statistical measure")],
        required=True,
        default="allocation",
    )
    measure_type = fields.Selection(
        selection=[("transaction", "Transaction"), ("duration", "Duration"), ("intensity", "Intensity")],
    )
    source = fields.Selection(
        selection=[("manual", "Manual"), ("feeder", "Feeder"), ("import", "File import")],
        required=True,
        default="manual",
    )
    allocation_criterion = fields.Selection(
        selection=[
            ("cause_effect", "Cause and effect"),
            ("benefit", "Benefit received"),
            ("fairness", "Fairness"),
            ("ability_to_bear", "Ability to bear"),
        ],
        help="Criterion that justifies this base when the cost is allocated.",
    )
    rationale = fields.Text(help="Why this base is a reasonable one.")
    assignment = fields.Selection(
        selection=[("traced", "Traced"), ("allocated", "Allocated")],
        required=True,
        default="allocated",
        help="Traced: the consumption is measured. Allocated: spread by a convention.",
    )
    feeder_key = fields.Char(help="Key of the bridge feeder that loads the quantities of this measure.")
    use_location = fields.Boolean(string="Location parameter")
    use_allocation_base = fields.Boolean(string="Allocation base of a method")
    use_resource_driver = fields.Boolean(string="Resource driver")
    use_activity_driver = fields.Boolean(string="Activity driver")
    use_center_output = fields.Boolean(string="Center output")
    use_volume_driver = fields.Boolean(string="Volume driver")
    is_labour_hours = fields.Boolean(string="Labour Hours", help="The base counts hours of people: direct labour can go through a center that uses it.")
    period_behavior = fields.Selection(
        selection=[("flow", "Flow"), ("stock", "Stock")], required=True, default="flow",
        help="Flow: the measure of a span is the sum of its months. Stock: it is the value of the last month.",
    )
    responsible_id = fields.Many2one("res.users", string="Responsible", help="Who is asked to confirm the measures each month.")

    _code_company_uniq = models.UniqueIndex(
        "(code, COALESCE(company_id, 0)) WHERE code IS NOT NULL",
        "The cost driver code must be unique per company "
        "(shared records included).",
    )

    @api.constrains("use_activity_driver", "measure_type")
    def _check_activity_driver_nature(self):
        if self.filtered(lambda driver: driver.use_activity_driver and not driver.measure_type):
            raise ValidationError(self.env._("Indicate whether the activity driver is a transaction, duration or intensity driver."))

    @api.model
    def _cmc_schedule_reminders(self, entries):
        """One to-do activity per (driver, user, summary) of `entries` [(driver, user, summary, deadline)], skipping the open ones."""
        entries = {(driver.id, user.id, summary): deadline for driver, user, summary, deadline in entries if user}
        if not entries:
            return
        # why sudo: the reminder is addressed to somebody else, who may not write the driver
        Activity = self.env["mail.activity"].sudo()
        open_keys = {
            (activity.res_id, activity.user_id.id, activity.summary)
            for activity in Activity.search_fetch(
                [("res_model", "=", self._name), ("res_id", "in", [key[0] for key in entries]), ("user_id", "in", [key[1] for key in entries]),
                 ("summary", "in", [key[2] for key in entries])],
                ["res_id", "user_id", "summary"],
            )
        }
        todo = self.env.ref("mail.mail_activity_data_todo")
        model_id = self.env["ir.model"]._get_id(self._name)
        Activity.create([
            {"activity_type_id": todo.id, "res_model_id": model_id, "res_id": driver, "user_id": user, "summary": summary,
             "date_deadline": deadline, "automated": True}
            for (driver, user, summary), deadline in entries.items() if (driver, user, summary) not in open_keys
        ])
