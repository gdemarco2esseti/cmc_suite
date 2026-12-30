"""FS-0412 US-01 and US-03: the Model 0 from total spending and headcount (Cokins), and the profiled groups of customers."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_utils import month_range, spread

MAX_ACTIVITIES_PER_GROUP = 3
PROFILE_BASES = 3
# level of a prototype activity whose driver does not say one, by the object it serves
LEVEL_OF_CODE = {"A": "batch", "B": "product", "C": "customer", "D": "facility", "E": "batch"}


class CmcAbcPrototype(models.Model):
    _name = "cmc.abc.prototype"
    _inherit = ["cmc.abc.typed"]
    _description = "ABC Rapid Prototype"
    _order = "date_from desc, id desc"
    _check_company_auto = True
    _cmc_system_fields = ("model_id", "total_spending", "warning")

    name = fields.Char(required=True, default=lambda self: self.env._("Rapid Prototype"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    average_salary = fields.Monetary(string="Average Yearly Salary", required=True, help="One salary for everybody, a year.")
    model_id = fields.Many2one("cmc.abc.model", string="Model Version", readonly=True, copy=False, index=True, check_company=True)
    group_ids = fields.One2many("cmc.abc.prototype.group", "prototype_id", string="Work Groups", copy=True)
    registry_headcount = fields.Float(
        string="People in the Registry", compute="_compute_registry_headcount", store=True, readonly=False, precompute=True,
        help="Zero: unknown.")
    warning = fields.Text(readonly=True, copy=False)
    total_cost = fields.Monetary(compute="_compute_totals", store=True)
    object_cost = fields.Monetary(string="Cost of the Objects", compute="_compute_totals", store=True)
    structure_cost = fields.Monetary(compute="_compute_totals", store=True)
    total_spending = fields.Monetary(readonly=True, copy=False, help="Cost base of the company in the period.")
    basis_ids = fields.One2many("cmc.abc.prototype.basis", "prototype_id", string="Bases of Difference", copy=True)
    customer_ids = fields.One2many("cmc.abc.prototype.customer", "prototype_id", string="Customers")
    profile_ids = fields.One2many("cmc.abc.prototype.profile", "prototype_id", string="Profiled Groups")
    volume_driver_id = fields.Many2one("cmc.cost.driver", string="Volume Basis", check_company=True)

    @api.depends("company_id")
    def _compute_registry_headcount(self):
        for prototype in self:
            prototype.registry_headcount = prototype._cmc_registry_headcount()

    def _cmc_registry_headcount(self):
        """People of the company in the period, 0 = unknown. Extension point: the module of the employees gives it."""
        return 0

    @api.depends("group_ids.cost", "group_ids.line_ids.pool_amount", "group_ids.line_ids.ideal_object_code")
    def _compute_totals(self):
        for prototype in self:
            lines = prototype.group_ids.line_ids
            structure = sum(lines.filtered(lambda line: line.ideal_object_code == "D").mapped("pool_amount"))
            prototype.total_cost = sum(prototype.group_ids.mapped("cost"))
            prototype.structure_cost = structure
            prototype.object_cost = sum(lines.mapped("pool_amount")) - structure

    @api.model_create_multi
    def create(self, vals_list):
        prototypes = super().create(vals_list)
        for prototype in prototypes:
            model = self.env["cmc.abc.model"].create({
                "name": self.env._("Model 0 - %s", prototype.date_from.year), "company_id": prototype.company_id.id, "kind": "prototype",
                "date_from": prototype.date_from, "date_to": prototype.date_to,
            })
            # why sudo: the version of the prototype is set by the system (same below for every computed field)
            prototype.sudo().model_id = model
        return prototypes

    def action_compute(self):
        self.check_access("write")
        Survey = self.env["cmc.abc.survey"]
        for prototype in self:
            if not prototype.group_ids.line_ids:
                raise UserError(self.env._("%s has no activity: add the groups of people and their activities first.", prototype.display_name))
            for group in prototype.group_ids:
                lines = group.line_ids
                if len(lines) > MAX_ACTIVITIES_PER_GROUP:
                    raise UserError(self.env._("%s: a prototype takes at most 3 activities a group.", group.name))
                for line in lines:
                    if error := Survey._cmc_share_error(line.percent, prototype.model_id):
                        raise UserError(error)
                total = sum(lines.mapped("percent"))
                if float_compare(total, 100.0, precision_digits=2):
                    raise UserError(self.env._("The shares add up to %(total)s%%: they must be 100%%.", total="%g" % total))
            included, registry = sum(prototype.group_ids.mapped("headcount")), prototype.registry_headcount
            warning = self.env._(
                "The headcount of the prototype is %(included)s people out of %(total)s: some functions are left out.",
                included="%g" % included, total="%g" % registry,
            ) if registry and included < registry else False
            prototype.sudo().write({"total_spending": prototype._cmc_total_spending(), "warning": warning})
        return True

    def _cmc_total_spending(self):
        # why sudo: the one total the prototype is compared with, whatever the user's share of the ledger
        Line = self.env["account.analytic.line"].sudo()
        return Line._cmc_cost_read_group(Domain(Line._cmc_cost_base_domain()) & Domain([
            ("company_id", "=", self.company_id.id), ("date", ">=", self.date_from), ("date", "<=", self.date_to),
        ]))[0][0]

    def action_cmc_build_model(self):
        """One process, one resource and the activities of each group that has a center; again = update."""
        for prototype in self:
            prototype.model_id._cmc_check_controller()
            for group in prototype.group_ids.filtered("center_id"):
                group._cmc_build(prototype.model_id)
        return True

    def action_cmc_generate_groups(self):
        """2 x 2 x 2 intermediate objects, each customer in one of them (DL: the eight stay when pressed again)."""
        self.check_access("write")
        for prototype in self:
            prototype._cmc_generate_groups()
        return True

    def _cmc_generate_groups(self):
        bases = self.basis_ids.sorted("id")
        if len(bases) != PROFILE_BASES or not self.volume_driver_id:
            raise UserError(self.env._("Give the three bases of difference and the volume basis of the groups."))
        # why sudo: the Analyst generates them; intermediate objects are otherwise the Controller's
        Intermediate = self.env["cmc.abc.intermediate"].sudo()
        keys = [frozenset(base.id for bit, base in enumerate(bases) if mask >> bit & 1) for mask in range(2 ** len(bases))]
        found = {frozenset(profile.second_basis_ids.ids): profile for profile in self.profile_ids}
        # why sudo: the groups are written by this action only, on the intermediate objects it has created itself
        Profile = self.env["cmc.abc.prototype.profile"].sudo()
        (self.profile_ids.sudo() - Profile.union(*(found[key] for key in keys if key in found))).unlink()
        missing = [key for key in keys if key not in found]
        if missing:
            names = [" / ".join(base.second_label if base.id in key else base.first_label for base in bases) for key in missing]
            intermediates = Intermediate.create([
                {"name": name, "company_id": self.company_id.id, "cost_object_driver_id": self.volume_driver_id.id} for name in names])
            profiles = Profile.create([
                {"prototype_id": self.id, "name": name, "second_basis_ids": [Command.set(list(key))], "intermediate_id": intermediate.id}
                for key, name, intermediate in zip(missing, names, intermediates)])
            found.update(zip(missing, profiles))
        # why sudo (both writes on intermediates): profile.intermediate_id is set by this action alone, see the profile
        self.profile_ids.intermediate_id.sudo().write({"cost_object_driver_id": self.volume_driver_id.id})
        customers = self.customer_ids
        objects = self.env["cmc.cost.object"]._cmc_ensure_objects(customers.partner_id, company=self.company_id)
        object_of = dict(zip(customers.partner_id.ids, objects.ids))
        by_key = customers.grouped(lambda customer: frozenset(customer.second_basis_ids.ids))
        for key in keys:
            members = by_key.get(key, customers.browse())
            members.sudo().profile_id = found[key]
            found[key].intermediate_id.sudo().member_ids = [Command.set([object_of[c.partner_id.id] for c in members])]


class CmcAbcPrototypeGroup(models.Model):
    _name = "cmc.abc.prototype.group"
    _inherit = ["cmc.abc.typed"]
    _description = "ABC Prototype Work Group"
    _order = "prototype_id, id"
    _check_company_auto = True
    _cmc_system_fields = ("process_id", "resource_id")

    prototype_id = fields.Many2one("cmc.abc.prototype", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="prototype_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    name = fields.Char(required=True)
    headcount = fields.Float(string="People")
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", check_company=True)
    cost = fields.Monetary(compute="_compute_cost", store=True)
    line_ids = fields.One2many("cmc.abc.prototype.line", "group_id", string="Activities", copy=True)
    process_id = fields.Many2one("cmc.abc.activity", string="Process", readonly=True, copy=False, ondelete="set null")
    resource_id = fields.Many2one("cmc.abc.resource", string="Resource", readonly=True, copy=False, ondelete="set null")

    @api.depends("headcount", "prototype_id.average_salary", "prototype_id.date_from", "prototype_id.date_to")
    def _compute_cost(self):
        for group in self:
            prototype = group.prototype_id
            start, end = prototype.date_from, prototype.date_to
            months = len(month_range(start, end)) if start and end and start <= end else 0
            group.cost = group.headcount * prototype.average_salary * months / 12.0

    def _cmc_build(self, model):
        self.ensure_one()
        if any(linked and linked.model_id != model for linked in (self.process_id, self.resource_id, *self.line_ids.activity_id)):
            raise UserError(self.env._("The work group %s points to records outside the model of its prototype.", self.name))
        Activity = self.env["cmc.abc.activity"]
        base = {"model_id": model.id, "company_id": model.company_id.id}
        process_vals = {**base, "name": self.name, "node_type": "process"}
        if self.process_id:
            self.process_id.write({"name": self.name})
        else:
            self.sudo().process_id = Activity.create({**process_vals, "code": "PRO-G%s" % self.id})
        resource_vals = {"name": self.name, "center_id": self.center_id.id, "headcount": self.headcount}
        if self.resource_id:
            self.resource_id.write(resource_vals)
        else:
            self.sudo().resource_id = self.env["cmc.abc.resource"].create({**base, **resource_vals, "code": "PRO-R%s" % self.id})
        new = []
        for line in self.line_ids:
            facility = line.ideal_object_code == "D"
            vals = {
                **base, "name": line.name, "node_type": "activity", "process_id": self.process_id.id, "center_id": self.center_id.id,
                "activity_type": "primary", "ideal_object_code": line.ideal_object_code,
                "cost_level": "facility" if facility else line.driver_id.cmc_abc_level or LEVEL_OF_CODE[line.ideal_object_code],
                "driver_id": False if facility else line.driver_id.id,
            }
            if line.activity_id:
                line.activity_id.write(vals)
            else:
                new.append((line, {**vals, "code": "PRO-A%s" % line.id}))
        for (line, _vals), activity in zip(new, Activity.create([vals for _line, vals in new])):
            line.sudo().activity_id = activity


class CmcAbcPrototypeLine(models.Model):
    _name = "cmc.abc.prototype.line"
    _inherit = ["cmc.abc.typed"]
    _description = "ABC Prototype Activity"
    _order = "group_id, id"
    _check_company_auto = True
    _cmc_system_fields = ("activity_id",)

    group_id = fields.Many2one("cmc.abc.prototype.group", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="group_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    name = fields.Char(required=True)
    percent = fields.Float(string="Share of Time (%)", aggregator=None)
    ideal_object_code = fields.Selection(selection="_selection_ideal_object_code", string="Object Served", required=True)
    driver_id = fields.Many2one("cmc.cost.driver", string="Activity Driver", check_company=True)
    driver_qty = fields.Float(string="Estimated Quantity", aggregator=None)
    pool_amount = fields.Monetary(string="Pool", compute="_compute_pool_amount", store=True)
    rate = fields.Float(min_display_digits=2, digits=(16, 6), compute="_compute_rate", store=True, aggregator=None)
    warning = fields.Text(compute="_compute_warning")
    activity_id = fields.Many2one("cmc.abc.activity", readonly=True, copy=False, ondelete="set null")

    @api.model
    def _selection_ideal_object_code(self):
        return self.env["cmc.abc.activity"]._fields["ideal_object_code"]._description_selection(self.env)

    @api.depends("percent", "group_id.cost", "group_id.line_ids.percent")
    def _compute_pool_amount(self):
        for group, lines in self.grouped("group_id").items():
            shares = {line: line.percent for line in group.line_ids}
            rounding = group.currency_id.rounding or 0.01
            # a whole group gives its cost to the cent
            pools = spread(group.cost, shares, rounding) if not float_compare(sum(shares.values()), 100.0, precision_digits=2) else {
                line: group.cost * share / 100.0 for line, share in shares.items()}
            for line in lines:
                line.pool_amount = pools.get(line, 0.0)

    @api.depends("pool_amount", "driver_qty", "ideal_object_code")
    def _compute_rate(self):
        for line in self:
            line.rate = line.pool_amount / line.driver_qty if line.driver_qty and line.ideal_object_code != "D" else 0.0

    @api.depends("name")
    @api.depends_context("lang")
    def _compute_warning(self):
        for line in self:
            line.warning = self.env["cmc.abc.activity"]._cmc_prototype_advice(line.name)


class CmcAbcPrototypeBasis(models.Model):
    _name = "cmc.abc.prototype.basis"
    _description = "ABC Prototype Basis of Difference"
    _order = "prototype_id, id"

    prototype_id = fields.Many2one("cmc.abc.prototype", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="prototype_id.company_id", store=True, index=True)
    name = fields.Char(required=True)
    first_label = fields.Char(string="First Extreme", required=True)
    second_label = fields.Char(string="Second Extreme", required=True)


class CmcAbcPrototypeCustomer(models.Model):
    _name = "cmc.abc.prototype.customer"
    _inherit = ["cmc.abc.typed"]
    _description = "ABC Prototype Customer"
    _order = "prototype_id, id"
    _cmc_system_fields = ("profile_id",)

    prototype_id = fields.Many2one("cmc.abc.prototype", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="prototype_id.company_id", store=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Customer", required=True, index=True)
    second_basis_ids = fields.Many2many("cmc.abc.prototype.basis", string="At the Second Extreme")
    profile_id = fields.Many2one("cmc.abc.prototype.profile", string="Group", readonly=True, copy=False, ondelete="set null")

    _partner_uniq = models.Constraint("UNIQUE(prototype_id, partner_id)", "A customer is listed once in a prototype.")


class CmcAbcPrototypeProfile(models.Model):
    _name = "cmc.abc.prototype.profile"
    _description = "ABC Prototype Profiled Group"
    _order = "prototype_id, id"

    prototype_id = fields.Many2one("cmc.abc.prototype", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="prototype_id.company_id", store=True, index=True)
    name = fields.Char(required=True)
    second_basis_ids = fields.Many2many("cmc.abc.prototype.basis", string="At the Second Extreme")
    intermediate_id = fields.Many2one(
        "cmc.abc.intermediate", string="Intermediate Object", required=True, readonly=True, ondelete="cascade")

    @api.constrains("intermediate_id", "prototype_id")
    def _check_intermediate_company(self):
        # why sudo: the company of an object of another company is what is being checked
        if self.sudo().filtered(lambda profile: profile.intermediate_id.company_id != profile.prototype_id.company_id):
            raise ValidationError(self.env._("The intermediate object belongs to another company."))

    def _cmc_check_system(self):
        """The groups decide which objects receive cost: Generate alone writes them."""
        if not self.env.su:
            raise UserError(self.env._("The results of a prototype are computed, not typed."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_system()
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_check_system()
        return super().write(vals)

    def unlink(self):
        self._cmc_check_system()
        return super().unlink()


class CmcAbcIntermediate(models.Model):
    _inherit = "cmc.abc.intermediate"

    member_ids = fields.Many2many(
        "cmc.cost.object", "cmc_abc_intermediate_member_rel", "intermediate_id", "cost_object_id", string="Members",
        help="The only objects it passes cost to. Empty: every object with a quantity of its driver.")


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    def _cmc_intermediate_members(self):
        families = super()._cmc_intermediate_members()
        # a profiled group without customers passes cost to nobody, not to everybody
        domain = Domain("company_id", "=", self.company_id.id)
        Intermediate = self.env["cmc.abc.intermediate"]
        profiled = self.env["cmc.abc.prototype.profile"].search(domain).intermediate_id
        for intermediate in Intermediate.search(domain & Domain("member_ids", "!=", False)) | profiled:
            families[intermediate.cost_object_id.id] = set(intermediate.member_ids.ids)
        return families
