from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_unclassified_threshold = fields.Monetary(
        string="Unclassified Costs Tolerance", currency_field="currency_id", default=0.0,
        help="A control period cannot be closed while the unclassified journal items of the month exceed this amount.",
    )
    cmc_mapping_count = fields.Integer(
        readonly=True, copy=False,
        help="Confirmed account mappings of the company: the classification engine runs only where there is at least one.",
    )
    cmc_classify_on_post = fields.Boolean(
        string="Classify on Posting", default=True,
        help="Classify the cost lines of the general ledger when they are posted.",
    )
    cmc_revenue_routing = fields.Boolean(
        string="Route Revenues",
        help="At posting, the share of a revenue that nobody distributed is routed to the revenue center. "
        "Entries already posted are routed by the reclassification of their open month.",
    )
    cmc_revenue_center_id = fields.Many2one(
        "account.analytic.account", string="Revenue Center", check_company=True, ondelete="restrict",
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
    )
    cmc_queue_old_days = fields.Integer(
        string="Old Queue Item (days)", default=10,
        help="An item of the unclassified queue older than this is flagged as old.",
    )
    cmc_queue_accountant_id = fields.Many2one(
        "res.users", string="Queue Assignee (accountant)", check_company=True,
        # DL-057 I4: the item goes to whoever can see the queue (a domain, not a constraint: saved settings stay readable)
        domain=lambda self: [("all_group_ids", "in", self.env.ref("cmc_base.group_cmc_user").ids)],
        help="Default assignee of the queue items whose account is not mapped.",
    )
    cmc_queue_analyst_id = fields.Many2one(
        "res.users", string="Queue Assignee (analyst)", check_company=True,
        help="Default assignee of the other queue items.",
    )
    cmc_labour_source = fields.Selection(
        selection=[("timesheet", "Timesheets"), ("operator", "Production operators")], string="Labour Hours Source",
        required=True, default="timesheet",
        help="Where the hours of direct labour come from: one source per company, so the same hours are never valued twice. "
        "The times of the production operators are not valued yet.",
    )

    @api.constrains("cmc_revenue_routing", "cmc_revenue_center_id")
    def _check_cmc_revenue_center(self):
        for company in self:
            if company.cmc_revenue_routing and not company.cmc_revenue_center_id:
                raise ValidationError(self.env._("Indicate the revenue center: the revenues nobody distributed are routed to it."))
            center = company.cmc_revenue_center_id
            if center and not (center.cmc_center_type or center.cmc_is_period):
                raise ValidationError(self.env._("The revenue center must be a cost center: %s is not one.", center.display_name))
        # res.company has no automatic company check
        self._check_company(["cmc_revenue_center_id"])

    cmc_new_product_threshold = fields.Float(
        string="New Products Threshold %", default=10.0,
        help="Share of the revenues of a month on products first sold after the last model review that asks for a new review.",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_unclassified_threshold = fields.Monetary(
        related="company_id.cmc_unclassified_threshold", readonly=False, currency_field="currency_id",
    )
    cmc_revenue_routing = fields.Boolean(related="company_id.cmc_revenue_routing", readonly=False)
    cmc_revenue_center_id = fields.Many2one(related="company_id.cmc_revenue_center_id", readonly=False)
    cmc_classify_on_post = fields.Boolean(related="company_id.cmc_classify_on_post", readonly=False)
    cmc_queue_old_days = fields.Integer(related="company_id.cmc_queue_old_days", readonly=False)
    cmc_queue_accountant_id = fields.Many2one(related="company_id.cmc_queue_accountant_id", readonly=False)
    cmc_queue_analyst_id = fields.Many2one(related="company_id.cmc_queue_analyst_id", readonly=False)
    cmc_labour_source = fields.Selection(related="company_id.cmc_labour_source", readonly=False)
    cmc_new_product_threshold = fields.Float(related="company_id.cmc_new_product_threshold", readonly=False)

    @api.model_create_multi
    def create(self, vals_list):
        # why: the page writes its related fields on the company one at a time, so the switch would be checked before its center
        for vals in vals_list:
            pair = {name: vals[name] for name in ("cmc_revenue_routing", "cmc_revenue_center_id") if name in vals}
            if len(pair) == 2:
                company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
                current = (company.cmc_revenue_routing, company.cmc_revenue_center_id.id)
                if current != (bool(pair["cmc_revenue_routing"]), pair["cmc_revenue_center_id"] or False):
                    company.write(pair)
        return super().create(vals_list)
