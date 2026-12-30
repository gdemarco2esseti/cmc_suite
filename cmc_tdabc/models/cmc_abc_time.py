"""FS-0406: resource groups with their cost per minute of practical capacity, shares of the hybrid model, time equations and terms."""
import ast
from datetime import date, datetime, time, timedelta

from pytz import timezone

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import formatLang

from odoo.addons.cmc_abc.models.cmc_abc_document import OBJECT_MODELS
from odoo.addons.cmc_abc.models.cmc_abc_extend import ABC_COPY
from odoo.addons.cmc_base.models.cmc_utils import month_range

# why: the validation of a time moves through its action only; an object() cannot travel over RPC
VALIDATING = object()
NUMBER_TYPES = ("integer", "float", "monetary", "one2many", "many2many")
ORIGINS = [("estimate", "Estimate"), ("timesheet", "Timesheet"), ("interval", "Recorded work intervals"), ("event_log", "Event log")]


class CmcAbcTimeGroup(models.Model):
    _name = "cmc.abc.time.group"
    _description = "TDABC Resource Group"
    _order = "model_id, name, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    model_id = fields.Many2one("cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id", store=True, precompute=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    resource_ids = fields.One2many("cmc.abc.resource", "time_group_id", string="Resources")
    unit_count = fields.Float(
        string="Units", compute="_compute_unit_count", store=True, readonly=False, copy=True, help="People or machines that supply the capacity.")
    calendar_id = fields.Many2one("resource.calendar", string="Working Calendar", check_company=True)
    theoretical_minutes = fields.Float(
        string="Theoretical Minutes per Unit and Month", compute="_compute_theoretical_minutes", store=True, readonly=False,
        precompute=True, copy=True)
    practical_percent = fields.Float(
        string="Practical (%)", compute="_compute_practical_percent", store=True, readonly=False, precompute=True, copy=True)
    practical_minutes = fields.Float(string="Practical Minutes per Month", compute="_compute_practical_minutes", store=True)
    # why groups: the Responsible reads the groups of his centres, not what they cost (their resources may be of other centres)
    rate = fields.Float(string="Cost per Minute", compute="_compute_rate", digits=(16, 6), groups="cmc_base.group_cmc_direction")
    hourly_rate = fields.Float(string="Cost per Hour", compute="_compute_rate", digits=(16, 4), groups="cmc_base.group_cmc_direction")
    standard_cost = fields.Monetary(
        string="Standard Cost per Month", help="Empty: the actual cost of the resources.", groups="cmc_base.group_cmc_direction")
    responsibility_id = fields.Many2one(
        "cmc.responsibility.center", string="Owner of the Unused Capacity", required=True, check_company=True, index=True)
    equation_ids = fields.One2many("cmc.abc.time.equation", "group_id", string="Time Equations")
    share_ids = fields.One2many("cmc.abc.time.share", "group_id", string="Activities at Percent", copy=True)

    # why not related: empty on a new record, the check_company lookups would answer "No records"
    @api.depends("model_id.company_id")
    def _compute_company_id(self):
        for group in self:
            group.company_id = group.model_id.company_id or self.env.company

    @api.depends("resource_ids.headcount")
    def _compute_unit_count(self):
        for group in self:
            # a proposal: what the Controller typed stays
            group.unit_count = group.unit_count or sum(group.resource_ids.mapped("headcount"))

    @api.depends("calendar_id", "model_id")
    def _compute_theoretical_minutes(self):
        for group in self:
            version, calendar = group.model_id, group.calendar_id
            if not (calendar and version.date_from and version.date_to):
                group.theoretical_minutes = group.theoretical_minutes
                continue
            zone = timezone(calendar.tz or "UTC")
            start = zone.localize(datetime.combine(version.date_from, time.min))
            end = zone.localize(datetime.combine(version.date_to + timedelta(days=1), time.min))
            hours = calendar.get_work_hours_count(start, end)
            group.theoretical_minutes = hours * 60.0 / len(month_range(version.date_from, version.date_to))

    @api.depends("company_id")
    def _compute_practical_percent(self):
        for group in self:
            group.practical_percent = group.company_id.cmc_practical_capacity_percent

    @api.depends("unit_count", "theoretical_minutes", "practical_percent")
    def _compute_practical_minutes(self):
        for group in self:
            group.practical_minutes = group.unit_count * group.theoretical_minutes * group.practical_percent / 100.0

    def _cmc_rate(self):
        """Unrounded cost of one minute: the standard cost of a month, else the actual one over the validity of the version."""
        self.ensure_one()
        if not self.practical_minutes:
            return 0.0
        cost = self.standard_cost
        if not cost and self.model_id.date_from:
            cost = sum(self.resource_ids.mapped("period_cost")) / len(month_range(self.model_id.date_from, self.model_id.date_to))
        return cost / self.practical_minutes

    @api.depends("standard_cost", "practical_minutes", "resource_ids")
    def _compute_rate(self):
        for group in self:
            group.rate = group._cmc_rate()
            group.hourly_rate = group._cmc_rate() * 60.0

    @api.constrains("model_id")
    def _check_version_of_the_resources(self):
        for group in self.with_context(active_test=False):  # an archived resource comes back with its old version
            others = [record.name for record in (*group.resource_ids, *(group.equation_ids.activity_id | group.share_ids.activity_id)) if record.model_id != group.model_id]
            if others:
                raise ValidationError(self.env._(
                    "%(group)s: these resources and activities of the group belong to another model version, also the archived ones. "
                    "Remove them before changing the version: %(names)s", group=group.name, names=", ".join(others)))

    @api.constrains("practical_percent", "unit_count", "theoretical_minutes", "standard_cost")
    def _check_capacity(self):
        for group in self:
            if not 0.0 <= group.practical_percent <= 100.0 or min(group.unit_count, group.theoretical_minutes, group.standard_cost) < 0:
                raise ValidationError(self.env._(
                    "%s: units, minutes and cost cannot be negative; the practical percentage is between 0 and 100.", group.name))

    @api.model_create_multi
    def create(self, vals_list):
        groups = super().create(vals_list)
        if self.env.context.get("cmc_abc_copy") is not ABC_COPY:
            groups.model_id._cmc_check_editable()
        return groups

    def write(self, vals):
        self.model_id._cmc_check_editable()
        res = super().write(vals)
        if "model_id" in vals:
            self.model_id._cmc_check_editable()
        return res

    def unlink(self):
        self.model_id._cmc_check_editable()
        return super().unlink()


class CmcAbcTimeShare(models.Model):
    _name = "cmc.abc.time.share"
    _description = "TDABC Activity at Percent of a Group"
    _order = "group_id, id"
    _check_company_auto = True

    group_id = fields.Many2one("cmc.abc.time.group", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="group_id.company_id", store=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade", index=True, check_company=True)
    percent = fields.Float(string="Share of the Practical Capacity (%)", required=True)

    _activity_uniq = models.Constraint("UNIQUE(group_id, activity_id)", "An activity takes one share of a group.")

    @api.constrains("group_id", "activity_id", "percent")
    def _check_share(self):
        for share in self:
            if share.activity_id.model_id != share.group_id.model_id:
                raise ValidationError(self.env._("The group and the activity belong to the same model version."))
        for group in self.group_id:
            percents = group.share_ids.mapped("percent")
            if min(percents, default=0.0) < 0 or sum(percents) > 100.0:
                raise ValidationError(self.env._("%s: the activities at percent take between 0 and 100%% of the group.", group.name))

    @api.model_create_multi
    def create(self, vals_list):
        shares = super().create(vals_list)
        if self.env.context.get("cmc_abc_copy") is not ABC_COPY:
            shares.group_id.model_id._cmc_check_editable()
        return shares

    def write(self, vals):
        self.group_id.model_id._cmc_check_editable()
        res = super().write(vals)
        if "group_id" in vals:
            self.group_id.model_id._cmc_check_editable()
        return res

    def unlink(self):
        self.group_id.model_id._cmc_check_editable()
        return super().unlink()


class CmcAbcTimeEquation(models.Model):
    _name = "cmc.abc.time.equation"
    _inherit = ["cmc.abc.time.reader"]
    _description = "TDABC Time Equation"
    _order = "activity_id, date_from NULLS FIRST, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade", index=True, check_company=True)
    model_id = fields.Many2one(related="activity_id.model_id", store=True, precompute=True, index=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id", store=True, precompute=True, index=True)
    group_id = fields.Many2one("cmc.abc.time.group", string="Resource Group", index=True, check_company=True, ondelete="restrict")
    group_rate = fields.Float(
        string="Cost per Minute of the Group", related="group_id.rate", digits=(16, 6), groups="cmc_base.group_cmc_direction")
    document_model = fields.Selection(required=True)
    object_path = fields.Char(string="Path to the Cost Object", required=True, help="E.g. partner_id or order_line.product_id.")
    base_minutes = fields.Float(string="Base Time (min)")
    term_ids = fields.One2many("cmc.abc.time.term", "equation_id", string="Terms", copy=True)
    version = fields.Integer(default=1, readonly=True)
    # empty: no limit. The dates only tell two versions of an equation apart: the year belongs to the model version, and a copy moves it
    date_from = fields.Date(string="Valid From", help="Empty: from the start.")
    date_to = fields.Date(string="Valid To", help="Empty: with no end.")
    previous_id = fields.Many2one("cmc.abc.time.equation", string="Previous Version", readonly=True, copy=False, index=True)
    base_source = fields.Selection(ORIGINS, string="Origin of the Base Time", required=True, default="estimate")
    base_source_date = fields.Date(string="Dated", default=fields.Date.context_today)
    base_source_user_id = fields.Many2one("res.users", string="Given by", default=lambda self: self.env.user)
    validated_on = fields.Date(readonly=True, copy=False)
    validated_by_id = fields.Many2one("res.users", string="Validated by", readonly=True, copy=False)
    # the "Try on a document" box of the form
    try_document = fields.Reference(selection="_cmc_document_models", string="Try on a Document", store=False)
    try_result = fields.Char(compute="_compute_try_result")

    # text for who has no use for technical names (Responsible, Direction)
    date_field_label = fields.Char(string="Reference Date Field", compute="_compute_path_labels")
    object_path_label = fields.Char(string="Cost Object Field", compute="_compute_path_labels")

    @api.depends("activity_id.company_id")
    def _compute_company_id(self):
        for equation in self:
            equation.company_id = equation.activity_id.company_id or self.env.company

    @api.depends("name", "version")
    def _compute_display_name(self):
        for equation in self:
            equation.display_name = "%s v%s" % (equation.name, equation.version) if equation.version > 1 else equation.name

    @api.depends("document_model", "date_field", "object_path")
    @api.depends_context("lang")
    def _compute_path_labels(self):
        for equation in self:
            equation.date_field_label = equation._cmc_path_label(equation.document_model, equation.date_field)
            equation.object_path_label = equation._cmc_path_label(equation.document_model, equation.object_path)

    @api.depends("try_document", "base_minutes", "term_ids", "group_id")
    def _compute_try_result(self):
        for equation in self:
            document = equation.try_document
            equation.try_result = False
            if document and document._name == equation.document_model and document.has_access("read"):
                result = equation._cmc_try(document)
                equation.try_result = self.env._(
                    "%(minutes)s min · %(cost)s", minutes="%g" % result["minutes"],
                    cost=formatLang(self.env, result["cost"], currency_obj=equation.company_id.currency_id))

    @api.constrains("base_minutes", "term_ids", "active")
    def _check_time(self):
        for equation in self:
            minutes = equation.term_ids.mapped("minutes")
            if min([equation.base_minutes, *minutes]) < 0:
                raise ValidationError(self.env._("The minutes of a term cannot be negative."))
            if equation.active and not (equation.base_minutes > 0 or any(minutes)):
                raise ValidationError(self.env._("The equation produces no time: add a base time or a term."))

    @api.constrains("activity_id", "group_id", "active", "document_model", "date_from", "date_to")
    def _check_links(self):
        for equation in self:
            if not equation.activity_id.model_id:
                raise ValidationError(self.env._("%s: a time equation belongs to an activity of a model version.", equation.name))
            if equation.group_id and equation.group_id.model_id != equation.activity_id.model_id:
                raise ValidationError(self.env._("The group and the activity belong to the same model version."))
            if not equation.active:
                continue
            if not equation.group_id:
                raise ValidationError(self.env._("%s: choose the resource group that supplies the time.", equation.name))
            start, end = equation._cmc_validity()
            if start > end:
                raise ValidationError(self.env._("%s: the validity ends before it starts.", equation.name))
            if self.search_count([
                ("id", "!=", equation.id), ("activity_id", "=", equation.activity_id.id), ("document_model", "=", equation.document_model),
                *equation._cmc_valid_domain(start, end),
            ], limit=1):
                raise ValidationError(self.env._("%s: the activity already has an equation on this document in the period.", equation.name))

    @api.constrains("document_model", "object_path")
    def _check_object_path(self):
        for equation in self:
            field = equation._cmc_walk_field(equation._cmc_document_env(), equation.object_path, to_one=False)
            if not field or not field.relational or field.comodel_name not in OBJECT_MODELS:
                raise ValidationError(self.env._(
                    "The path to the cost object is not valid: end it on a product, a partner, a project, a sales team or a sales order."))

    # ---- lock and validation -------------------------------------------------

    def _cmc_validity(self):
        self.ensure_one()
        return self.date_from or date.min, self.date_to or date.max

    @api.model
    def _cmc_valid_domain(self, start, end):
        """The equations valid on at least one day between the two."""
        return (Domain("date_from", "=", False) | Domain("date_from", "<=", end)) & (Domain("date_to", "=", False) | Domain("date_to", ">=", start))

    def _cmc_check_unread(self):
        """An equation valid in the period of a confirmed run of its version does not move."""
        if not self or self.env.context.get("cmc_abc_copy") is ABC_COPY:
            return
        # why sudo: a confirmed run of anybody locks the times it read
        runs = self.env["cmc.abc.run"].sudo().search_fetch(
            [("cmc_confirmed", "=", True), ("model_id", "in", self.model_id.ids)], ["model_id", "date_from", "date_to"])
        for equation in self:
            start, end = equation._cmc_validity()
            if any(run.model_id == equation.model_id and run.date_from <= end and run.date_to >= start for run in runs):
                raise UserError(self.env._("Equation used in confirmed runs: create a new version."))

    def _cmc_drop_validation(self):
        self.filtered("validated_on").with_context(cmc_time_validating=VALIDATING).write({"validated_on": False, "validated_by_id": False})

    @api.model_create_multi
    def create(self, vals_list):
        equations = super().create(vals_list)
        # checked on the records: a default_validated_on in the context fills vals only inside super()
        if any(equation.validated_on or equation.validated_by_id for equation in equations):
            raise UserError(self.env._("A time is validated with Validate only."))
        equations._cmc_check_unread()
        return equations

    def write(self, vals):
        # the "Try on a document" box only reads: saving the form with it must neither write nor hit the lock
        vals = {fname: value for fname, value in vals.items() if fname != "try_document"}
        if not vals:
            return True
        if self.env.context.get("cmc_time_validating") is VALIDATING:
            return super().write(vals)
        if {"validated_on", "validated_by_id"} & vals.keys():
            raise UserError(self.env._("A time is validated with Validate only."))
        self.check_access("write")
        self._cmc_check_unread()
        changed = self.filtered(lambda e: "base_minutes" in vals and e.base_minutes != vals["base_minutes"])
        res = super().write(vals)
        self._cmc_check_unread()
        changed._cmc_drop_validation()
        return res

    def unlink(self):
        self.check_access("unlink")
        self._cmc_check_unread()
        # undoing a version gives its period back to the one before
        ends = {}
        for equation in self.sorted("version", reverse=True):  # the latest first: a chain is undone link by link
            end, previous = ends.pop(equation, equation.date_to), equation.previous_id
            if previous and equation.date_from and previous.date_to == equation.date_from - timedelta(days=1):
                ends[previous] = end
        res = super().unlink()
        for previous, end in ends.items():
            previous.with_context(cmc_abc_copy=ABC_COPY).date_to = end
        return res

    def action_cmc_validate(self):
        """The Responsible validates the times of the activities of his centres."""
        self.check_access("read")
        if not self.env.user.has_group("cmc_base.group_cmc_manager") and any(
            equation.activity_id.center_id not in self.env.user.cmc_perimeter_center_ids for equation in self
        ):
            raise AccessError(self.env._("You validate the times of the activities of your centres only."))
        # why sudo: the Responsible has no write right on the equations, this stamp is all he writes
        self.sudo().with_context(cmc_time_validating=VALIDATING).write(
            {"validated_on": fields.Date.context_today(self), "validated_by_id": self.env.uid})
        return True

    def action_cmc_new_version(self, date_from=None):
        """The next version from ``date_from``; this one ends the day before."""
        self.ensure_one()
        self.check_access("create")
        date_from = fields.Date.to_date(date_from or fields.Date.context_today(self))
        if not (self.date_from or self.model_id.date_from) < date_from <= (self.date_to or self.model_id.date_to):
            raise UserError(self.env._("A new version starts inside the validity of the current one, after its first day."))
        # why sudo: a confirmed run of anybody keeps its period
        if self.env["cmc.abc.run"].sudo().search_count(
                [("cmc_confirmed", "=", True), ("model_id", "=", self.model_id.id), ("date_to", ">=", date_from)], limit=1):
            raise UserError(self.env._("A new version starts after the periods of the confirmed runs."))
        vals = self.copy_data()[0]
        vals.update(date_from=date_from, date_to=self.date_to, version=self.version + 1, previous_id=self.id)
        self.with_context(cmc_abc_copy=ABC_COPY).date_to = date_from - timedelta(days=1)
        new = self.create([vals])
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": new.id, "view_mode": "form"}

    # ---- evaluation -----------------------------------------------------------

    def _cmc_evaluate(self, documents):
        """{document id: {"minutes", "terms": [{"name", "minutes"}]}}: the base time first, then the terms that gave time."""
        self.ensure_one()
        documents = documents.sudo()  # why sudo: as for the reader; the type and the fields of the terms are checked at save
        base = [{"name": self.env._("Base time"), "minutes": self.base_minutes}] if self.base_minutes else []
        found = {document.id: list(base) for document in documents}
        for term in self.term_ids:
            for doc_id, minutes in term._cmc_minutes(documents).items():
                if minutes:
                    found[doc_id].append({"name": term.name, "minutes": round(minutes, 6)})
        return {doc_id: {"minutes": round(sum(t["minutes"] for t in terms), 6), "terms": terms} for doc_id, terms in found.items()}

    def _cmc_try(self, document):
        self.ensure_one()
        result = self._cmc_evaluate(document)[document.id]
        return {**result, "cost": self.company_id.currency_id.round(result["minutes"] * self.group_id._cmc_rate())}


class CmcAbcTimeTerm(models.Model):
    _name = "cmc.abc.time.term"
    _description = "TDABC Time Equation Term"
    _order = "equation_id, id"
    _check_company_auto = True

    equation_id = fields.Many2one("cmc.abc.time.equation", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="equation_id.company_id", store=True, index=True)
    name = fields.Char(string="Description", required=True)
    # for the field and domain pickers of the term form
    document_model = fields.Selection(related="equation_id.document_model", string="Document Type")
    kind = fields.Selection(
        [("quantity", "Minutes per unit"), ("condition", "Minutes if a condition holds"), ("characteristic", "Characteristic of the object")],
        required=True, default="quantity",
    )
    minutes = fields.Float(required=True)
    quantity_path = fields.Char(string="Quantity", help="A number of the document, or a list of rows to count (e.g. move_ids).")
    condition_domain = fields.Char(string="Condition")
    characteristic_id = fields.Many2one("cmc.tdabc.characteristic", check_company=True, ondelete="restrict")
    source = fields.Selection(ORIGINS, string="Origin", required=True, default="estimate")
    source_date = fields.Date(string="Dated", default=fields.Date.context_today)
    source_user_id = fields.Many2one("res.users", string="Given by", default=lambda self: self.env.user)
    quantity_label = fields.Char(string="Counted Field", compute="_compute_labels")
    condition_label = fields.Char(string="Condition in Words", compute="_compute_labels")

    @api.depends("equation_id.document_model", "quantity_path", "condition_domain")
    @api.depends_context("lang")
    def _compute_labels(self):
        for term in self:
            equation = term.equation_id
            term.quantity_label = equation._cmc_path_label(equation.document_model, term.quantity_path)
            term.condition_label = equation._cmc_condition_label(equation.document_model, term.condition_domain)

    @api.constrains("equation_id", "kind", "minutes", "quantity_path", "condition_domain", "characteristic_id")
    def _check_term(self):
        self.equation_id._check_time()
        for term in self:
            equation = term.equation_id
            model = equation._cmc_document_env()
            missing = self.env._(
                "The condition uses an information that the document %s does not have.",
                dict(equation._cmc_document_models())[equation.document_model])
            if term.kind == "quantity":
                field = equation._cmc_walk_field(model, term.quantity_path)
                if not field or field.type not in NUMBER_TYPES:
                    raise ValidationError(missing)
            elif term.kind == "condition":
                try:
                    domain = ast.literal_eval((term.condition_domain or "").strip())
                    if not isinstance(domain, list) or not equation._cmc_domain_allowed(model, domain):
                        raise ValueError(term.condition_domain)
                    Domain(domain).validate(model.sudo())
                except (ValueError, SyntaxError, TypeError, KeyError, AssertionError, NotImplementedError) as error:
                    raise ValidationError(missing) from error
            elif not term.characteristic_id:
                raise ValidationError(self.env._("%s: choose the characteristic.", term.name))

    def _cmc_minutes(self, documents):
        """{document id: minutes the term gives}; ``documents`` in sudo, read in batch."""
        self.ensure_one()
        equation = self.equation_id
        if self.kind == "condition":
            matched = documents.filtered_domain(ast.literal_eval(self.condition_domain.strip()))
            return dict.fromkeys(matched.ids, self.minutes)
        result = {}
        for document in documents:
            if self.kind == "quantity":
                value = equation._cmc_value(document, self.quantity_path)
                result[document.id] = self.minutes * (len(value) if isinstance(value, models.BaseModel) else value)
                continue
            records = equation._cmc_path_records(document, equation.object_path)
            values = []
            for record in records:
                owner = record.product_tmpl_id if record._name == "product.product" else record
                if "tdabc_char_value_ids" in owner._fields:
                    values += [sum(owner.tdabc_char_value_ids.filtered(
                        lambda v: v.characteristic_id == self.characteristic_id
                        and v.company_id.id in (False, equation.company_id.id)).mapped("value"))]
            result[document.id] = self.minutes * sum(values) / len(values) if values else 0.0
        return result

    @api.model_create_multi
    def create(self, vals_list):
        terms = super().create(vals_list)
        terms.equation_id._cmc_check_unread()
        if self.env.context.get("cmc_abc_copy") is not ABC_COPY:
            terms.equation_id._cmc_drop_validation()
        return terms

    def write(self, vals):
        self.check_access("write")
        self.equation_id._cmc_check_unread()
        changed = self.filtered(lambda t: "minutes" in vals and t.minutes != vals["minutes"]).equation_id
        res = super().write(vals)
        self.equation_id._cmc_check_unread()
        changed._cmc_drop_validation()
        return res

    def unlink(self):
        self.check_access("unlink")
        equations = self.equation_id
        equations._cmc_check_unread()
        res = super().unlink()
        equations._check_time()
        equations._cmc_drop_validation()
        return res


class CmcAbcResource(models.Model):
    _inherit = "cmc.abc.resource"

    time_group_id = fields.Many2one(
        "cmc.abc.time.group", string="Time Group", index=True, copy=False, ondelete="set null", check_company=True,
        help="Its cost makes the cost per minute of the group instead of going through resource drivers.")

    @api.constrains("time_group_id", "model_id")
    def _check_time_group(self):
        for resource in self:
            if resource.time_group_id and resource.time_group_id.model_id != resource.model_id:
                raise ValidationError(self.env._("A resource and its time group belong to the same model version."))


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    time_group_ids = fields.One2many("cmc.abc.time.group", "model_id", string="Time Groups")

    def _cmc_activities_without_driver(self):
        equations = self.env["cmc.abc.time.equation"].search([("model_id", "in", self.ids)])
        return super()._cmc_activities_without_driver() | equations.activity_id

    def action_cmc_approve(self):
        self._cmc_check_controller()
        empty = self.filtered(lambda m: m.state == "draft").time_group_ids.filtered(lambda g: not g.resource_ids)
        if empty:
            raise UserError(self.env._("These resource groups have no resource: %s", ", ".join(empty.mapped("name"))))
        return super().action_cmc_approve()

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        self = self.with_context(active_test=False)
        copy = target.with_context(active_test=False)
        activity_of = {a.origin_id.id: a.id for a in copy.env["cmc.abc.activity"].search([("model_id", "=", target.id)])}
        resources = {r.code: r for r in copy.env["cmc.abc.resource"].search([("model_id", "=", target.id)])}
        groups = self.env["cmc.abc.time.group"].search([("model_id", "=", self.id)])
        new_groups = copy.env["cmc.abc.time.group"].create(
            [dict(vals, model_id=target.id, share_ids=[]) for vals in groups.copy_data()])
        group_of = dict(zip(groups.ids, new_groups.ids))
        for group, new_group in zip(groups, new_groups):
            copy.env["cmc.abc.resource"].union(*(resources[r.code] for r in group.resource_ids)).time_group_id = new_group
            new_group.unit_count = group.unit_count  # the proposal from the headcount must not win over what was typed
        copy.env["cmc.abc.time.share"].create([
            {"group_id": group_of[share.group_id.id], "activity_id": activity_of[share.activity_id.id], "percent": share.percent}
            for share in groups.share_ids])
        equations = self.env["cmc.abc.time.equation"].search([("model_id", "=", self.id)])
        new_equations = copy.env["cmc.abc.time.equation"].create([
            dict(vals, activity_id=activity_of[equation.activity_id.id], group_id=group_of.get(equation.group_id.id, False),
                 term_ids=[Command.create(term) for term in equation.term_ids.copy_data(default={"equation_id": False})])
            for equation, vals in zip(equations, equations.copy_data())])
        self._cmc_copy_measures(copy, activity_of, dict(zip(equations, new_equations)))

    def _cmc_copy_measures(self, target, activity_of, equation_of):
        measures = self.env["cmc.abc.time.measure"].search([("model_id", "=", self.id)])
        vals_list = []
        for measure, vals in zip(measures, measures.copy_data()):
            equation = equation_of.get(measure.equation_id, target.env["cmc.abc.time.equation"])
            term = target.env["cmc.abc.time.term"]
            if measure.term_id:
                term = equation.term_ids[list(measure.equation_id.term_ids.ids).index(measure.term_id.id)]
            process = measure.process_id
            vals_list.append(dict(
                vals, model_id=target.id, activity_id=activity_of.get(measure.activity_id.id, False),
                process_id=activity_of.get(process.id, False), equation_id=equation.id, term_id=term.id))
        target.env["cmc.abc.time.measure"].create(vals_list)

    def action_cmc_load_sample(self):
        res = super().action_cmc_load_sample()
        self._cmc_load_time_sample()
        return res

    def _cmc_load_time_sample(self):
        """The archived examples of FS-0406 / FS-0407, for the installed documents, once per version."""
        activities = {a.code: a.id for a in self.with_context(active_test=False).activity_ids}
        Equation = self.env["cmc.abc.time.equation"].with_context(active_test=False)
        if "stock.picking" in self.env and "S-16" in activities and not Equation.search_count([("model_id", "=", self.id)], limit=1):
            Equation.create({
                "name": self.env._("Fulfil the order"), "active": False, "activity_id": activities["S-16"],
                "document_model": "stock.picking", "document_domain": "[('state', '=', 'done')]", "date_field": "date_done",
                "object_path": "partner_id", "base_minutes": 5.0, "term_ids": [
                    Command.create({"name": self.env._("per row"), "kind": "quantity", "minutes": 1.5, "quantity_path": "move_ids"}),
                    Command.create({"name": self.env._("dangerous goods"), "kind": "condition", "minutes": 8.5,
                                    "condition_domain": "[('move_ids.product_id.categ_id.name', 'ilike', 'Dangerous')]"}),
                    Command.create({"name": self.env._("abroad"), "kind": "condition", "minutes": 3.0,
                                    "condition_domain": "[('partner_id.country_id.code', '!=', 'IT')]"}),
                ],
            })
        Measure = self.env["cmc.abc.time.measure"].with_context(active_test=False)
        existing = set(Measure.search([("model_id", "=", self.id)]).mapped("document_model"))
        history = {"source": "event_log", "start_event": "previous_same_user", "end_event": "enter", "end_field": "state"}
        calendar = self.company_id.resource_calendar_id.id
        samples = [
            ("mrp.workorder", "S-12", {"name": self.env._("Set up the machine"), "source": "interval", "minutes_field": "duration",
                                       "date_field": "date_finished"}),
            ("account.move", "S-18", {"name": self.env._("Register the vendor bill"), **history, "end_value": "posted",
                                      "date_field": "invoice_date"}),
            ("stock.picking", "S-16", {"name": self.env._("Deliveries: ready to done"), **history, "start_event": "enter",
                                       "start_field": "state", "start_value": "assigned", "end_value": "done", "date_field": "date_done"}),
            ("sale.order", "P-04", {"name": self.env._("Quotation sent to confirmed"), **history, "start_event": "enter",
                                    "start_field": "state", "start_value": "sent", "end_value": "sale", "date_field": "date_order",
                                    "result_type": "lead", "calendar_id": calendar}),
            ("project.task", "S-17", {"name": self.env._("Time per stage of the tasks"), **history, "end_event": "leave",
                                      "end_field": "stage_id", "date_field": "create_date"}),
            ("crm.lead", "S-06", {"name": self.env._("Time per stage of the opportunities"), **history, "end_event": "leave",
                                  "end_field": "stage_id", "date_field": "create_date"}),
        ]
        Measure.create([
            {"model_id": self.id, "active": False, "document_model": model,
             **({"process_id": activities[code]} if vals.get("result_type") == "lead" else {"activity_id": activities[code]}), **vals}
            for model, code, vals in samples if model in self.env and model not in existing and code in activities
        ])
