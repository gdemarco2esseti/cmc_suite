"""FS-0308 - dropping a product, family, customer, channel or group of markets (``h6_common`` §2)."""

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_margin_run import DIMENSION_MODELS, TOTAL_GROUPS

ENGINE_COST_FIELDS = ("object_id", "source_key", "name", "kind", "amount")


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    _cmc_output_fields = (
        "caution_warning", "lost_margin", "induced_total", "idle_capacity_cost", "company_cm1", "result_with", "result_without",
    )
    _cmc_editable_when_done = ("caution_reason",)

    drop_dimension = fields.Selection("_cmc_drop_dimensions", string="Dimension")
    drop_model = fields.Char(compute="_compute_drop_model", help="Model of the objects of the dimension.")
    drop_object_ids = fields.One2many("cmc.decision.drop.object", "decision_id", string="Objects to Drop")
    drop_cost_ids = fields.One2many("cmc.decision.drop.cost", "decision_id", string="Fixed Costs at Stake")
    drop_effect_ids = fields.One2many("cmc.decision.drop.effect", "decision_id", string="Induced Effects")
    caution_warning = fields.Text(string="Cautions", readonly=True, copy=False)
    caution_reason = fields.Text(string="Reason for Dropping Despite the Caution")
    lost_margin = fields.Monetary(string="Lost 1st Margin", readonly=True, copy=False)
    induced_total = fields.Monetary(string="Induced Effects Total", readonly=True, copy=False)
    idle_capacity_cost = fields.Monetary(string="Capacity Left Unused", readonly=True, copy=False)
    company_cm1 = fields.Monetary(string="Company 1st Margin", readonly=True, copy=False, groups=TOTAL_GROUPS)
    result_with = fields.Monetary(string="Result With the Object", readonly=True, copy=False, groups=TOTAL_GROUPS)
    result_without = fields.Monetary(string="Result Without the Object", readonly=True, copy=False, groups=TOTAL_GROUPS)
    cmc_with_without_json = fields.Json(string="With and Without", compute="_compute_cmc_with_without_json", groups=TOTAL_GROUPS)

    @api.model
    def _cmc_drop_dimensions(self):
        return self.env["cmc.cost.object.type"]._fields["object_type"]._description_selection(self.env)

    @api.depends("drop_dimension", "company_id")
    def _compute_drop_model(self):
        for decision in self:
            decision.drop_model = decision.drop_dimension and self.env["cmc.margin.run"]._cmc_dimension_model(
                decision.drop_dimension, decision.company_id)

    # ---- source (cmc_profitability overrides these) -------------------------

    def _cmc_drop_figures(self):
        """{"company": {"cm1", "result"}, "objects": {res_id: {"revenue", "variable", "fixed": [{"key", "name", "amount"}]}}}"""
        self.ensure_one()
        run = self.margin_run_id
        if not run or not self.drop_dimension:
            raise UserError(self.env._("Choose the direct costing run and the dimension the figures come from."))
        model = run._cmc_dimension_model(self.drop_dimension, run.company_id)
        figures = run._cmc_object_figures(self.drop_dimension, self.drop_object_ids.mapped("res_id"))
        if set(self.drop_object_ids.mapped("res_model")) - {model}:
            raise UserError(self.env._("The objects to drop do not belong to the chosen dimension."))
        # why sudo: the totals of the run are reserved to the Direction, the analysis compares the objects with them
        totals = run.sudo()
        return {
            "company": {"cm1": totals.revenue_total - totals.variable_total, "result": totals.result},
            "objects": {
                res_id: {
                    "revenue": values["revenue"], "variable": values["variable"],
                    "fixed": [{
                        "key": "specific", "name": self.env._("Specific fixed costs"),
                        "amount": values["specific"] + values["specific_2"] + values["specific_3"],
                    }],
                } for res_id, values in figures.items()
            },
        }

    def _cmc_drop_cautions(self):
        """[{"name", "label"}] of the objects marked with a caution (label already translated)."""
        return []

    # ---- proposal ----------------------------------------------------------

    def _cmc_alternative_name(self):
        if self.decision_type != "drop_line":
            return super()._cmc_alternative_name()
        return self.env._("Eliminate")

    def _cmc_proposal_lines(self):
        if self.decision_type != "drop_line":
            return super()._cmc_proposal_lines()
        if not self.drop_object_ids:
            raise UserError(self.env._("Choose the objects to drop."))
        figures = self._cmc_drop_figures()["objects"]
        self._cmc_name_drop_objects()
        self._cmc_sync_drop_costs(figures)
        lines = []
        for obj in self.drop_object_ids:
            values = figures.get(obj.res_id, {})
            lines += [
                (self.env._("%s - revenue", obj.name), "revenue", "ceasing_revenue", values.get("revenue", 0.0), 0.0),
                (self.env._("%s - variable costs", obj.name), "cost", "ceasing_cost", values.get("variable", 0.0), 0.0),
            ]
        for row in self.drop_cost_ids:
            label = "%s - %s" % (row.object_id.name, row.name) if row.object_id else row.name
            rest = row.amount - row.avoidable_amount
            lines += [
                (self.env._("%s (avoidable)", label), "cost", "ceasing_cost", row.avoidable_amount, 0.0),
                (self.env._("%s (not avoidable)", label), "cost", "irrelevant", rest, rest),
            ]
        for effect in self.drop_effect_ids:
            gained = effect.effect_type == "gained"
            lines.append((
                effect.name, "revenue", "source_revenue" if gained else "ceasing_revenue",
                0.0 if gained else effect.amount, effect.amount if gained else 0.0,
            ))
        warnings = []
        for caution in self._cmc_drop_cautions():
            text = self.env._('Customer marked "%s": evaluate the life cycle before dropping it.', caution["label"])
            warnings.append("%s: %s" % (caution["name"], text) if len(self.drop_object_ids) > 1 else text)
        self.caution_warning = "\n".join(warnings) or False
        return lines

    def _cmc_name_drop_objects(self):
        for model, objects in self.drop_object_ids.grouped("res_model").items():
            records = self.env[model].browse(objects.mapped("res_id"))
            names = {record.id: record.display_name for record in records}
            for obj in objects.filtered(lambda obj: obj.name != names[obj.res_id]):
                obj.name = names[obj.res_id]

    def _cmc_sync_drop_costs(self, figures):
        """The specific rows follow the source; what was declared avoidable stays, by object and source key."""
        existing = {(row.object_id.id, row.source_key): row for row in self.drop_cost_ids if row.kind == "specific"}
        vals_list = []
        for obj in self.drop_object_ids:
            for fixed in figures.get(obj.res_id, {}).get("fixed", []):
                amount = self.currency_id.round(fixed["amount"])
                if self.currency_id.is_zero(amount):
                    continue
                row = existing.pop((obj.id, fixed["key"]), None)
                if row is None:
                    vals_list.append({
                        "decision_id": self.id, "object_id": obj.id, "source_key": fixed["key"], "name": fixed["name"], "amount": amount,
                    })
                elif row.name != fixed["name"] or self.currency_id.compare_amounts(row.amount, amount):
                    row.write({"name": fixed["name"], "amount": amount})
        self.env["cmc.decision.drop.cost"].union(*existing.values()).unlink()
        self.env["cmc.decision.drop.cost"].create(vals_list)

    # ---- compute and document ----------------------------------------------

    def _cmc_compute_columns(self):
        if self.decision_type != "drop_line" or not self._cmc_is_proposed():
            return super()._cmc_compute_columns()
        figures = self._cmc_drop_figures()
        currency = self.currency_id
        current = self.alternative_ids.filtered("is_current")
        other = self.alternative_ids - current
        differential = currency.round(current.total_cost - other.total_cost)
        result = figures["company"]["result"]
        self._cmc_finish(
            -current.total_cost, -other.total_cost,
            # dropping pays only above zero
            verdict="alternative" if currency.compare_amounts(differential, 0.0) > 0 else "current",
            lost_margin=sum(
                values["revenue"] - values["variable"] for res_id, values in figures["objects"].items()
                if res_id in self.drop_object_ids.mapped("res_id")
            ),
            induced_total=sum(effect.amount if effect.effect_type == "gained" else -effect.amount for effect in self.drop_effect_ids),
            idle_capacity_cost=sum(self.drop_cost_ids.mapped("idle_amount")),
            company_cm1=figures["company"]["cm1"], result_with=result, result_without=result + differential,
        )

    def _cmc_with_without(self):
        """[{"key", "with", "without"}] of the company, with and without the objects."""
        self.ensure_one()
        self.check_access("read")
        if (not self._has_field_access(self._fields["company_cm1"], "read")
                or self.decision_type != "drop_line" or self.state != "done" or not self._cmc_is_proposed()):
            return []
        currency = self.currency_id
        cm1 = (self.company_cm1, self.company_cm1 - self.lost_margin + self.induced_total)
        result = (self.result_with, self.result_without)
        rows = (("cm1", cm1), ("fixed", (cm1[0] - result[0], cm1[1] - result[1])), ("result", result))
        return [{"key": key, "with": currency.round(now), "without": currency.round(then)} for key, (now, then) in rows]

    @api.depends("decision_type", "state", "company_cm1", "lost_margin", "induced_total", "result_with", "result_without")
    @api.depends_context("lang")
    def _compute_cmc_with_without_json(self):
        labels = {"cm1": self.env._("1st Margin"), "fixed": self.env._("Fixed costs"), "result": self.env._("Result")}
        for decision in self:
            rows = decision._cmc_with_without()
            decision.cmc_with_without_json = [{**row, "label": labels[row["key"]]} for row in rows] or False

    def _cmc_missing(self):
        sentences = super()._cmc_missing()
        # asked again here: a reset clears the warning, not the reason to give
        if (self.decision_type == "drop_line" and self.drop_object_ids and not (self.caution_reason or "").strip()
                and self._cmc_drop_cautions()):
            sentences.append(self.env._("Enter the reason for dropping an object marked with a caution."))
        return sentences

    def _cmc_has_object(self):
        return super()._cmc_has_object() or bool(self.drop_object_ids)

    def _cmc_result_names(self):
        if self.decision_type != "drop_line":
            return super()._cmc_result_names()
        return (
            "differential", "verdict_label", "lost_margin", "induced_total", "idle_capacity_cost", "result_with", "result_without",
            "caution_warning", "caution_reason", "source_warning",
        )

    def _cmc_document_vals(self):
        vals = super()._cmc_document_vals()
        if self.decision_type == "drop_line" and self.drop_object_ids:
            vals["object"] = vals["object"] or ", ".join(self.drop_object_ids.mapped("display_name"))
            vals["drop_costs"] = [{
                "name": "%s - %s" % (row.object_id.name, row.name) if row.object_id else row.name, "amount": row.amount,
                "avoidable_amount": row.avoidable_amount, "avoidable_reason": row.avoidable_reason or "",
            } for row in self.drop_cost_ids]
            vals["with_without"] = self._cmc_with_without()
        return vals

    def _cmc_copy_rows(self, new):
        super()._cmc_copy_rows(new)
        engine = self.with_context(cmc_run_state=CMC_RUN_STATE)
        copies = engine.env["cmc.decision.drop.object"].create([
            {"decision_id": new.id, "res_model": obj.res_model, "res_id": obj.res_id, "name": obj.name} for obj in self.drop_object_ids
        ])
        objects = dict(zip(self.drop_object_ids, copies, strict=True))
        engine.env["cmc.decision.drop.cost"].create([{
            "decision_id": new.id, "object_id": objects[row.object_id].id if row.object_id else False, "source_key": row.source_key,
            "name": row.name, "kind": row.kind, "amount": row.amount, "avoidable_amount": row.avoidable_amount,
            "avoidable_reason": row.avoidable_reason,
        } for row in self.drop_cost_ids])
        engine.env["cmc.decision.drop.effect"].create([{
            "decision_id": new.id, "name": effect.name, "effect_type": effect.effect_type, "amount": effect.amount,
        } for effect in self.drop_effect_ids])


class CmcMarginRun(models.Model):
    _inherit = "cmc.margin.run"

    @api.model
    def _cmc_dimension_model(self, dimension, company):
        """Model of the objects of a dimension, False when the company does not have it."""
        ref = self._cmc_dimension_refs(company).get(dimension)
        return ref and (DIMENSION_MODELS.get(ref) or self.env["account.analytic.line"]._fields[ref].comodel_name)


class CmcMarginStatement(models.TransientModel):
    _inherit = "cmc.margin.statement"

    def action_cmc_evaluate_drop(self, column_keys):
        """A decision to drop the objects of the columns, already proposed."""
        self.ensure_one()
        Decision = self.env["cmc.decision"]
        Decision.check_access("create")
        run = self.run_id
        run.check_access("read")
        record_ids = []
        for key in column_keys or []:
            dimension, _sep, record_id = key.partition("@")[0].partition("-")
            if dimension != self.dimension or not record_id.isdigit() or not int(record_id):
                raise UserError(self.env._("Select the columns of single objects: a group or a total cannot be dropped."))
            record_ids.append(int(record_id))
        if not record_ids:
            raise UserError(self.env._("Choose the objects to drop."))
        model = run._cmc_dimension_model(self.dimension, run.company_id)
        decision = Decision.create({
            "name": self.env._("Elimination - %s", run.name), "decision_type": "drop_line", "company_id": run.company_id.id,
            "margin_run_id": run.id, "drop_dimension": self.dimension,
            "drop_object_ids": [Command.create({"res_model": model, "res_id": record_id}) for record_id in dict.fromkeys(record_ids)],
        })
        decision.action_propose_entries()
        return {"type": "ir.actions.act_window", "res_model": Decision._name, "res_id": decision.id, "view_mode": "form", "views": [(False, "form")]}


class CmcDecisionDropObject(models.Model):
    _name = "cmc.decision.drop.object"
    _inherit = ["cmc.decision.input.mixin"]
    _description = "Object to drop"
    _order = "id"

    res_model = fields.Char(required=True)
    res_id = fields.Many2oneReference(string="Object", model_field="res_model", required=True)
    name = fields.Char(readonly=True)

    @api.constrains("res_model", "res_id", "decision_id")
    def _check_object(self):
        if any(obj.res_model not in self.env for obj in self):
            raise ValidationError(self.env._("The objects to drop do not belong to the chosen dimension."))
        for decision in self.decision_id:
            keys = [(obj.res_model, obj.res_id) for obj in decision.drop_object_ids]
            if len(keys) != len(set(keys)):
                raise ValidationError(self.env._("An object is dropped once: remove the duplicate row."))

    def write(self, vals):
        if "name" in vals and not self._cmc_engine():
            raise UserError(self.env._("The name of the object is written by the proposal."))
        return super().write(vals)


class CmcDecisionDropCost(models.Model):
    _name = "cmc.decision.drop.cost"
    _inherit = ["cmc.decision.input.mixin"]
    _description = "Fixed cost at stake of an elimination"
    _order = "kind desc, object_id, id"
    _cmc_engine_fields = ("idle_amount",)

    object_id = fields.Many2one("cmc.decision.drop.object", string="Object", ondelete="cascade", index="btree_not_null")
    source_key = fields.Char(readonly=True)
    name = fields.Char(required=True)
    kind = fields.Selection([("specific", "Specific"), ("common", "Common")], required=True, default="specific")
    amount = fields.Monetary()
    avoidable_amount = fields.Monetary(string="Avoidable")
    avoidable_reason = fields.Char(string="Reason")
    idle_amount = fields.Monetary(string="Left Unused", compute="_compute_idle_amount", store=True)

    @api.depends("kind", "amount", "avoidable_amount")
    def _compute_idle_amount(self):
        for row in self:
            row.idle_amount = row.amount - row.avoidable_amount if row.kind == "specific" else 0.0

    @api.constrains("kind", "amount", "avoidable_amount", "avoidable_reason")
    def _check_avoidable(self):
        for row in self:
            number = row.decision_id._cmc_number
            if row.avoidable_amount < 0:
                raise ValidationError(self.env._("The avoidable costs cannot be negative."))
            if row.currency_id.compare_amounts(row.avoidable_amount, row.amount) > 0:
                raise ValidationError(self.env._(
                    "The avoidable costs (%(avoidable)s) cannot exceed the specific fixed costs of the object (%(amount)s).",
                    avoidable=number(row.avoidable_amount), amount=number(row.amount),
                ))
            if row.avoidable_amount and not (row.avoidable_reason or "").strip():
                if row.kind == "common":
                    raise ValidationError(self.env._("An avoidable common cost needs a reason."))
                raise ValidationError(self.env._("Enter the reason for the avoidable costs."))

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        if not self._cmc_engine() and any(row.kind == "specific" or row.object_id or row.source_key for row in rows):
            raise UserError(self.env._("The specific fixed costs are written by the proposal: add common costs only."))
        return rows

    def write(self, vals):
        if not self._cmc_engine():
            self.check_access("write")
            if "kind" in vals or any(row.kind == "specific" for row in self) and set(ENGINE_COST_FIELDS) & vals.keys():
                raise UserError(self.env._("The specific fixed costs are written by the proposal: declare the avoidable part only."))
        return super().write(vals)


class CmcDecisionDropEffect(models.Model):
    _name = "cmc.decision.drop.effect"
    _inherit = ["cmc.decision.input.mixin"]
    _description = "Induced effect of an elimination"
    _order = "id"

    name = fields.Char(string="Description")
    effect_type = fields.Selection([("lost", "Margin lost"), ("gained", "Margin gained")], required=True, default="lost")
    amount = fields.Monetary(help="Contribution margin.")

    @api.constrains("name", "effect_type", "amount")
    def _check_effect(self):
        for effect in self:
            if not (effect.name or "").strip():
                raise ValidationError(self.env._("Describe the induced effect."))
            if effect.amount < 0:
                raise ValidationError(self.env._("The amount of an induced effect cannot be negative."))
