"""FS-0307 - the decision document: number, workflow, snapshot, approval, revision, ex-post check."""

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_decision_entry import EXCLUDED
from .cmc_margin_run import TOTAL_GROUPS

APPROVER = "cmc_direct_costing.group_cmc_decision_approver"
NO_EXPOST = ("mix", "investment")
DOCUMENT_STATES = [
    ("draft", "Draft"), ("evaluation", "In Evaluation"), ("approved", "Approved"), ("rejected", "Rejected"), ("archived", "Archived"),
]
# written by the actions only; Reset keeps them
WORKFLOW = (
    "document_state", "number", "snapshot", "submitted_by_id", "submitted_on", "decided_by_id", "decided_on", "decided_reason",
    "approval_required", "revision_of_id", "preparer_ids",
)
# runs a person can attach to a decision, those of the installed modules
RUN_MODELS = (
    "cmc.plan.version", "cmc.closing.run", "cmc.allocation", "cmc.coge.reconciliation", "cmc.labour.transfer", "cmc.costing.run",
    "cmc.inventory.valuation", "cmc.joint.run", "cmc.process.run", "cmc.job.cost.run", "cmc.evm.run", "cmc.abc.run",
    "cmc.tdabc.run", "cmc.abb.run", "cmc.abb.variance.run", "cmc.standard.variance.run", "cmc.margin.run", "cmc.profit.run",
    "cmc.transfer.charge", "cmc.target.cost", "cmc.lcc.model", "cmc.kaizen.target", "cmc.feature.costing",
    "cmc.budget.variance.run", "cmc.budget.cash.run", "cmc.scenario.comparison", "cmc.scenario.simulation",
    "cmc.scenario.consolidation", "cmc.fin.analysis", "cmc.kpi.run",
)
# inputs copied row by row by copy() and revisions; alternatives, entries and mix rows are remapped apart
COPIED_ROWS = ("line_ids", "activity_ids", "cash_flow_ids", "link_ids")


class CmcDecision(models.Model):
    _name = "cmc.decision"
    _inherit = ["cmc.decision", "mail.thread"]
    _cmc_output_fields = WORKFLOW
    # why the last five: no figure depends on them, they are asked at submission (horizon: approval threshold, period warning)
    _cmc_editable_when_done = (
        "qualitative_aspects", "proposed_alternative_id", "assumptions", "horizon_periods", "horizon_start", "center_id", "cost_object_id",
    )

    number = fields.Char(readonly=True, copy=False, index=True)
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", check_company=True, index=True, domain="[('cmc_center_type', '!=', False)]",
    )
    cost_object_id = fields.Many2one("cmc.cost.object", string="Cost Object", check_company=True)
    horizon_periods = fields.Integer(string="Horizon (Months)")
    horizon_start = fields.Date(string="Horizon Start")
    assumptions = fields.Text()
    qualitative_aspects = fields.Text()
    proposed_alternative_id = fields.Many2one(
        "cmc.decision.alternative", string="Proposed Outcome", ondelete="set null", copy=False,
        domain="[('decision_id', '=', id)]",
    )
    link_ids = fields.One2many("cmc.decision.link", "decision_id", string="Attached Analyses")
    document_state = fields.Selection(DOCUMENT_STATES, string="Document Status", default="draft", required=True, readonly=True, copy=False)
    # why the group: the frozen document holds figures of the company; _cmc_document() hands the rest to the others
    snapshot = fields.Json(readonly=True, copy=False, groups=TOTAL_GROUPS)
    submitted_by_id = fields.Many2one("res.users", string="Submitted by", readonly=True, copy=False)
    submitted_on = fields.Datetime(readonly=True, copy=False)
    decided_by_id = fields.Many2one("res.users", string="Decided by", readonly=True, copy=False)
    decided_on = fields.Datetime(readonly=True, copy=False)
    decided_reason = fields.Text(string="Reason of the Decision", readonly=True, copy=False)
    approval_required = fields.Integer(string="Approvals Required", readonly=True, copy=False)
    preparer_ids = fields.Many2many(
        "res.users", "cmc_decision_preparer_rel", "decision_id", "user_id", string="Prepared by", readonly=True, copy=False,
        help="Who changed the inputs or the rows of the decision: none of them approves it.",
    )
    approval_ids = fields.One2many("cmc.decision.approval", "decision_id", string="Approvals", copy=False)
    approval_label = fields.Char(string="Approvals Given", compute="_compute_approval_label")
    revision_of_id = fields.Many2one("cmc.decision", string="Revision of", readonly=True, copy=False, index="btree_not_null")
    expost_ids = fields.One2many("cmc.decision.expost", "decision_id", string="Ex-post Checks", copy=False)

    _number_uniq = models.UniqueIndex("(company_id, number)", "The decision number is unique per company.")

    @api.depends("approval_ids", "approval_required")
    def _compute_approval_label(self):
        for decision in self:
            decision.approval_label = decision.approval_required and self.env._(
                "%(done)s of %(required)s approvals", done=len(decision.approval_ids), required=decision.approval_required,
            )

    @api.constrains("proposed_alternative_id")
    def _check_proposed_alternative(self):
        if any(d.proposed_alternative_id and d.proposed_alternative_id.decision_id != d for d in self):
            raise ValidationError(self.env._("The proposed outcome is an alternative of this decision."))

    # ---- CRUD and locks --------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        engine = self._cmc_state_unlocked()
        refusal = self.env._("Number and workflow of a decision are written by its actions only.")
        if not engine and ("default_preparer_ids" in self.env.context or any(vals.get(fname) for vals in vals_list for fname in WORKFLOW)):
            raise UserError(refusal)
        decisions = super().create(vals_list)
        # checked on the records too: a default_ in the context fills vals only inside super().create()
        if not engine and any(
            d.document_state != "draft" or d.approval_ids
            or any(d[fname] for fname in WORKFLOW if fname not in ("document_state", "preparer_ids"))
            for d in decisions
        ):
            raise UserError(refusal)
        decisions._cmc_complete_document()
        if not engine:
            decisions._cmc_add_preparer()
        return decisions

    def write(self, vals):
        changed = set() if self._cmc_state_unlocked() else set(vals) - set(self.env["mail.thread"]._fields)
        if changed:
            self._cmc_check_document_open()
        res = super().write(vals)
        # the approvals and the ex-post checks do not prepare the decision
        if changed - {"approval_ids", "expost_ids"}:
            self._cmc_add_preparer()
        return res

    def unlink(self):
        self._cmc_check_document_open()
        return super().unlink()

    def _cmc_check_document_open(self):
        closed = self.filtered(lambda decision: decision.document_state != "draft")
        if closed:
            raise UserError({
                "evaluation": self.env._("Decision in evaluation: bring it back to draft to change it."),
                "approved": self.env._("Decision approved: create a revision."),
                "rejected": self.env._("Decision rejected: create a revision."),
                "archived": self.env._("Decision archived: create a revision."),
            }[closed[0].document_state])

    def _cmc_add_preparer(self, users=None):
        users = users or self.env.user
        # why sudo: engine field, written on the decision the caller has just been allowed to change
        missing = self.sudo().filtered(lambda decision: users - decision.preparer_ids)
        if missing:
            missing.with_context(cmc_run_state=CMC_RUN_STATE).write({"preparer_ids": [Command.link(user.id) for user in users]})

    def _cmc_check_editable(self):
        # who cannot write the decision is told that, not why its inputs are locked
        self.check_access("write")
        # the rows of the decision come through here: the document locks them whatever the run says
        self._cmc_check_document_open()
        super()._cmc_check_editable()

    def action_reset_to_draft(self):
        self.check_access("write")
        self._cmc_check_document_open()
        return super().action_reset_to_draft()

    def _cmc_reset_values(self):
        return {fname: value for fname, value in super()._cmc_reset_values().items() if fname not in WORKFLOW}

    # ---- number and current situation ------------------------------------

    def _cmc_complete_document(self):
        """Number and «Current situation» for the decisions that have none."""
        sequences = {}
        engine = self.with_context(cmc_run_state=CMC_RUN_STATE)
        for decision in engine.filtered(lambda d: not d.number).sorted(lambda d: (d.date, d.id)):
            company = decision.company_id
            if company not in sequences:
                sequences[company] = self._cmc_sequence(company)
            decision.number = sequences[company].next_by_id(sequence_date=decision.date)
        engine.env["cmc.decision.alternative"].create([
            {"decision_id": decision.id, "name": self.env._("Current situation"), "sequence": 0, "is_current": True}
            for decision in engine.filtered(lambda d: not d.alternative_ids.filtered("is_current"))
        ])

    def _cmc_sequence(self, company):
        # why sudo: the counter of the company is created at its first decision; users have no right on sequences
        Sequence = self.env["ir.sequence"].sudo()
        return Sequence.search([("code", "=", "cmc.decision"), ("company_id", "=", company.id)], limit=1) or Sequence.create({
            "name": "Decisions %s" % company.name, "code": "cmc.decision", "company_id": company.id, "prefix": "DEC-%(range_year)s-",
            "padding": 3, "use_date_range": True, "implementation": "no_gap",
        })

    @api.model
    def _cmc_migrate_documents(self):
        # why sudo: the upgrade numbers the decisions of every company
        self.sudo().search([("number", "=", False)], order="date, id")._cmc_complete_document()

    @api.model
    def _cmc_assign_approvers(self):
        """Install / upgrade: the active users who are Direction and not Analyst approve. Others: the administrator's choice."""
        users = self.env["res.users"].sudo().search([("share", "=", False)]).filtered(
            lambda u: u.has_group("cmc_base.group_cmc_direction") and not u.has_group("cmc_base.group_cmc_user")
        )
        self.env.ref(APPROVER).sudo().write({"user_ids": [Command.link(user.id) for user in users]})

    # ---- copy and revision ------------------------------------------------

    def copy(self, default=None):
        copies = self.browse()
        for decision in self:
            new = super(CmcDecision, decision).copy(default)
            decision._cmc_copy_rows(new)
            # what is copied was written by the author of the original
            new._cmc_add_preparer(decision.create_uid | decision.sudo().preparer_ids)  # why sudo: the whole set, see _cmc_approvers
            copies |= new
        return copies

    def _cmc_copy_rows(self, new):
        current = self.alternative_ids.filtered("is_current")
        mapping = {current: new.alternative_ids.filtered("is_current")}
        mapping[current].horizon_years = current.horizon_years
        for alternative in self.alternative_ids - current:
            mapping[alternative] = alternative.copy({"decision_id": new.id})
        for fname in COPIED_ROWS:
            rows = self[fname]
            if rows:
                rows.create([{**vals, "decision_id": new.id} for vals in rows.copy_data()])
        # why engine: a revision keeps the proposed entries as such
        self.env["cmc.decision.entry"].with_context(cmc_run_state=CMC_RUN_STATE).create([{
            "is_proposed": entry.is_proposed, "engine_classification": entry.engine_classification,
            "decision_id": new.id, "sequence": entry.sequence, "name": entry.name, "entry_type": entry.entry_type,
            "element_id": entry.element_id.id, "minimum_commitment": entry.minimum_commitment,
            "chosen_classification": entry.chosen_classification, "classification_reason": entry.classification_reason,
            "amount_ids": [
                Command.create({"alternative_id": mapping[cell.alternative_id].id, "amount": cell.amount}) for cell in entry.amount_ids
            ],
        } for entry in self.entry_ids])
        self.env["cmc.decision.flow"].create([{
            "decision_id": new.id, "alternative_id": mapping[flow.alternative_id].id, "year": flow.year, "kind": flow.kind,
            "amount": flow.amount, "element_id": flow.element_id.id,
        } for flow in self.flow_ids])
        lines = {}
        for line in self.mix_line_ids:
            lines[line] = line.copy({"decision_id": new.id})
        resources = {}
        for resource in self.mix_resource_ids:
            vals = {"decision_id": new.id, "name": resource.name, "capacity_analysis_id": resource.capacity_analysis_id.id}
            # without a reason the capacity was the proposed one: propose it again
            if resource.capacity_reason or not resource.capacity_analysis_id:
                vals.update(capacity=resource.capacity, capacity_reason=resource.capacity_reason)
            resources[resource] = resource.create(vals)
        self.env["cmc.decision.mix.consumption"].create([{
            "decision_id": new.id, "mix_line_id": lines[cell.mix_line_id].id, "resource_id": resources[cell.resource_id].id,
            "quantity": cell.quantity,
        } for cell in self.mix_consumption_ids])
        if self.proposed_alternative_id:
            new.proposed_alternative_id = mapping[self.proposed_alternative_id]

    def action_create_revision(self):
        self.ensure_one()
        self.check_access("write")
        if self.document_state not in ("approved", "rejected"):
            raise UserError(self.env._("Only an approved or rejected decision is revised."))
        revision = self.copy()
        revision.with_context(cmc_run_state=CMC_RUN_STATE).revision_of_id = self
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": revision.id, "view_mode": "form"}

    # ---- snapshot ---------------------------------------------------------

    def _cmc_excluded_items(self):
        """[{"name", "classification", "amount"}]: what is shown and left out of the differential result."""
        self.ensure_one()
        current = self.alternative_ids.filtered("is_current")
        items = []
        if self.book_value:
            items.append({"name": self.env._("Net book value"), "classification": "sunk", "amount": self.book_value})
        for entry in self.entry_ids.filtered(lambda entry: entry.classification in EXCLUDED):
            amount = sum(entry.amount_ids.filtered(lambda cell: cell.alternative_id == current).mapped("amount"))
            items.append({"name": entry.name, "classification": entry.classification, "amount": amount})
        items += [
            {"name": self.env._("Revenue of year %s", flow.year), "classification": "irrelevant", "amount": flow.amount}
            for flow in self.flow_ids if not flow.relevant and flow.alternative_id == current
        ]
        return items

    def _cmc_horizon_label(self):
        if self.decision_type == "replace":
            return self.env._("%s years", self.horizon_years)
        start = format_date(self.env, self.horizon_start) if self.horizon_start else "-"
        return self.env._("%(months)s months from %(start)s", months=self.horizon_periods, start=start)

    def _cmc_document_vals(self):
        self.ensure_one()
        alternatives = self.alternative_ids
        entries = []
        for entry in self.entry_ids:
            amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
            entries.append({
                "name": entry.name, "entry_type": entry.entry_type, "classification": entry.classification,
                "classification_reason": entry.classification_reason or "", "is_reclassified": entry.is_reclassified,
                "amounts": [amounts.get(alternative, 0.0) for alternative in alternatives],
            })
        return {
            "number": self.number, "title": self.name,
            "type": dict(self._fields["decision_type"]._description_selection(self.env))[self.decision_type],
            "customer": self.partner_id.display_name or "",
            "object": self.center_id.display_name or self.cost_object_id.display_name or "",
            "horizon": self._cmc_horizon_label(), "assumptions": self.assumptions or "",
            "qualitative_aspects": self.qualitative_aspects or "", "proposed_outcome": self.proposed_alternative_id.name or "",
            "alternatives": [{
                "name": a.name, "is_current": a.is_current, "benefits": a.benefits, "costs": a.costs, "differential": a.differential,
                "total_cost": a.total_cost, "excluded_total": a.excluded_total,
            } for a in alternatives],
            "entries": entries, "quote": self._cmc_quote_rows(),
            "excluded": self._cmc_excluded_items(),
            "links": [{"name": link.name, "res_model": link.res_model, "res_id": link.res_id} for link in self.link_ids],
        }

    # ---- workflow ---------------------------------------------------------

    def _cmc_check_complete(self):
        self.ensure_one()
        if missing := self._cmc_missing():
            raise UserError("\n".join(missing))

    def _cmc_missing(self):
        """Every sentence about what a submission still needs, so that one message tells all (extension point)."""
        self.ensure_one()
        sentences = []
        if len(self.alternative_ids) < 2:
            sentences.append(self.env._("At least two alternatives are needed."))
        if not self.proposed_alternative_id or not (self.qualitative_aspects or "").strip():
            sentences.append(self.env._("Enter the proposed outcome and the qualitative aspects before submitting for evaluation."))
        horizon = ("horizon_years",) if self.decision_type == "replace" else ("horizon_periods",)
        missing = [fname for fname in (*horizon, "horizon_start", "assumptions") if not self[fname]]
        if not self._cmc_has_object():
            missing.insert(0, "center_id")
        if missing:
            labels = self.fields_get(missing, ["string"])
            sentences.append(self.env._(
                "Enter %s before submitting for evaluation.", ", ".join(labels[fname]["string"] for fname in missing)
            ))
        return sentences

    def _cmc_has_object(self):
        return bool(self.center_id or self.cost_object_id)

    def _cmc_approvers(self):
        """Users of the company who may approve this decision: who prepared it may not."""
        self.ensure_one()
        # why sudo: the approvers must be found whatever the preparer can read of the users
        users = self.env.ref(APPROVER).sudo().all_user_ids
        # why sudo: the whole set, whatever users the caller can read
        preparers = self.create_uid | self.env.user | self.sudo().preparer_ids
        return users.filtered(lambda u: u.active and not u.share and self.company_id in u.company_ids and u not in preparers)

    def _cmc_amount_at_stake(self):
        """Amount the threshold of the second approval is compared with (extension point)."""
        self.ensure_one()
        # a mix has no differential: what it decides is its total contribution
        if self.decision_type == "mix":
            return abs(self.mix_total_mc)
        return max(abs(alternative.differential) for alternative in self.alternative_ids)

    def action_submit(self):
        self.check_access("write")
        for decision in self:
            if decision.document_state != "draft":
                raise UserError(self.env._("Only a draft decision is submitted."))
            decision._cmc_check_complete()
            approvers = decision._cmc_approvers()
            if not approvers:
                raise UserError(self.env._(
                    "Nobody of %s can approve this decision: ask the administrator to give the right «Approve decisions».",
                    decision.company_id.name,
                ))
            if decision.state == "draft":
                decision.action_compute()
            threshold = decision.company_id.cmc_decision_approval_threshold
            required = 2 if decision.currency_id.compare_amounts(decision._cmc_amount_at_stake(), threshold) >= 0 else 1
            if len(approvers) < required:
                raise UserError(self.env._(
                    "This decision needs %(required)s approvals and %(available)s user(s) can give them: ask the administrator "
                    "to give the right «Approve decisions».", required=required, available=len(approvers),
                ))
            decision.with_context(cmc_run_state=CMC_RUN_STATE).write({
                "document_state": "evaluation", "snapshot": decision._cmc_document_vals(), "submitted_by_id": self.env.uid,
                "submitted_on": fields.Datetime.now(),
                "approval_required": required,
            })
            # why sudo: posting asks for more rights on the followers than the preparer has
            decision.sudo().message_post(
                body=self.env._("Decision %s submitted for approval.", decision.number), message_type="notification",
                subtype_xmlid="mail.mt_note", partner_ids=approvers.partner_id.ids,
            )
        return True

    def _cmc_check_approval(self, reason, missing_reason):
        """The checks shared by Approve and Reject; returns the reason."""
        self.ensure_one()
        # why sudo(False): a sudo() caller keeps his own company rules and rights
        decision = self.sudo(False)
        decision.check_access("read")
        if decision.document_state != "evaluation":
            raise UserError(self.env._("Only a decision in evaluation is approved or rejected."))
        if not (reason or "").strip():
            raise UserError(missing_reason)
        # why sudo: the whole set, whatever users the approver can read
        if self.env.user in decision.create_uid | decision.submitted_by_id | decision.sudo().preparer_ids:
            raise UserError(self.env._("Who prepared the decision cannot approve it."))
        if not self.env.user.has_group(APPROVER):
            raise AccessError(self.env._("Only a user with the right «Approve decisions» approves or rejects."))
        return reason.strip()

    def _cmc_decide(self, vals, message):
        # why sudo: the approver reads the decision and writes nothing but through these actions
        engine = self.sudo().with_context(cmc_run_state=CMC_RUN_STATE)
        engine.write(vals)
        engine.message_post(body=message, subtype_xmlid="mail.mt_note")

    def action_approve(self, reason=None):
        for decision in self:
            reason_text = decision._cmc_check_approval(reason, self.env._("Enter the reason for the approval."))
            # two approvals at the same time must be counted one after the other
            decision._cmc_lock_rows()
            decision.invalidate_recordset(["document_state", "approval_ids"])
            if decision.document_state != "evaluation":
                raise UserError(self.env._("Only a decision in evaluation is approved or rejected."))
            if self.env.user in decision.approval_ids.user_id:
                raise UserError(self.env._("You have already approved this decision: the next approval is of another person."))
            # why sudo: approvals are engine rows, read-only for everybody
            self.env["cmc.decision.approval"].with_context(cmc_run_state=CMC_RUN_STATE).sudo().create(
                {"decision_id": decision.id, "user_id": self.env.uid, "reason": reason_text}
            )
            vals = {}
            if len(decision.approval_ids) >= decision.approval_required:
                vals = {
                    "document_state": "approved", "decided_by_id": self.env.uid, "decided_on": fields.Datetime.now(),
                    "decided_reason": reason_text,
                }
            decision._cmc_decide(vals, self.env._("Approval: %s", reason_text))
        return True

    def action_reject(self, reason=None):
        for decision in self:
            reason_text = decision._cmc_check_approval(reason, self.env._("Enter the reason for the rejection."))
            decision._cmc_decide({
                "document_state": "rejected", "decided_by_id": self.env.uid, "decided_on": fields.Datetime.now(),
                "decided_reason": reason_text,
            }, self.env._("Rejection: %s", reason_text))
        return True

    def action_back_to_draft(self):
        self.check_access("write")
        if any(decision.document_state != "evaluation" for decision in self):
            self.filtered(lambda d: d.document_state != "evaluation")._cmc_check_document_open()
            raise UserError(self.env._("Only a decision in evaluation is brought back to draft."))
        # why sudo: approvals are engine rows, read-only for everybody
        self.approval_ids.with_context(cmc_run_state=CMC_RUN_STATE).sudo().unlink()
        self.with_context(cmc_run_state=CMC_RUN_STATE).write({
            "document_state": "draft", "snapshot": False, "submitted_by_id": False, "submitted_on": False, "approval_required": 0,
        })
        self.filtered(lambda decision: decision.state == "done").action_reset_to_draft()
        return True

    def action_archive_decision(self):
        self.check_access("write")
        if any(decision.document_state not in ("approved", "rejected") for decision in self):
            raise UserError(self.env._("Only an approved or rejected decision is archived."))
        self.with_context(cmc_run_state=CMC_RUN_STATE).write({"document_state": "archived"})
        return True

    def action_open_approve(self):
        return self._cmc_open_reason("approve", self.env._("Approve"))

    def action_open_reject(self):
        return self._cmc_open_reason("reject", self.env._("Reject"))

    def _cmc_open_reason(self, outcome, title):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "res_model": "cmc.decision.decide", "view_mode": "form", "target": "new", "name": title,
            "context": {"default_decision_id": self.id, "default_outcome": outcome},
        }

    # ---- compute -----------------------------------------------------------

    def _cmc_compute(self):
        super()._cmc_compute()
        for decision in self.filtered("link_ids"):
            for model in set(decision.link_ids.mapped("res_model")):
                ids = decision.link_ids.filtered(lambda link: link.res_model == model).mapped("res_id")
                # why sudo: the usage pins the attached runs whatever the user's rules show
                decision._cmc_record_usage(self.env[model].sudo().browse(ids))


class CmcDecisionLink(models.Model):
    _name = "cmc.decision.link"
    _inherit = ["cmc.decision.row.mixin"]
    _description = "Analysis attached to a decision"
    _order = "id"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    res_model = fields.Char(required=True)
    res_id = fields.Many2oneReference(model_field="res_model", required=True)
    name = fields.Char(compute="_compute_name")
    run_ref = fields.Reference(selection="_cmc_run_models", string="Analysis", compute="_compute_run_ref", readonly=False)

    @api.model
    def _cmc_run_models(self):
        return [(model, self.env["ir.model"]._get(model).name) for model in RUN_MODELS if model in self.env]

    @api.depends("res_model", "res_id")
    def _compute_run_ref(self):
        for link in self:
            known = link.res_model in RUN_MODELS and link.res_model in self.env and link.res_id
            link.run_ref = "%s,%s" % (link.res_model, link.res_id) if known else False

    @api.depends("res_model", "res_id")
    def _compute_name(self):
        for link in self:
            link.name = self.env[link.res_model].browse(link.res_id).display_name if link.res_model in self.env else False

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._cmc_ref_vals(vals) for vals in vals_list])

    def write(self, vals):
        return super().write(self._cmc_ref_vals(vals))

    def _cmc_ref_vals(self, vals):
        """«Analysis» is how a person writes the two stored columns."""
        if "run_ref" not in vals:
            return vals
        vals = dict(vals)
        ref = self._fields["run_ref"].convert_to_cache(vals.pop("run_ref"), self)
        model, _sep, res_id = (ref or "").partition(",")
        vals.update(res_model=model or False, res_id=int(res_id or 0))
        return vals

    @api.constrains("res_model", "res_id", "decision_id")
    def _check_target(self):
        mixin = self.env.registry["cmc.run.mixin"]
        for link in self:
            if link.res_model not in self.env or not isinstance(self.env[link.res_model], mixin):
                raise ValidationError(self.env._("Only a computation run can be attached to a decision."))
            target = self.env[link.res_model].browse(link.res_id)
            target.check_access("read")
            if not target.exists() or target.company_id != link.company_id:
                raise ValidationError(self.env._("The attached analysis belongs to the company of the decision."))


class CmcDecisionApproval(models.Model):
    _name = "cmc.decision.approval"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Decision approval"
    _order = "date, id"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    user_id = fields.Many2one("res.users", string="Approver", required=True)
    date = fields.Datetime(required=True, default=fields.Datetime.now)
    reason = fields.Text(required=True)


class CmcDecisionExpost(models.Model):
    _name = "cmc.decision.expost"
    _inherit = ["cmc.decision.guard.mixin"]
    _description = "Decision ex-post check"
    _order = "date_from, id"
    _cmc_engine_fields = ("expected", "variance", "is_unfavorable")
    _cmc_is_preparation = False

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="decision_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="decision_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    expected = fields.Monetary(compute="_compute_expected", store=True)
    actual = fields.Monetary()
    variance = fields.Monetary(compute="_compute_variance", store=True)
    is_unfavorable = fields.Boolean(compute="_compute_variance", store=True)
    comment = fields.Text()

    _dates_ordered = models.Constraint("CHECK(date_from <= date_to)", "The period end date cannot precede its start date.")

    @api.depends("decision_id", "date_from", "date_to")
    def _compute_expected(self):
        for check in self:
            decision = check.decision_id
            differential = decision.proposed_alternative_id.differential
            # why whole: an order happens once, no share of a horizon
            if decision.decision_type in ("special_order", "quote"):
                check.expected = differential
                continue
            horizon = decision.horizon_years * 12 if decision.decision_type == "replace" else decision.horizon_periods
            months = 0
            if check.date_from and check.date_to:
                months = (check.date_to.year - check.date_from.year) * 12 + check.date_to.month - check.date_from.month + 1
            # why the months of the source: the amounts of a drop cover them, not the horizon
            covered = decision.source_months or horizon
            check.expected = differential * months / covered if covered else 0.0

    @api.depends("expected", "actual")
    def _compute_variance(self):
        for check in self:
            check.variance = check.actual - check.expected
            # why the fallback: a row just added on screen may not know its decision yet
            currency = check.currency_id or check.env.company.currency_id
            check.is_unfavorable = currency.compare_amounts(check.variance, 0.0) < 0

    @api.constrains("decision_id")
    def _check_approved(self):
        if any(check.decision_id.document_state != "approved" for check in self):
            raise ValidationError(self.env._("The ex-post check is recorded on approved decisions only."))
        # why refused: the differential of a mix is zero, the one of an investment a present value: neither is the margin of a period
        if any(check.decision_id.decision_type in NO_EXPOST for check in self):
            raise ValidationError(self.env._("The ex-post check is not available for a product mix or an investment: compare the figures by hand."))

    @api.constrains("actual", "comment", "date_from", "date_to", "decision_id")
    def _check_comment(self):
        if any(check.is_unfavorable and not (check.comment or "").strip() for check in self):
            raise ValidationError(self.env._("Comment the unfavorable variance."))


class CmcDecisionDecide(models.TransientModel):
    _name = "cmc.decision.decide"
    _description = "Approve or reject a decision"

    decision_id = fields.Many2one("cmc.decision", required=True, ondelete="cascade")
    outcome = fields.Selection([("approve", "Approve"), ("reject", "Reject")], required=True, default="approve")
    reason = fields.Text()

    def action_confirm(self):
        self.ensure_one()
        method = self.decision_id.action_approve if self.outcome == "approve" else self.decision_id.action_reject
        method(self.reason)
        return {"type": "ir.actions.act_window_close"}
