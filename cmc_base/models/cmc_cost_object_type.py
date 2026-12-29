from odoo import api, fields, models
from odoo.exceptions import ValidationError

# FS-0103 §5.3 defaults: object type -> read rule when the cost object is read from an attribute of the line
READ_RULES = {
    "product": "product",
    "product_family": "product_category",
    "customer": "partner",
    "channel": "sales_team",
    "area": "partner_area",
    "agent": "salesperson",
    "production_order": "production_document",
}


class CmcCostObjectType(models.Model):
    _name = "cmc.cost.object.type"
    _description = "Cost Object Type"
    _rec_name = "object_type"
    _order = "company_id, object_type"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    object_type = fields.Selection(
        selection=[
            ("product", "Product"),
            ("product_family", "Product family"),
            ("job", "Job"),
            ("project", "Project"),
            ("customer", "Customer"),
            ("channel", "Channel"),
            ("area", "Area"),
            ("agent", "Agent"),
            ("production_order", "Production order"),
            ("business_line", "Business line"),
            ("service", "Service"),
        ],
        required=True,
    )
    active = fields.Boolean(default=True)
    source = fields.Selection(
        selection=[("plan", "Analytic plan"), ("attribute", "Attribute of the line")],
        compute="_compute_source",
        store=True,
        readonly=False,
    )
    plan_id = fields.Many2one("account.analytic.plan", string="Analytic Plan", compute="_compute_plan_id", store=True, readonly=False)
    read_rule = fields.Selection(
        selection=[
            ("product", "Product of the line"),
            ("product_category", "Product category of the line"),
            ("partner", "Partner of the line"),
            ("sales_team", "Sales team of the line"),
            ("partner_area", "Area of the partner"),
            ("salesperson", "Salesperson of the line"),
            ("production_document", "Production document of the line"),
        ],
        compute="_compute_read_rule",
        store=True,
        readonly=False,
    )

    _object_type_company_uniq = models.Constraint(
        "UNIQUE(company_id, object_type)", "The cost object type is already configured for this company."
    )

    @api.depends("object_type")
    def _compute_display_name(self):
        labels = dict(self._fields["object_type"]._description_selection(self.env))
        for rec in self:
            rec.display_name = labels.get(rec.object_type, "")

    @api.depends("object_type")
    def _compute_source(self):
        for rec in self:
            rec.source = "attribute" if rec.object_type in READ_RULES else "plan"

    @api.depends("object_type")
    def _compute_read_rule(self):
        for rec in self:
            rec.read_rule = READ_RULES.get(rec.object_type, False)

    @api.depends("object_type")
    def _compute_plan_id(self):
        projects = self.env.ref("analytic.analytic_plan_projects", raise_if_not_found=False)
        for rec in self:
            rec.plan_id = projects if rec.object_type in ("job", "project") else False

    @api.constrains("source", "plan_id", "read_rule")
    def _check_source(self):
        for rec in self:
            if rec.source == "plan" and not rec.plan_id:
                raise ValidationError(self.env._("Indicate the analytic plan of the cost object type."))
            if rec.source == "attribute" and not rec.read_rule:
                raise ValidationError(self.env._("Indicate the read rule of the cost object type."))
