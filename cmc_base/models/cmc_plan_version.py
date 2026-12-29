import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .cmc_run_mixin import CMC_RUN_STATE
from .cmc_utils import month_range


class CmcPlanVersion(models.Model):
    _name = "cmc.plan.version"
    _inherit = ["cmc.run.mixin"]
    _description = "Plan Version"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    # parent_id is the copy lineage, written once by copy(): an input, not an engine output
    _cmc_input_fields = ("date_from", "date_to", "version_type", "company_id", "currency_id", "currency_rate", "parent_id")
    _cmc_rates_are_inputs = True
    _cmc_has_register = False
    # lineage flags: written by the approval only
    _cmc_revision_fields = ("revision", "is_reference", "superseded")
    _cmc_editable_when_done = _cmc_revision_fields

    # why: same keys as the run mixin (the lock logic reads them); only the label differs
    state = fields.Selection(selection=[("draft", "Draft"), ("done", "Approved")])
    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    version_type = fields.Selection(
        selection=[
            ("budget", "Budget"),
            ("forecast", "Forecast"),
            ("standard", "Standard"),
            ("simulation", "Simulation"),
        ],
        required=True,
        default="budget",
    )
    revision = fields.Integer(readonly=True, copy=False, default=0)
    is_reference = fields.Boolean(readonly=True, copy=False, help="The approved version of its lineage that counts.")
    superseded = fields.Boolean(string="Superseded by Revision", readonly=True, copy=False, help="Replaced by a later approved revision of the same lineage.")
    status = fields.Selection(
        selection=[("draft", "Draft"), ("approved", "Approved"), ("superseded", "Superseded")],
        compute="_compute_status", store=True,
    )
    parent_id = fields.Many2one("cmc.plan.version", string="Copied From", copy=False, readonly=True, index=True)
    assumption_ids = fields.One2many("cmc.plan.version.assumption", "version_id", copy=True)
    rate_ids = fields.One2many(
        "cmc.rate", "origin_id", string="Rate Card", copy=False,
        context={"default_origin_model": "cmc.plan.version"},
    )
    currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_currency_id",
        store=True,
        readonly=False,
        precompute=True,
        required=True,
    )
    currency_rate = fields.Float(
        default=1.0,
        digits=(16, 6),
        help="Company currency units per 1 unit of the version currency.",
    )

    @api.depends("state", "superseded")
    def _compute_status(self):
        for version in self:
            version.status = "draft" if version.state != "done" else "superseded" if version.superseded else "approved"

    @api.depends("company_id")
    def _compute_currency_id(self):
        for version in self:
            version.currency_id = version.company_id.currency_id

    @api.constrains("date_from", "date_to")
    def _check_dates_ordered(self):
        if any(v.date_to < v.date_from for v in self):
            raise ValidationError(self.env._("The end date cannot precede the start date."))

    @api.constrains("currency_rate")
    def _check_currency_rate(self):
        if any(v.currency_rate <= 0 for v in self):
            raise ValidationError(self.env._("The currency rate must be positive."))

    def write(self, vals):
        if not self._cmc_state_unlocked() and not set(self._cmc_revision_fields).isdisjoint(vals):
            raise UserError(self.env._("The revision of a version is set by copying and approving it."))
        return super().write(vals)

    def _cmc_origin_version(self):
        self.ensure_one()
        root = self
        while root.parent_id:
            root = root.parent_id
        return root

    def _cmc_revisions(self):
        """Every version descending from the root of this one (itself included)."""
        lineage = root = self._cmc_origin_version()
        while root:
            # why sudo: a lineage is whole whatever the user's rules show
            root = self.sudo().search([("parent_id", "in", root.ids), ("id", "not in", lineage.ids)])
            lineage |= root
        return lineage.sudo()

    def copy(self, default=None):
        self.ensure_one()
        root_name = re.sub(r" (rev\.\d+|\(copy\))$", "", self.name)
        revision = max(self._cmc_revisions().mapped("revision")) + 1
        default = {"name": "%s rev.%s" % (root_name, revision), "revision": revision, **(default or {}), "parent_id": self.id}
        new = super().copy(default)
        copied = [("cmc.measure.quantity", [("version_id", "=", self.id)], "version_id")]
        if not self._cmc_rates_are_outputs():
            copied.append(("cmc.rate", [("origin_model", "=", self._name), ("origin_id", "=", self.id)], "origin_id"))
        for model, domain, field in copied:
            Model = self.env[model]
            Model.create(Model.search(domain).copy_data({field: new.id}))
        return new

    def unlink(self):
        # the facts of the version go with it (cascade): never silently for an approved one
        self._cmc_check_editable()
        return super().unlink()

    def action_approve(self):
        return self.action_compute()

    def action_compute(self):
        self._cmc_check_manager()
        res = super().action_compute()
        self._cmc_supersede()
        return res

    def _cmc_supersede(self):
        """The approved version is the reference of its lineage; the other approved ones are superseded."""
        unlocked = self.with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        for version in self:
            others = version._cmc_revisions().filtered(lambda other: other != version and other.state == "done")
            unlocked.browse(others.ids).write({"superseded": True, "is_reference": False})
            unlocked.browse(version.id).write({"superseded": False, "is_reference": True})

    def action_cmc_confirm(self):
        raise UserError(self.env._("A plan version is approved, not confirmed."))

    def _cmc_is_confirmed(self):
        return self.state == "done"

    def _cmc_check_period_open(self, recompute=False):
        # approving a version is not recomputing a period
        return

    def action_reset_to_draft(self):
        self._cmc_check_manager()
        res = super().action_reset_to_draft()
        self.with_context(cmc_run_state=CMC_RUN_STATE).sudo().write({"is_reference": False, "superseded": False})
        for version in self:
            approved = version._cmc_revisions().filtered(lambda other: other.state == "done")
            if approved and not approved.filtered("is_reference"):
                # the lineage keeps a reference: the latest approved revision
                latest = max(approved, key=lambda other: (other.revision, other.id))
                latest.with_context(cmc_run_state=CMC_RUN_STATE).sudo().write({"is_reference": True, "superseded": False})
        outputs = self._cmc_rates_are_outputs()
        if outputs:
            # why sudo + sentinel: the rates of a standard are engine results (same as a run reset)
            self.env["cmc.rate"].with_context(cmc_run_state=CMC_RUN_STATE).sudo().search(
                [("origin_model", "=", self._name), ("origin_id", "in", outputs.ids)]
            ).unlink()
        return res

    def _cmc_rates_are_outputs(self):
        return self.filtered(lambda version: version.version_type == "standard")

    def _cmc_not_computed_message(self):
        return self.env._("%(versions)s is not approved: approve the plan version first.", versions=", ".join(self.mapped("display_name")))

    def _cmc_locked_message(self):
        return self.env._("Version %(versions)s is approved: copy it into a new revision to change it.")

    def _cmc_compute(self):
        """An approved version has no results: approving only locks it."""

    def _cmc_check_manager(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves or reopens a plan version."))

    def _cmc_to_company_currency(self, amount):
        self.ensure_one()
        return self.company_id.currency_id.round(amount * self.currency_rate)

    def _cmc_months(self):
        self.ensure_one()
        return month_range(self.date_from, self.date_to)

    def _cmc_scenario_evaluators(self):
        """Profit evaluators producers register with `super() + [...]` (AD-102); entries:
        {"key", "name", "versioned": bool (figures depend on the version), "param_model": optional model name of the
        parameter (e.g. "cmc.cvr"), "prepare": callable(version, param=None) -> {"inputs": {path: float},
        "evaluate": callable(values) -> {(center_id, element_id, month): signed amount}, "labels": optional {path: str}}}."""
        return []

    def _cmc_scenario_evaluator_selection(self, versioned_only=False):
        return [
            (entry["key"], entry["name"])
            for entry in self._cmc_scenario_evaluators()
            if entry.get("versioned") or not versioned_only
        ]

    def _cmc_scenario_evaluator(self, key):
        for entry in self._cmc_scenario_evaluators():
            if entry["key"] == key:
                return entry
        raise UserError(self.env._("No module provides the scenario evaluator %s.", key))


class CmcPlanVersionAssumption(models.Model):
    _name = "cmc.plan.version.assumption"
    _description = "Plan Version Assumption"
    _order = "id"

    version_id = fields.Many2one("cmc.plan.version", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="version_id.company_id", store=True, index=True)
    name = fields.Char(required=True)
    note = fields.Text()
