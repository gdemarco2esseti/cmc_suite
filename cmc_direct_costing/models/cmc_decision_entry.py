"""FS-0307 - alternatives and classified entries of a decision, with the differential figures (live, no Compute)."""

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_decision_replacement import INFLOWS

CLASSIFICATIONS = [
    ("source_revenue", "Source revenue"), ("ceasing_cost", "Ceasing cost"), ("ceasing_revenue", "Ceasing revenue"),
    ("source_cost", "Source cost"), ("opportunity_cost", "Opportunity cost"), ("sunk", "Sunk"), ("irrelevant", "Irrelevant"),
]
EXCLUDED = ("sunk", "irrelevant")
BY_ENTRY_TYPE = {
    "revenue": ("source_revenue", "ceasing_revenue", *EXCLUDED),
    "cost": ("ceasing_cost", "source_cost", "opportunity_cost", *EXCLUDED),
}


def alternative_key(alternative):
    """Same key for a saved alternative and its in-memory copy of the form (onchange), own key for an unsaved one."""
    return alternative._origin.id or alternative.id


class CmcDecisionAlternative(models.Model):
    _name = "cmc.decision.alternative"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision alternative"
    _order = "sequence, id"
    _cmc_engine_fields = ("benefits", "costs", "differential", "total_cost", "relevant_cost", "excluded_total")

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="decision_id.currency_id")
    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    is_current = fields.Boolean(string="Current Situation", readonly=True, copy=False)
    horizon_years = fields.Integer(string="Horizon (Years)", help="0 = the horizon of the decision.")
    flow_ids = fields.One2many("cmc.decision.flow", "alternative_id", string="Flows")
    benefits = fields.Monetary(compute="_compute_figures", store=True)
    costs = fields.Monetary(compute="_compute_figures", store=True)
    differential = fields.Monetary(compute="_compute_figures", store=True)
    total_cost = fields.Monetary(compute="_compute_figures", store=True)
    relevant_cost = fields.Monetary(compute="_compute_figures", store=True)
    excluded_total = fields.Monetary(compute="_compute_figures", store=True)

    @api.depends(
        "is_current", "decision_id.decision_type", "decision_id.differential", "decision_id.alternative_ids",
        "decision_id.entry_ids.entry_type", "decision_id.entry_ids.classification", "decision_id.entry_ids.amount_ids.amount",
        "decision_id.entry_ids.amount_ids.alternative_id", "decision_id.flow_ids.amount", "decision_id.flow_ids.kind",
        "decision_id.flow_ids.relevant", "decision_id.flow_ids.alternative_id",
    )
    def _compute_figures(self):
        for decision, alternatives in self.grouped("decision_id").items():
            figures = decision._cmc_alternative_figures()
            for alternative in alternatives:
                alternative.update(figures[alternative.id])

    def _cmc_guard_runs(self, runs):
        # why: «Current situation» is added by the engine, also to the computed runs older than the document
        if not self._cmc_engine():
            super()._cmc_guard_runs(runs)

    @api.model_create_multi
    def create(self, vals_list):
        engine = self._cmc_engine()
        # checked before the insert: a second current situation would break the figures of the first
        if not engine and (self.env.context.get("default_is_current") or any(vals.get("is_current") for vals in vals_list)):
            raise UserError(self.env._("The current situation is created with the decision."))
        alternatives = super().create(vals_list)
        if not engine:
            alternatives._cmc_align_excluded()
        return alternatives

    def write(self, vals):
        if "is_current" in vals and not self._cmc_engine():
            raise UserError(self.env._("The current situation is created with the decision."))
        return super().write(vals)

    def unlink(self):
        if any(self.mapped("is_current")):
            raise UserError(self.env._("The current situation cannot be removed."))
        self._cmc_guard_runs(self.decision_id)
        # why: a cascade of the database would not refresh the figures of the other alternatives
        self.env["cmc.decision.entry.amount"].search([("alternative_id", "in", self.ids)]).unlink()
        self.flow_ids.unlink()
        return super().unlink()

    def _cmc_align_excluded(self):
        """A sunk or irrelevant amount is the same in every alternative: a new one takes the current amount."""
        vals_list = []
        for alternative in self:
            decision = alternative.decision_id
            current = decision.alternative_ids.filtered("is_current")
            for entry in decision.entry_ids.filtered(lambda entry: entry.classification in EXCLUDED):
                cell = entry.amount_ids.filtered(lambda cell: cell.alternative_id == current)
                if cell.amount:
                    vals_list.append({"entry_id": entry.id, "alternative_id": alternative.id, "amount": cell.amount})
        if vals_list:
            self.env["cmc.decision.entry.amount"].create(vals_list)


class CmcDecisionEntry(models.Model):
    _name = "cmc.decision.entry"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision entry (classified revenue or cost)"
    _order = "sequence, id"
    _check_company_auto = True
    _cmc_engine_fields = ("proposed_classification", "is_reclassified")

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="decision_id.currency_id")
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    entry_type = fields.Selection([("cost", "Cost"), ("revenue", "Revenue")], required=True, default="cost")
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", check_company=True)
    minimum_commitment = fields.Boolean(help="Covered by a minimum contract: paid in every alternative.")
    amount_ids = fields.One2many("cmc.decision.entry.amount", "entry_id", string="Amounts")
    proposed_classification = fields.Selection(CLASSIFICATIONS, compute="_compute_proposed_classification", store=True)
    chosen_classification = fields.Selection(CLASSIFICATIONS, copy=False)
    classification = fields.Selection(
        CLASSIFICATIONS, compute="_compute_classification", store=True, readonly=False,
    )
    classification_reason = fields.Char(string="Reason of the Reclassification")
    is_reclassified = fields.Boolean(string="Classification Changed", compute="_compute_classification", store=True)

    # why no dependency on the flags of the nature: a later change there must not rewrite a signed decision
    @api.depends(
        "entry_type", "element_id", "minimum_commitment", "amount_ids.amount", "amount_ids.alternative_id",
        "decision_id.alternative_ids",
    )
    def _compute_proposed_classification(self):
        for entry in self:
            current = entry.decision_id.alternative_ids.filtered("is_current")
            amounts = {alternative_key(cell.alternative_id): cell.amount for cell in entry.amount_ids}
            base = amounts.get(alternative_key(current), 0.0)
            moves = {
                entry.currency_id.compare_amounts(amounts.get(alternative_key(alternative), 0.0), base)
                for alternative in entry.decision_id.alternative_ids - current
            }
            if entry.element_id.cmc_sunk:
                proposal = "sunk"
            elif entry.minimum_commitment:
                proposal = "irrelevant"
            elif entry.entry_type == "revenue":
                proposal = "source_revenue" if 1 in moves else "ceasing_revenue" if -1 in moves else "irrelevant"
            elif 1 in moves and -1 not in moves:
                proposal = "source_cost"
            elif not entry.element_id and any(entry.currency_id.compare_amounts(amount, base) < 0 for amount in amounts.values()):
                # no nature says anything on avoidability: the typed amounts do; an amount not typed yet is not a zero
                proposal = "ceasing_cost"
            else:
                proposal = "ceasing_cost" if entry.element_id.cmc_avoidable else "irrelevant"
            entry.proposed_classification = proposal

    @api.depends("proposed_classification", "chosen_classification")
    def _compute_classification(self):
        for entry in self:
            entry.classification = entry.chosen_classification or entry.proposed_classification
            entry.is_reclassified = entry.classification != entry.proposed_classification

    # why no inverse: the form sends the amounts and the classification in one save, and the rules below must see both
    @api.model_create_multi
    def create(self, vals_list):
        entries = super(CmcDecisionEntry, self.with_context(cmc_amounts_with_entry=CMC_RUN_STATE)).create(
            [self._cmc_chosen_vals(vals) for vals in vals_list]
        ).with_env(self.env)
        entries._cmc_settle()
        return entries

    def write(self, vals):
        vals = self._cmc_chosen_vals(vals)
        res = super(CmcDecisionEntry, self.with_context(cmc_amounts_with_entry=CMC_RUN_STATE)).write(vals)
        if vals.keys() & {"chosen_classification", "amount_ids", "element_id", "minimum_commitment"}:
            self._cmc_settle()
        return res

    @api.onchange("classification")
    def _onchange_classification(self):
        # the pick of the person survives the amounts typed after it
        self.chosen_classification = self.classification if self.classification != self.proposed_classification else False

    def _cmc_chosen_vals(self, vals):
        """«Classification» is how a person writes the chosen one."""
        if "classification" not in vals:
            return vals
        vals = dict(vals)
        vals["chosen_classification"] = vals.pop("classification")
        return vals

    def _cmc_settle(self):
        """Judge the entries as they end up: a choice equal to the proposal is no choice, then the rules on the amounts."""
        same = self.filtered(lambda entry: entry.chosen_classification == entry.proposed_classification)
        if same:
            super(CmcDecisionEntry, same).write({"chosen_classification": False})
        self._check_excluded_amounts()

    @api.constrains("chosen_classification", "classification_reason", "entry_type")
    def _check_reclassification(self):
        for entry in self:
            chosen = entry.chosen_classification
            if chosen and chosen != entry.proposed_classification and not (entry.classification_reason or "").strip():
                raise ValidationError(self.env._("Enter the reason for the reclassification."))
            if (chosen or entry.proposed_classification) not in BY_ENTRY_TYPE[entry.entry_type]:
                raise ValidationError(self.env._("%s: this classification does not apply to this kind of entry.", entry.name))

    # why no constrains: create() and write() call it once the whole save is in, a cell written alone calls it too
    def _check_excluded_amounts(self):
        for entry in self:
            kind = entry.chosen_classification or entry.proposed_classification
            if kind not in EXCLUDED:
                continue
            amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
            values = {entry.currency_id.round(amounts.get(alternative, 0.0)) for alternative in entry.decision_id.alternative_ids}
            if len(values) > 1:
                if kind == "sunk":
                    raise ValidationError(self.env._("A sunk cost is the same in every alternative: check the classification."))
                raise ValidationError(self.env._("An irrelevant cost is the same in every alternative: check the classification, and enter 0 where the cost ends."))


class CmcDecisionEntryAmount(models.Model):
    _name = "cmc.decision.entry.amount"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Decision entry amount of one alternative"
    _order = "entry_id, alternative_id"

    entry_id = fields.Many2one("cmc.decision.entry", required=True, ondelete="cascade", index=True)
    decision_id = fields.Many2one(related="entry_id.decision_id", store=True, index=True)
    company_id = fields.Many2one(related="entry_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="entry_id.currency_id")
    alternative_id = fields.Many2one("cmc.decision.alternative", required=True, ondelete="cascade", index=True)
    amount = fields.Monetary()

    _pair_uniq = models.UniqueIndex("(entry_id, alternative_id)", "One amount per entry and alternative.")
    _amount_positive = models.Constraint("CHECK(amount >= 0)", "An amount cannot be negative: the classification gives the sign.")

    def _cmc_decisions_of(self, vals_list):
        return self.env["cmc.decision.entry"].browse({vals["entry_id"] for vals in vals_list if vals.get("entry_id")}).decision_id

    @api.constrains("amount", "alternative_id", "entry_id")
    def _check_entry(self):
        if any(cell.alternative_id.decision_id != cell.entry_id.decision_id for cell in self):
            raise ValidationError(self.env._("An amount and its alternative belong to the same decision."))
        if self.env.context.get("cmc_amounts_with_entry") is not CMC_RUN_STATE:
            self.entry_id._check_excluded_amounts()


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    alternative_ids = fields.One2many("cmc.decision.alternative", "decision_id", string="Alternatives")
    entry_ids = fields.One2many("cmc.decision.entry", "decision_id", string="Entries")

    def _cmc_entry_types(self):
        """Decision types whose figures come from the classified entries, when there are any (extension point)."""
        return ("generic",)

    def _cmc_from_entries(self):
        return self.decision_type in self._cmc_entry_types() and bool(self.entry_ids)

    def _cmc_from_flows(self):
        return self.decision_type == "replace" and bool(self.flow_ids)

    def _cmc_check_typed_amounts(self):
        """A cost or a revenue of today with no amount in an alternative is not known yet: read as zero, the emptiest alternative would win."""
        current = self.alternative_ids.filtered("is_current")
        missing = []
        for alternative in self.alternative_ids - current:
            names = []
            for entry in self.entry_ids:
                cells = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
                if alternative not in cells and not self.currency_id.is_zero(cells.get(current, 0.0)):
                    names.append(entry.name)
            if names:
                missing.append("%s: %s" % (alternative.name, ", ".join(names)))
        if missing:
            raise UserError(self.env._("Enter these amounts, 0 where the cost or the revenue ends:\n%s", "\n".join(missing)))

    def _cmc_recompute_rows(self):
        """Every stored figure of the rows again from the inputs, whatever the columns hold."""
        entries = self.entry_ids
        entries._cmc_recompute("proposed_classification", "classification", "is_reclassified")
        entries._check_reclassification()
        entries._check_excluded_amounts()
        for rows in (self.alternative_ids, self.line_ids, self.flow_ids, self.drop_cost_ids):
            rows._cmc_recompute()

    def _cmc_alternative_figures(self):
        """{alternative id: stored figures}; one pass on the rows of the decision."""
        figures = {
            alternative.id: dict.fromkeys(("benefits", "costs", "differential", "total_cost", "relevant_cost", "excluded_total"), 0.0)
            for alternative in self.alternative_ids
        }
        current = self.alternative_ids.filtered("is_current")
        if self._cmc_from_flows():
            by_year = {alternative.id: {} for alternative in self.alternative_ids}
            for flow in self.flow_ids:
                row = figures[flow.alternative_id.id]
                cost = -flow.amount if flow.kind in INFLOWS else flow.amount
                row["total_cost"] += cost
                if flow.relevant:
                    row["relevant_cost"] += cost
                    key = (flow.year, flow.kind)
                    by_year[flow.alternative_id.id][key] = by_year[flow.alternative_id.id].get(key, 0.0) - cost
                else:
                    row["excluded_total"] += flow.amount
            base = by_year.get(current.id, {})
            for alternative_id, gains in by_year.items():
                for key in gains.keys() | base.keys():
                    delta = gains.get(key, 0.0) - base.get(key, 0.0)
                    figures[alternative_id]["benefits" if delta > 0 else "costs"] += abs(delta)
        else:
            for entry in self.entry_ids:
                amounts = {cell.alternative_id.id: cell.amount for cell in entry.amount_ids}
                start, sign = amounts.get(current.id, 0.0), -1 if entry.entry_type == "revenue" else 1
                kind = entry.classification
                for alternative_id, row in figures.items():
                    amount = amounts.get(alternative_id, 0.0)
                    row["total_cost"] += sign * amount
                    if kind in EXCLUDED:
                        row["excluded_total"] += amount
                        continue
                    row["relevant_cost"] += sign * amount
                    if kind == "source_revenue":
                        row["benefits"] += amount - start
                    elif kind == "ceasing_cost":
                        row["benefits"] += start - amount
                    elif kind == "ceasing_revenue":
                        row["costs"] += start - amount
                    else:
                        row["costs"] += amount - start
        engine = not (self._cmc_from_entries() or self._cmc_from_flows())
        for alternative_id, row in figures.items():
            if alternative_id != current.id:
                row["differential"] = self.differential if engine else row["benefits"] - row["costs"]
        return figures

    def _cmc_compute_columns(self):
        if not self._cmc_from_entries():
            return super()._cmc_compute_columns()
        self._cmc_check_typed_amounts()
        current = self.alternative_ids.filtered("is_current")
        others = self.alternative_ids - current
        best = max(others, key=lambda alternative: alternative.differential, default=current)
        self._cmc_finish(-current.total_cost, -best.total_cost)
        if len(others) > 1 and self.verdict == "alternative":
            self.verdict_label = best.name
