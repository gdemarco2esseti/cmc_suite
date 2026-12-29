"""FS-0308..0310, common part: inputs of the decision -> proposed entries (``h6_common`` §1)."""

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero, formatLang

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_decision import CmcDecision as BaseDecision
from .cmc_decision_entry import CLASSIFICATIONS

PROPOSED_TYPES = ("drop_line", "make_or_buy", "special_order")
# origin of a figure a person wrote, and of one whose source went away (any other value: the input it was read from)
TYPED, CLEARED = "typed", "cleared"
# figure a source can propose -> input it is read from; all of them belong to the product
FIGURE_SOURCES = {
    "variable_unit": "margin_run_id", "displaced_mc_unit": "margin_run_id", "capacity_qty": "capacity_analysis_id",
    "committed_qty": "capacity_analysis_id", "markup_pct": "product_id", "full_cost_unit": "product_id", "reference_qty": "product_id",
}
# input -> source it changes
SOURCE_FIELDS = {
    "product_id": "product_id", "margin_run_id": "margin_run_id", "capacity_analysis_id": "capacity_analysis_id",
    "capacity_per_unit": "capacity_analysis_id",
}


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    _cmc_input_fields = (
        *BaseDecision._cmc_input_fields, "margin_run_id", "product_id", "partner_id", "capacity_analysis_id", "capacity_per_unit",
        "period_revenue", "drop_dimension", "drop_object_ids", "drop_cost_ids", "drop_effect_ids", "reference_qty", "unit_cost_ids",
    )
    # why figure_origins among the outputs: no user writes it; Reset keeps it
    _cmc_output_fields = ("source_warning", "figure_origins", "source_months", "period_warning")

    margin_run_id = fields.Many2one(
        "cmc.margin.run", string="Direct Costing Run", check_company=True, index="btree_not_null", domain="[('state', '=', 'done')]",
    )
    product_id = fields.Many2one("product.product", check_company=True, index="btree_not_null")
    capacity_analysis_id = fields.Many2one("cmc.capacity.analysis", string="Capacity Analysis", check_company=True)
    capacity_per_unit = fields.Float(
        string="Capacity per Unit", default=1.0, digits=(16, 6), help="Units of the capacity driver used by one unit of the product.",
    )
    source_warning = fields.Char(readonly=True, copy=False)
    figure_origins = fields.Json(readonly=True, copy=False)
    source_months = fields.Integer(string="Months of the Source", readonly=True, copy=False)
    period_warning = fields.Char(readonly=True, copy=False)

    @api.constrains("capacity_per_unit")
    def _check_capacity_per_unit(self):
        if any(decision.capacity_per_unit <= 0 for decision in self):
            raise ValidationError(self.env._("The capacity used by one unit must be greater than zero."))

    @api.model_create_multi
    def create(self, vals_list):
        engine = self._cmc_state_unlocked()
        if not engine and ("default_figure_origins" in self.env.context or any(vals.get("figure_origins") for vals in vals_list)):
            raise UserError(self.env._("The computed figures of a decision are written by the engine only."))
        decisions = super().create(vals_list)
        if not engine:
            # why only the figures set: the web client sends every empty field as 0 on a new record
            for decision in decisions:
                if typed := {fname: TYPED for fname in FIGURE_SOURCES if decision[fname]}:
                    decision.with_context(cmc_run_state=CMC_RUN_STATE).figure_origins = typed
        return decisions

    def write(self, vals):
        if self._cmc_state_unlocked():
            return super().write(vals)
        if "decision_type" in vals:
            # the entries proposed for another type mean nothing for the new one
            changed = self.filtered(lambda decision: decision.decision_type != vals["decision_type"])
            changed.entry_ids.filtered("is_proposed").with_context(cmc_run_state=CMC_RUN_STATE).unlink()
        watched = [fname for fname in SOURCE_FIELDS if fname in vals]
        before = {decision.id: ({fname: decision[fname] for fname in watched}, decision.unit_cost_ids) for decision in self}
        res = super().write(vals)
        if watched or FIGURE_SOURCES.keys() & vals.keys():
            for decision in self:
                decision._cmc_track_figures(vals, *before[decision.id])
        return res

    def copy(self, default=None):
        # why written after the copy: another source clears the figures as on any other decision
        default = dict(default or {})
        switched = {fname: default.pop(fname) for fname in list(default) if fname in SOURCE_FIELDS}
        copies = super().copy(default)
        for decision, new in zip(self, copies, strict=True):
            new.with_context(cmc_run_state=CMC_RUN_STATE).figure_origins = decision.figure_origins
            if switched:
                new.write(switched)
        return copies

    def _cmc_reset_values(self):
        return {fname: value for fname, value in super()._cmc_reset_values().items() if fname != "figure_origins"}

    def _cmc_track_figures(self, vals, before, unit_costs):
        """After a user write: what was written is typed, what was read from a source that changed is cleared."""
        self.ensure_one()
        origins = {**(self.figure_origins or {}), **dict.fromkeys(FIGURE_SOURCES.keys() & vals.keys(), TYPED)}
        changed = {fname for fname, old in before.items() if self[fname] != old}
        # the figures of another product are wrong even when typed
        other_product = "product_id" in changed and bool(before["product_id"])
        if other_product:
            stale = {fname for fname in FIGURE_SOURCES if self[fname] or fname in origins}
        else:
            sources = {SOURCE_FIELDS[fname] for fname in changed}
            stale = {fname for fname, origin in origins.items() if origin in sources}
        stale -= vals.keys()
        figures = dict.fromkeys(stale, 0.0)
        origins.update(dict.fromkeys(stale, CLEARED))
        if other_product and "capacity_per_unit" not in vals:
            figures["capacity_per_unit"] = 1.0
        if origins != (self.figure_origins or {}):
            figures["figure_origins"] = origins
        engine = self.with_context(cmc_run_state=CMC_RUN_STATE)
        if figures:
            engine.write(figures)
        if other_product:
            # the rows updated in this very call were written for the new product
            updated = {command[1] for command in vals.get("unit_cost_ids", []) if command[0] == Command.UPDATE}
            unit_costs.filtered(lambda row: row.id not in updated).with_context(cmc_run_state=CMC_RUN_STATE).exists().unlink()

    def action_propose_entries(self):
        """Fill alternatives and entries from the source and the inputs."""
        self.check_access("write")
        self._cmc_check_editable()
        if any(decision.decision_type not in PROPOSED_TYPES for decision in self):
            raise UserError(self.env._("Entries are proposed for eliminations, make or buy and special orders only."))
        for decision in self:
            decision._cmc_propose()
        return True

    def action_compute(self):
        self.check_access("write")
        # the inputs are the only source of a proposed decision: read them again before computing
        for decision in self.filtered(lambda d: d.state == "draft" and d.decision_type in PROPOSED_TYPES):
            if decision._cmc_is_proposed() or decision.drop_object_ids or decision.unit_cost_ids:
                decision._cmc_propose()
        self.filtered(lambda d: d.state == "draft" and d.document_state == "draft")._cmc_recompute_rows()
        return super().action_compute()

    # ---- proposal ----------------------------------------------------------

    def _cmc_is_proposed(self):
        self.ensure_one()
        return any(self.entry_ids.mapped("is_proposed"))

    def _cmc_from_entries(self):
        # typed entries of these types keep the engine of the header and of the lines
        if self.decision_type in PROPOSED_TYPES:
            return self._cmc_is_proposed()
        return super()._cmc_from_entries()

    def _cmc_check_not_proposed(self):
        """Once the entries are proposed, the inputs are their only source."""
        if proposed := self.filtered(lambda decision: decision._cmc_is_proposed()):
            # access, document and run locks speak first
            proposed._cmc_check_editable()
            raise UserError(self.env._("The entries come from the inputs of the decision: change the inputs."))

    def _cmc_propose(self):
        self.ensure_one()
        self._cmc_lock_rows()
        if any(not entry.is_proposed for entry in self.entry_ids):
            raise UserError(self.env._("This decision has entries typed by hand: remove them before proposing from the inputs."))
        current = self.alternative_ids.filtered("is_current")
        other = self.alternative_ids - current
        if len(other) > 1:
            raise UserError(self.env._("A proposal compares the current situation with one alternative only."))
        run = self._cmc_source_run()
        if run and run.state != "done":
            raise UserError(run._cmc_not_computed_message())
        # access and editability are checked: from here on the engine writes, the rows of the proposal included
        engine = self.with_context(cmc_run_state=CMC_RUN_STATE)
        other = other or engine.env["cmc.decision.alternative"].create(
            {"decision_id": self.id, "name": engine._cmc_alternative_name(), "sequence": 20}
        )
        lines = engine._cmc_proposal_lines()
        engine.source_warning = self.env._("The source run is not confirmed.") if run and not run.cmc_confirmed else False
        vals_list = []
        currency = self.currency_id
        for name, entry_type, classification, now, then in lines:
            now, then = currency.round(now), currency.round(then)
            if now < 0 or then < 0:
                raise UserError(self.env._("%s is negative: the analysis needs positive amounts.", name))
            if currency.is_zero(now) and currency.is_zero(then):
                continue
            vals_list.append({
                "decision_id": self.id, "sequence": len(vals_list) + 1, "name": name, "entry_type": entry_type,
                "is_proposed": True, "engine_classification": classification,
                "amount_ids": [
                    Command.create({"alternative_id": current.id, "amount": now}),
                    Command.create({"alternative_id": other.id, "amount": then}),
                ],
            })
        engine.entry_ids.unlink()
        engine.env["cmc.decision.entry"].create(vals_list)

    def _cmc_source_run(self):
        """Run the proposal reads its figures from (extension point)."""
        return self.margin_run_id

    def _cmc_alternative_name(self):
        """Name of the alternative the proposal creates."""
        raise NotImplementedError

    def _cmc_proposal_lines(self):
        """[(name, entry type, classification, current amount, alternative amount)]; fills the input rows as well."""
        raise NotImplementedError

    # ---- compute and document ---------------------------------------------

    def _cmc_compute(self):
        super()._cmc_compute()
        for decision in self.filtered(lambda d: d.decision_type in ("drop_line", "special_order")):
            if run := decision._cmc_source_run():
                # why sudo: the usage pins the source run whatever the user's rules show
                decision._cmc_record_usage(run.sudo())
                # why not an order: it happens once and reads unit figures, a drop reads the amounts of the period
                if decision.decision_type == "drop_line":
                    decision._cmc_check_period(run)

    def _cmc_check_period(self, run):
        """Warn when the amounts of the source cover other months than the horizon; no figure is scaled."""
        months = (run.date_to.year - run.date_from.year) * 12 + run.date_to.month - run.date_from.month + 1
        warning = False
        if self.horizon_periods and months != self.horizon_periods:
            warning = self.env._(
                "The amounts cover %(months)s month(s), the horizon is %(horizon)s month(s): the figures are not scaled.",
                months=months, horizon=self.horizon_periods,
            )
        self.write({"source_months": months, "period_warning": warning})

    def _cmc_amount_at_stake(self):
        amount = super()._cmc_amount_at_stake()
        # why the larger one: a short source understates a long horizon, a long one never lowers the amount
        if self.source_months and self.horizon_periods:
            amount = max(amount, amount * self.horizon_periods / self.source_months)
        return amount

    def _cmc_number(self, value):
        """A figure in a message: the separators of the user, no decimals when whole."""
        return formatLang(self.env, value, digits=0 if float_is_zero(value - round(value), precision_digits=2) else 2)

    def _cmc_has_object(self):
        return super()._cmc_has_object() or bool(self.product_id)

    def _cmc_result_names(self):
        """Outputs of the type, frozen in the snapshot and printed (extension point)."""
        return ()

    def _cmc_document_vals(self):
        vals = super()._cmc_document_vals()
        vals["object"] = vals["object"] or self.product_id.display_name or ""
        if self.period_warning:
            vals["period_warning"] = self.period_warning
        if names := self._cmc_result_names():
            vals["results"] = {name: self[name] for name in names if self._has_field_access(self._fields[name], "read")}
        return vals


class CmcDecisionEntry(models.Model):
    _inherit = "cmc.decision.entry"

    is_proposed = fields.Boolean(readonly=True, copy=False)
    engine_classification = fields.Selection(CLASSIFICATIONS, readonly=True, copy=False)

    @api.depends("engine_classification")
    def _compute_proposed_classification(self):
        proposed = self.filtered("engine_classification")
        super(CmcDecisionEntry, self - proposed)._compute_proposed_classification()
        for entry in proposed:
            entry.proposed_classification = entry.engine_classification

    def _cmc_guard_runs(self, runs):
        # the proposal checked and locked the decision once
        if not self._cmc_engine():
            super()._cmc_guard_runs(runs)

    @api.model_create_multi
    def create(self, vals_list):
        if not self._cmc_engine():
            marks = ("is_proposed", "engine_classification")
            if any(vals.get(name) or self.env.context.get("default_%s" % name) for name in marks for vals in vals_list):
                raise UserError(self.env._("Proposed entries are written by the proposal only."))
            self._cmc_decisions_of(vals_list)._cmc_check_not_proposed()
        return super().create(vals_list)

    def write(self, vals):
        if not self._cmc_engine():
            if {"is_proposed", "engine_classification"} & vals.keys():
                raise UserError(self.env._("Proposed entries are written by the proposal only."))
            decisions = self.decision_id
            if vals.get("decision_id"):
                decisions |= decisions.browse(vals["decision_id"])
            decisions._cmc_check_not_proposed()
        return super().write(vals)

    def unlink(self):
        if not self._cmc_engine():
            self.decision_id._cmc_check_not_proposed()
        return super().unlink()


class CmcDecisionEntryAmount(models.Model):
    _inherit = "cmc.decision.entry.amount"

    def _cmc_guard_runs(self, runs):
        if not self._cmc_engine():
            super()._cmc_guard_runs(runs)

    @api.model_create_multi
    def create(self, vals_list):
        if not self._cmc_engine():
            self._cmc_decisions_of(vals_list)._cmc_check_not_proposed()
        return super().create(vals_list)

    def write(self, vals):
        if not self._cmc_engine():
            self.decision_id._cmc_check_not_proposed()
        return super().write(vals)

    def unlink(self):
        if not self._cmc_engine():
            self.decision_id._cmc_check_not_proposed()
        return super().unlink()


class CmcDecisionInputMixin(models.AbstractModel):
    """Input row of a proposal."""

    _name = "cmc.decision.input.mixin"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision proposal input row"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="decision_id.currency_id")

    def _cmc_guard_runs(self, runs):
        if not self._cmc_engine():
            super()._cmc_guard_runs(runs)
