"""FS-0410 US-07: the action plan. The new rules hold for actions that start from a run of a model version (DL-366, DL-454)."""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# why: the state of an action moves through its buttons only; an object() cannot travel over RPC
PLAN_STATE = object()
REALIZED_FIELDS = ("realized_benefit", "realized_benefit_date", "realized_evidence")


class CmcAbmInitiative(models.Model):
    _inherit = "cmc.abm.initiative"

    simulation_id = fields.Many2one("cmc.abm.simulation", ondelete="set null", index="btree_not_null", check_company=True)
    state = fields.Selection(
        [("proposed", "Proposed"), ("approved", "Approved"), ("in_progress", "In progress"), ("realized", "Realized"),
         ("abandoned", "Abandoned")],
        required=True, default="proposed", readonly=True, copy=False,
    )
    scope = fields.Selection([("operational", "Operational"), ("strategic", "Strategic")], required=True, default="operational")
    strategic_lever = fields.Selection(
        [("prices", "Prices"), ("service_menu", "Service menu"), ("substitution", "Substitution"), ("redesign", "Redesign"),
         ("process", "Processes"), ("policy", "Policies"), ("technology", "Technology"), ("elimination", "Elimination")],
    )
    cost_object_ids = fields.Many2many("cmc.cost.object", string="Cost Objects", check_company=True)
    expected_benefit = fields.Monetary()
    expected_benefit_date = fields.Date(string="Expected By")
    realized_benefit = fields.Monetary(copy=False)
    realized_benefit_date = fields.Date(string="Realized On", copy=False)
    realized_evidence = fields.Text(string="Evidence of the Benefit", copy=False, help="Spending in the ledger or FTE redeployed.")
    elimination_warning = fields.Text(compute="_compute_elimination_warning")
    elimination_confirmed = fields.Boolean(string="Confirmed Anyway", copy=False)
    # what the form lets this user touch; the server rules are in write and in the actions
    cmc_moves = fields.Boolean(compute="_compute_cmc_profile")
    cmc_records = fields.Boolean(compute="_compute_cmc_profile")

    @api.depends("owner_id")
    @api.depends_context("uid")
    def _compute_cmc_profile(self):
        manager = self.env.user.has_group("cmc_base.group_cmc_manager")
        for action in self:
            action.cmc_records = manager
            action.cmc_moves = manager or action.owner_id == self.env.user

    def _cmc_in_version(self):
        # why sudo: the owner reads his action, not necessarily its run
        return self.filtered(lambda action: action.sudo().baseline_run_id.model_id)

    def _cmc_last_lever_message(self):
        return self.env._("Elimination is the last lever: have you considered prices, substitution, redesign and processes?")

    @api.depends("strategic_lever", "baseline_run_id")
    @api.depends_context("lang")
    def _compute_elimination_warning(self):
        warned = self._cmc_in_version().filtered(lambda action: action.strategic_lever == "elimination")
        warned.elimination_warning = self._cmc_last_lever_message()
        (self - warned).elimination_warning = False

    @api.constrains("owner_id", "baseline_run_id")
    def _check_owner(self):
        if self._cmc_in_version().filtered(lambda action: not action.owner_id):
            raise ValidationError(self.env._("Indicate who removes or redeploys the resources."))

    @api.constrains("realized_benefit", "realized_evidence", "baseline_run_id")
    def _check_evidence(self):
        if self._cmc_in_version().filtered(lambda action: action.realized_benefit and not (action.realized_evidence or "").strip()):
            raise ValidationError(self.env._("Attach the evidence of the benefit (spending or FTE)."))

    @api.constrains("strategic_lever", "elimination_confirmed", "baseline_run_id")
    def _check_last_lever(self):
        if self._cmc_in_version().filtered(lambda action: action.strategic_lever == "elimination" and not action.elimination_confirmed):
            raise ValidationError(self._cmc_last_lever_message())

    @api.model_create_multi
    def create(self, vals_list):
        actions = super().create(vals_list)
        if not self.env.su and actions.filtered(lambda a: a.state != "proposed" or a.realized_benefit or a.realized_evidence):
            raise UserError(self.env._("An action is created as proposed: its buttons move it on."))
        return actions

    def write(self, vals):
        if "state" in vals and self.env.context.get("cmc_plan_state") is not PLAN_STATE:
            raise UserError(self.env._("Use the buttons of the action to change its state."))
        recorded = [fname for fname in REALIZED_FIELDS if fname in vals]
        if recorded:
            if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
                raise AccessError(self.env._("Only a Controlling Manager records the realized benefit."))
            if any(vals[fname] for fname in recorded) and self.filtered(lambda a: a.state not in ("in_progress", "realized")):
                raise UserError(self.env._("The benefit is recorded on an action in progress."))
        res = super().write(vals)
        if vals.get("realized_benefit"):
            super(CmcAbmInitiative, self.filtered(lambda a: not a.realized_benefit_date)).write({"realized_benefit_date": fields.Date.context_today(self)})
            self.filtered(lambda a: a.state == "in_progress")._cmc_set_state("realized")
        return res

    def _cmc_set_state(self, state):
        # why sudo: Direction and the owner only read the action; the button they were allowed to press writes its state
        self.sudo().with_context(cmc_plan_state=PLAN_STATE).write({"state": state})

    def _cmc_check_owner_or_manager(self):
        self.check_access("read")
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager") and self.filtered(
                lambda action: action.owner_id != self.env.user):
            raise AccessError(self.env._("Only the owner of an action or a Controlling Manager moves it on."))

    def action_cmc_approve(self):
        """Controller: every action; Direction: the strategic ones; never the Analyst (DL-450)."""
        self.check_access("read")
        user = self.env.user
        if not self.env.su and not user.has_group("cmc_base.group_cmc_manager") and (
            user.has_group("cmc_base.group_cmc_user") or not user.has_group("cmc_base.group_cmc_direction")
            or self.filtered(lambda action: action.scope != "strategic")
        ):
            raise AccessError(self.env._(
                "A Controlling Manager approves the actions; Direction approves the strategic ones."))
        if self.filtered(lambda action: action.state != "proposed"):
            raise UserError(self.env._("Only a proposed action is approved."))
        self._cmc_set_state("approved")
        return True

    def action_cmc_start(self):
        self._cmc_check_owner_or_manager()
        if self.filtered(lambda action: action.state != "approved"):
            raise UserError(self.env._("Only an approved action is started."))
        self._cmc_set_state("in_progress")
        return True

    def action_cmc_abandon(self):
        self._cmc_check_owner_or_manager()
        if self.filtered(lambda action: action.state in ("realized", "abandoned")):
            raise UserError(self.env._("A closed action cannot be abandoned."))
        self._cmc_set_state("abandoned")
        return True


class CmcAbmPlanSummary(models.TransientModel):
    _name = "cmc.abm.plan.summary"
    _description = "ABM Action Plan Summary"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    expected_benefit = fields.Monetary(compute="_compute_figures")
    realized_benefit = fields.Monetary(compute="_compute_figures")
    realization_percent = fields.Float(string="Realized (%)", compute="_compute_figures")
    action_count = fields.Integer(string="Actions", compute="_compute_figures")
    abandoned_count = fields.Integer(string="Abandoned Actions", compute="_compute_figures")

    @api.depends_context("lang")
    def _compute_display_name(self):
        self.display_name = self.env._("Action Plan Summary")

    @api.depends("company_id")
    def _compute_figures(self):
        figures = {
            (company.id, state): values for company, state, *values in self.env["cmc.abm.initiative"]._read_group(
                [("company_id", "in", self.company_id.ids)], ["company_id", "state"],
                ["expected_benefit:sum", "realized_benefit:sum", "__count"])
        }
        for summary in self:
            mine = {state: values for (company, state), values in figures.items() if company == summary.company_id.id}
            expected = sum(values[0] for values in mine.values())
            realized = sum(values[1] for values in mine.values())
            summary.expected_benefit = expected
            summary.realized_benefit = realized
            summary.realization_percent = realized / expected * 100.0 if expected else 0.0
            summary.action_count = sum(values[2] for values in mine.values())
            summary.abandoned_count = mine.get("abandoned", (0, 0, 0))[2]
