from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_range

CAPACITY_LEVELS = [
    ("theoretical", "Theoretical"), ("practical", "Practical"), ("normal", "Normal"), ("budget", "Budget"), ("actual", "Actual"),
]
VALUE_BASES = [("labour", "Direct labour cost"), ("materials", "Materials"), ("prime", "Prime cost")]
UNUSED_LEVELS = [("center", "Center"), ("product_line", "Product line"), ("customer", "Customer"), ("company", "Company")]
LEVELS = [
    ("prime", "Prime cost"), ("conversion", "Conversion cost"), ("industrial", "Industrial cost"), ("commercial", "Industrial + commercial cost"),
    ("full", "Full cost"), ("economic", "Economic-technical cost"),
]
# levels that hold functional centers and costs, in the order they pile up
FUNCTIONAL_LEVELS = ("commercial", "full", "economic")


class CmcCostPool(models.Model):
    """A productive center, or a part of it with a base of its own (FS-0206), and the capacity its fixed cost is divided by (FS-0207)."""

    _name = "cmc.cost.pool"
    _inherit = ["cmc.rule.mixin"]
    _description = "Cost Pool"
    _check_company_auto = True

    center_id = fields.Many2one(
        "account.analytic.account", string="Productive Center", required=True, index=True, check_company=True, ondelete="restrict", tracking=True,
        domain="[('cmc_center_type', '=', 'final')]",
    )
    element_ids = fields.Many2many(
        "cmc.cost.element", string="Natures", check_company=True, domain="[('cmc_nature_type', '=', 'cost'), ('cmc_kind', '=', 'real')]",
        help="Only these natures of the center. Empty: all that no other pool of the center holds, the charges received included.",
    )
    base_type = fields.Selection([("quantity", "Quantity"), *VALUE_BASES], string="Base Type", required=True, default="quantity", tracking=True)
    driver_id = fields.Many2one("cmc.cost.driver", string="Base", check_company=True, ondelete="restrict", tracking=True)
    consumption_source = fields.Selection(
        [("actual", "Actual measures"), ("standard", "Standard per unit x produced"), ("manual", "Typed on the run")], string="Use per Product",
        required=True, default="actual", tracking=True,
    )
    standard_ids = fields.One2many("cmc.cost.pool.standard", "pool_id", string="Standard Use", copy=True)
    reference_capacity = fields.Selection(CAPACITY_LEVELS, required=True, default="practical", tracking=True)
    capacity_rationale = fields.Text(string="Reason of the Capacity", tracking=True)
    monthly_capacity = fields.Float(
        digits="Product Unit", tracking=True,
        help="Reference capacity per month of this pool, when its unit is not the one of the capacity analysis of the center.",
    )
    unused_level = fields.Selection(UNUSED_LEVELS, string="Unused Capacity Goes To", required=True, default="center", tracking=True)
    unused_categ_id = fields.Many2one("product.category", string="Product Line", ondelete="restrict", tracking=True)
    unused_partner_id = fields.Many2one("res.partner", string="Customer", ondelete="restrict", check_company=True, tracking=True)

    def _cmc_missing_reason_message(self):
        return self.env._("Indicate the criterion and the reason of the base of the cost pool.")

    def _cmc_confirmed_ends(self):
        ends = {}
        # why sudo: the lock must hold whatever runs the user may read
        for pool, run in self.env["cmc.costing.capacity"].sudo()._read_group(
            Domain("pool_id", "in", self.ids) & Domain("run_id.cmc_confirmed", "=", True), ["pool_id", "run_id"],
        ):
            ends[pool.id] = max(ends.get(pool.id, run.date_to), run.date_to)
        return ends

    @api.constrains("base_type", "driver_id")
    def _check_base(self):
        if self.filtered(lambda pool: pool.base_type == "quantity" and not pool.driver_id):
            raise ValidationError(self.env._("Indicate the base of the cost pool."))

    @api.constrains("base_type", "reference_capacity", "capacity_rationale")
    def _check_capacity_rationale(self):
        labels = dict(self._fields["reference_capacity"]._description_selection(self.env))
        for pool in self:
            # a value base has no capacity: it always divides by the actual value
            if pool.base_type == "quantity" and pool.reference_capacity != "practical" and not (pool.capacity_rationale or "").strip():
                raise ValidationError(self.env._(
                    "Indicate why the pool uses the %s capacity instead of the practical one.", labels[pool.reference_capacity].lower(),
                ))

    @api.constrains("unused_level", "unused_categ_id", "unused_partner_id")
    def _check_unused_object(self):
        for pool in self:
            if (pool.unused_level == "product_line" and not pool.unused_categ_id) or (pool.unused_level == "customer" and not pool.unused_partner_id):
                raise ValidationError(self.env._("Indicate the product line or the customer the unused capacity belongs to."))

    @api.constrains("center_id", "element_ids", "date_from", "date_to", "company_id", "active")
    def _check_natures_once(self):
        for pool in self.filtered("active"):
            for other in self.search([("center_id", "=", pool.center_id.id), ("company_id", "=", pool.company_id.id), ("id", "!=", pool.id)]):
                if not pool._cmc_overlaps(other):
                    continue
                center = pool.center_id.code or pool.center_id.name
                if not pool.element_ids and not other.element_ids:
                    raise ValidationError(self.env._(
                        "The pool %(pool)s already holds all the natures of the center %(center)s: indicate the natures of one of the two.",
                        pool=other.name, center=center,
                    ))
                shared = pool.element_ids & other.element_ids
                if shared:
                    raise ValidationError(self.env._(
                        "The nature %(nature)s is already in the pool %(pool)s of the center %(center)s.",
                        nature=shared[0].display_name, pool=other.name, center=center,
                    ))

    def _cmc_standard_use(self, products):
        """{product id: base per produced unit}. Hook: the manufacturing bridge reads the routings where nothing is typed."""
        self.ensure_one()
        return {line.product_id.id: line.quantity for line in self.standard_ids if line.product_id in products}

    def _cmc_product_use(self, run):
        """{product id: actual base} from other sources, when the measures of the center do not say the product. Hook."""
        return {}

    def _cmc_reference_capacity(self, run, level):
        """The capacity of the run period at `level`, in the unit of the pool."""
        self.ensure_one()
        if self.monthly_capacity:
            return self.monthly_capacity * len(month_range(run.date_from, run.date_to))
        # why sudo: engine, scoped by company and period
        analyses = self.env["cmc.capacity.analysis"].sudo().search([
            ("center_id", "=", self.center_id.id), ("company_id", "=", run.company_id.id), ("date_from", ">=", run.date_from), ("date_to", "<=", run.date_to),
        ]).filtered(lambda analysis: not analysis.driver_id or analysis.driver_id == self.driver_id)
        covered = sorted(month for analysis in analyses for month in month_range(analysis.date_from, analysis.date_to))
        capacity = sum(analyses.mapped("capacity_%s" % level)) if covered == month_range(run.date_from, run.date_to) else 0.0
        if not capacity:
            raise UserError(self.env._(
                "The %(level)s capacity of %(center)s for %(period)s is missing (Cost Analysis > Productive Capacity).",
                level=dict(self._fields["reference_capacity"]._description_selection(self.env))[level].lower(),
                center=self.center_id.code or self.center_id.name, period=run._cmc_period_text(),
            ))
        return capacity

    def _cmc_perimeter_center(self):
        return self.center_id

    def _cmc_perimeter_job(self):
        return False


class CmcCostPoolStandard(models.Model):
    _name = "cmc.cost.pool.standard"
    _description = "Cost Pool: Standard Use per Unit"
    _rec_name = "product_id"

    pool_id = fields.Many2one("cmc.cost.pool", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="pool_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", required=True, ondelete="restrict")
    quantity = fields.Float(string="Base per Unit", digits=(16, 6), required=True)

    _product_uniq = models.UniqueIndex("(pool_id, product_id)", "The standard use of this product is already on the pool.")
    _quantity_positive = models.Constraint("CHECK(quantity >= 0)", "The standard use cannot be negative.")

    @api.model_create_multi
    def create(self, vals_list):
        self.env["cmc.cost.pool"].browse({vals["pool_id"] for vals in vals_list if vals.get("pool_id")})._cmc_check_unused()
        return super().create(vals_list)

    def write(self, vals):
        self.pool_id._cmc_check_unused()
        return super().write(vals)

    def unlink(self):
        self.pool_id._cmc_check_unused()
        return super().unlink()


class CmcCostConfiguration(models.Model):
    """FS-0208: what enters each cumulative cost level, and what each level is for."""

    _name = "cmc.cost.configuration"
    _description = "Cost Configuration Profile"
    _inherit = ["mail.thread"]
    _order = "is_default desc, name"
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    is_default = fields.Boolean(string="Default", tracking=True)
    line_ids = fields.One2many("cmc.cost.configuration.line", "configuration_id", copy=True)
    period_center_ids = fields.Many2many(
        "account.analytic.account", string="Centers Kept as Period Cost", check_company=True, domain="[('cmc_is_period', '=', True)]",
        help="These centers reach no product: they stay below the line of the management profit and loss.",
    )

    @api.constrains("is_default", "company_id")
    def _check_one_default(self):
        for profile in self.filtered("is_default"):
            if self.search_count([("id", "!=", profile.id), ("company_id", "=", profile.company_id.id), ("is_default", "=", True)], limit=1):
                raise ValidationError(self.env._("The company already has a default cost configuration."))

    @api.constrains("line_ids", "period_center_ids")
    def _check_lines(self):
        for profile in self:
            if len(profile.line_ids) != len(set(profile.line_ids.mapped("level"))):
                raise ValidationError(self.env._("Each cost level appears once in a configuration."))
            seen = profile.period_center_ids
            for line in profile.line_ids:
                if line.center_ids & seen:
                    raise ValidationError(self.env._("The center %s is placed twice in the configuration.", (line.center_ids & seen)[0].display_name))
                seen |= line.center_ids

    @api.model
    def _cmc_default_for(self, company):
        """The default profile of a company, created the first time with the six levels of the manual."""
        # why sudo: the profile is born with the company, whoever opens the first run
        profile = self.sudo().search([("company_id", "=", company.id), ("is_default", "=", True)], limit=1)
        if profile:
            return profile
        uses = (
            ("prime", False, self.env._("Inventories, where the criterion asks for direct costs only.")),
            ("conversion", False, self.env._("Compares the efficiency of processes: labour and centers, no materials.")),
            ("industrial", False, self.env._("Inventories of finished products.")),
            ("commercial", "revenue", self.env._("Profitability of a product.")),
            ("full", "industrial", self.env._("Base of the cost-plus price.")),
            ("economic", "full", self.env._("Convenience: profit starts after it.")),
        )
        return self.sudo().create({
            "name": self.env._("Company standard"), "company_id": company.id, "is_default": True,
            "line_ids": [(0, 0, {"level": level, "base": base, "use_note": note}) for level, base, note in uses],
        })


class CmcCostConfigurationLine(models.Model):
    _name = "cmc.cost.configuration.line"
    _description = "Cost Configuration Level"
    _order = "configuration_id, sequence, id"
    _check_company_auto = True

    configuration_id = fields.Many2one("cmc.cost.configuration", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="configuration_id.company_id", store=True, index=True)
    level = fields.Selection(LEVELS, required=True)
    sequence = fields.Integer(compute="_compute_sequence", store=True)
    element_ids = fields.Many2many(
        "cmc.cost.element", string="Direct Natures", check_company=True,
        help="Direct costs of a product with these natures enter at this level. The natures placed nowhere are prime cost.",
    )
    center_ids = fields.Many2many(
        "account.analytic.account", string="Functional Centers", check_company=True, domain="[('cmc_is_period', '=', True)]",
        help="The productive centers enter the industrial cost through their cost pools.",
    )
    base = fields.Selection(
        [("revenue", "Revenue"), *VALUE_BASES, ("industrial", "Industrial cost of sales"), ("full", "Full cost of sales"), ("driver", "Driver")],
        string="Base", help="How the centers, or the figurative costs, of this level reach the products sold.",
    )
    driver_id = fields.Many2one("cmc.cost.driver", string="Driver", check_company=True)
    use_note = fields.Char(string="Declared Use", required=True, translate=True)
    period_natures_confirmed = fields.Boolean(
        string="Period Natures Confirmed", help="A nature that is a period cost, such as interest, normally enters the full cost only.",
    )

    @api.depends("level")
    def _compute_sequence(self):
        order = [level for level, _label in LEVELS]
        for line in self:
            line.sequence = order.index(line.level) if line.level else 0

    @api.constrains("level", "element_ids")
    def _check_figurative(self):
        for line in self:
            if line.level != "economic" and line.element_ids.filtered(lambda element: element.cmc_kind == "figurative"):
                raise ValidationError(self.env._("Figurative costs may enter the economic-technical cost only."))

    @api.constrains("level", "element_ids", "period_natures_confirmed")
    def _check_period_natures(self):
        for line in self.filtered(lambda line: line.level in ("prime", "conversion", "industrial") and not line.period_natures_confirmed):
            period = line.element_ids.filtered(lambda element: element.cmc_cost_timing == "period")
            if period:
                raise ValidationError(self.env._(
                    "%(nature)s is a period cost and normally enters the full cost only: tick Period Natures Confirmed to include it in the %(level)s.",
                    nature=period[0].display_name, level=dict(LEVELS)[line.level].lower(),
                ))

    @api.constrains("level", "center_ids", "base", "driver_id")
    def _check_base(self):
        for line in self:
            if line.center_ids and line.level not in FUNCTIONAL_LEVELS:
                raise ValidationError(self.env._("Functional centers enter from the commercial level up: productive centers use the cost pools."))
            if line.center_ids and not line.base:
                raise ValidationError(self.env._(
                    "Indicate the allocation base of %s or declare it a period cost.", ", ".join(line.center_ids.mapped("display_name")),
                ))
            if line.base == "driver" and not line.driver_id:
                raise ValidationError(self.env._("Indicate the driver of the level."))
            if line.base == "full" and line.level != "economic":
                raise ValidationError(self.env._("The full cost of sales is a base for the figurative costs only."))

    def write(self, vals):
        if "period_natures_confirmed" in vals:
            for line in self:
                # who confirmed, and when, stays on the profile
                line.configuration_id.message_post(body=self.env._(
                    "Period natures in the %(level)s: %(state)s", level=dict(LEVELS)[line.level].lower(),
                    state=self.env._("confirmed") if vals["period_natures_confirmed"] else self.env._("not confirmed"),
                ))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for line in lines.filtered("period_natures_confirmed"):
            line.configuration_id.message_post(body=self.env._("Period natures in the %(level)s: %(state)s", level=dict(LEVELS)[line.level].lower(), state=self.env._("confirmed")))
        return lines
