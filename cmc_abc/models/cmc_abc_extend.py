from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.translate import LazyTranslate

# why: state and origin of a version move through its actions only; an object() cannot travel over RPC
ABC_STATE = object()
# why: set while a version is copied, so that the copy is not logged as a change of the new version
ABC_COPY = object()
_lt = LazyTranslate(__name__)

LEVELS = [
    ("unit", "Unit"),
    ("batch", "Batch"),
    ("product", "Product"),
    ("customer", "Customer"),
    ("brand", "Line / Brand"),
    ("channel", "Channel"),
    ("market", "Market / Area"),
    ("facility", "Facility"),
]


_INVOICES = [("state", "=", "posted"), ("move_type", "in", ["out_invoice", "out_refund"])]
_WORKORDERS = {
    "document_model": "mrp.workorder", "domain": [("state", "=", "done")], "date_field": "date_finished",
    "object_path": "production_id.product_id", "object_type": "product",
}
_ORDER_LINES = {
    "document_model": "sale.order.line", "date_field": "order_id.date_order", "object_path": "product_id", "object_type": "product",
}
# the app that brings each document of the shipped counting rules
DOCUMENT_APPS = {
    "sale": _lt("Sales"), "stock": _lt("Inventory"), "purchase": _lt("Purchase"), "account": _lt("Invoicing"), "mrp": _lt("Manufacturing"),
}
# the counting rule of each shipped driver (FS-0403 par. 5.4); the filter is adapted by the Controller
SAMPLE_RULES = {
    "cmc_abc_driver_sale_orders": {
        "document_model": "sale.order", "domain": [("state", "=", "sale")], "date_field": "date_order",
        "object_path": "order_line.product_id", "object_type": "product"},
    "cmc_abc_driver_sale_order_lines": {**_ORDER_LINES, "domain": [("order_id.state", "=", "sale"), ("display_type", "=", False)]},
    "cmc_abc_driver_order_items": {**_ORDER_LINES, "domain": [
        ("order_id.state", "=", "sale"), ("display_type", "=", False), ("product_id.type", "=", "consu"),
        ("product_id.is_storable", "=", False)]},
    "cmc_abc_driver_deliveries": {
        "document_model": "stock.picking", "domain": [("state", "=", "done"), ("picking_type_id.code", "=", "outgoing")],
        "date_field": "date_done", "object_path": "partner_id", "object_type": "customer"},
    "cmc_abc_driver_receipts": {
        "document_model": "stock.picking", "domain": [("state", "=", "done"), ("picking_type_id.code", "=", "incoming")],
        "date_field": "date_done", "object_path": "move_ids.product_id", "object_type": "product"},
    "cmc_abc_driver_purchase_orders": {
        "document_model": "purchase.order", "domain": [("state", "=", "purchase")], "date_field": "date_approve",
        "object_path": "order_line.product_id", "object_type": "product"},
    "cmc_abc_driver_invoices": {
        "document_model": "account.move", "domain": _INVOICES, "date_field": "invoice_date", "object_path": "commercial_partner_id",
        "object_type": "customer"},
    "cmc_abc_driver_manufacturing_orders": {
        "document_model": "mrp.production", "domain": [("state", "=", "done")], "date_field": "date_finished",
        "object_path": "product_id", "object_type": "product"},
    "cmc_abc_driver_setups": _WORKORDERS,
    "cmc_abc_driver_setup_hours": {**_WORKORDERS, "count_kind": "sum", "sum_field": "duration", "divisor": 60},
    "cmc_abc_driver_machine_hours": {**_WORKORDERS, "count_kind": "sum", "sum_field": "duration", "divisor": 60},
    "cmc_abc_driver_active_products": {
        "document_model": "stock.move", "domain": [("state", "=", "done")], "date_field": "date", "object_path": "product_id",
        "object_type": "product", "count_kind": "distinct", "date_window": "year"},
    "cmc_abc_driver_bom_changes": {
        "document_model": "mrp.bom", "date_field": "create_date", "object_path": "product_tmpl_id.product_variant_ids",
        "object_type": "product"},
    "cmc_abc_driver_active_customers": {
        "document_model": "account.move", "domain": _INVOICES, "date_field": "invoice_date", "object_path": "commercial_partner_id",
        "object_type": "customer", "count_kind": "distinct"},
    "cmc_abc_driver_service_hours": {
        "document_model": "account.analytic.line", "domain": [("project_id", "!=", False)], "date_field": "date",
        "object_path": "partner_id", "object_type": "customer", "count_kind": "sum", "sum_field": "unit_amount"},
}


class CmcCostDriver(models.Model):
    _inherit = "cmc.cost.driver"

    cmc_abc_level = fields.Selection(LEVELS, string="ABC Level", help="Hierarchy level this driver measures.")
    cmc_component_ids = fields.One2many(
        "cmc.abc.driver.component", "driver_id", string="Index Components", copy=True,
        help="Weighted index driver: quantity = sum of weight x quantity of each component.",
    )

    # ---- FS-0403: source documents, choice rules, wish list
    source = fields.Selection(selection_add=[("documents", "Odoo documents")], ondelete={"documents": "set default"})
    count_rule_ids = fields.One2many("cmc.abc.count.rule", "driver_id", string="Counting Rules", copy=True)
    cmc_abc_activity_ids = fields.One2many("cmc.abc.activity", "driver_id", string="ABC Activities")
    is_shared = fields.Boolean(string="Shared by Activities", help="The same event triggers several activities.")
    improvement_note = fields.Text(string="Encourages Improvement", help="Which behaviour the driver rewards.")
    in_wish_list = fields.Boolean(string="In the Wish List", help="A measure that does not exist yet: the driver stays inactive.")
    substitute_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Substitute Driver", help="Its quantities stand in while the driver is in the wish list.")
    choice_warning = fields.Text(string="Advice", compute="_compute_choice_warning")

    @api.depends("source", "cmc_abc_level", "measure_type", "improvement_note")
    @api.depends_context("lang")
    def _compute_choice_warning(self):
        for driver in self:
            advice = []
            if driver.cmc_abc_level and driver.source == "manual":
                advice.append(self.env._("Is there a count in the system for this measure?"))
            if driver.cmc_abc_level and driver.measure_type == "duration" and not driver.improvement_note:
                advice.append(self.env._("Describe which improvement this duration driver encourages."))
            driver.choice_warning = "\n".join(advice) or False

    @api.constrains("source", "count_rule_ids", "active")
    def _check_count_rules(self):
        if any(driver.active and driver.source == "documents" and not driver.count_rule_ids for driver in self):
            raise ValidationError(self.env._("Define what to count and which cost object to attribute it to."))

    @api.constrains("in_wish_list", "active")
    def _check_wish_list(self):
        if any(driver.in_wish_list and driver.active for driver in self):
            raise ValidationError(self.env._("A driver in the wish list stays inactive: take it off the list first."))

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([{**vals, "active": False} if vals.get("in_wish_list") else vals for vals in vals_list])

    def write(self, vals):
        if vals.get("in_wish_list"):
            vals = {**vals, "active": False}
        if vals.get("active"):
            self._cmc_check_count_app(vals.get("source"))
            self._cmc_ship_count_rules(self)
        return super().write(vals)

    def _cmc_effective_driver(self):
        """The driver whose quantities feed the edges."""
        return self.substitute_driver_id if self.in_wish_list and self.substitute_driver_id else self

    def _cmc_check_count_app(self, source=None):
        """A shipped driver whose documents belong to a missing app says which app is needed."""
        for xmlid, vals in SAMPLE_RULES.items():
            driver = self.env.ref("cmc_abc.%s" % xmlid, raise_if_not_found=False)
            document = vals["document_model"]
            if driver and driver in self and document not in self.env and (source or driver.source) == "documents" and not driver.count_rule_ids:
                raise UserError("%s %s" % (self.env._("Define what to count and which cost object to attribute it to."), self.env._(
                    "The driver %(driver)s counts documents of type %(document)s: install the %(app)s app first, "
                    "or change the source of the driver to Manual.",
                    driver=driver.name, document=document, app=str(DOCUMENT_APPS[document.split(".")[0]]))))

    @api.model
    def _cmc_ship_count_rules(self, only=None):
        """The counting rule of each shipped driver that has none, where the module of its documents is installed."""
        vals_list = []
        for xmlid, vals in SAMPLE_RULES.items():
            driver = self.env.ref("cmc_abc.%s" % xmlid, raise_if_not_found=False)
            if not driver or (only is not None and driver not in only) or vals["document_model"] not in self.env or driver.count_rule_ids:
                continue
            domain = [
                leaf for leaf in vals.get("domain", [])
                if leaf[0].split(".")[-1] not in ("is_storable", "project_id") or self._cmc_has_path(vals["document_model"], leaf[0])
            ]
            rule = {key: value for key, value in vals.items() if key != "domain"}
            vals_list.append({**rule, "driver_id": driver.id, "document_domain": repr(domain)})
        if vals_list:
            self.env["cmc.abc.count.rule"].create(vals_list)

    @api.model
    def _cmc_has_path(self, model, path):
        return bool(self.env["cmc.abc.count.rule"]._cmc_walk_field(self.env[model].sudo(), path))

    @api.constrains("cmc_abc_level", "measure_kind")
    def _check_cmc_abc_activities(self):
        # why: an activity validated its driver when it was saved; the driver can change under it
        self.env["cmc.abc.activity"].search([("driver_id", "in", self.ids)])._check_driver()


class CmcAbcDriverComponent(models.Model):
    _name = "cmc.abc.driver.component"
    _description = "ABC Index Driver Component"
    _check_company_auto = True

    driver_id = fields.Many2one("cmc.cost.driver", required=True, ondelete="cascade", index=True)
    component_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Component", required=True, check_company=True, ondelete="restrict"
    )
    weight = fields.Float(default=1.0, aggregator=None)
    company_id = fields.Many2one(related="driver_id.company_id", store=True, index=True)

    _component_uniq = models.Constraint(
        "UNIQUE(driver_id, component_driver_id)", "A component is listed once per index driver."
    )

    @api.constrains("driver_id", "component_driver_id")
    def _check_component(self):
        if any(row.driver_id == row.component_driver_id for row in self):
            raise ValidationError(self.env._("A driver cannot be a component of itself."))


class CmcCostObject(models.Model):
    _inherit = "cmc.cost.object"

    object_type = fields.Selection(
        selection_add=[("channel", "Channel"), ("order", "Order"), ("sustaining", "Business-sustaining"), ("intermediate", "Intermediate")],
        ondelete={"channel": "cascade", "order": "cascade", "sustaining": "cascade", "intermediate": "cascade"},
    )
    cost_role = fields.Selection([("final", "Final"), ("intermediate", "Intermediate")], required=True, default="final")
    cost_object_driver_id = fields.Many2one(
        "cmc.cost.driver", string="Cost-Object Driver", help="How an intermediate object passes its cost on.")
    parent_id = fields.Many2one("cmc.cost.object", string="Parent Object", index=True, ondelete="set null")

    @api.constrains("cost_role", "cost_object_driver_id")
    def _check_intermediate(self):
        if any(obj.cost_role == "intermediate" and not obj.cost_object_driver_id for obj in self):
            raise ValidationError(self.env._("An intermediate object needs the cost-object driver that passes its cost on."))

    @api.constrains("parent_id")
    def _check_parent(self):
        if self._has_cycle():
            raise ValidationError(self.env._("A cost object cannot be placed under itself."))
        if any(obj.parent_id and obj.parent_id.company_id != obj.company_id for obj in self):
            raise ValidationError(self.env._("A cost object and its parent belong to the same company."))
