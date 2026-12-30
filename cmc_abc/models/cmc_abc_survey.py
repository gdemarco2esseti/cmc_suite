from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_round, format_date

# why: the state of a survey moves through its actions only; an object() cannot travel over RPC
SURVEY_STATE = object()
# what a compiler without the Analyst profile may write on a line
ANSWER_FIELDS = {"percent", "ideal_driver", "ideal_object_code"}


class CmcAbcSurvey(models.Model):
    _name = "cmc.abc.survey"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "ABC Time Survey"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Campaign", required=True)
    model_id = fields.Many2one(
        "cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="model_id.company_id", store=True, index=True)
    resource_id = fields.Many2one(
        "cmc.abc.resource", string="Group of People", required=True, ondelete="cascade", index=True, check_company=True,
        domain="[('model_id', '=', model_id), ('cost_type', '=', 'effort')]",
    )
    center_id = fields.Many2one(related="resource_id.center_id", store=True, index=True)
    group_name = fields.Char(related="resource_id.name", string="Group")
    headcount = fields.Float(compute="_compute_headcount", store=True, readonly=False, precompute=True)
    user_id = fields.Many2one("res.users", string="Compiler", required=True, index=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    state = fields.Selection(
        [("to_fill", "To fill in"), ("filled", "Filled in"), ("approved", "Approved")], required=True, default="to_fill", readonly=True, copy=False,
    )
    line_ids = fields.One2many("cmc.abc.survey.line", "survey_id", string="Shares")
    total_percent = fields.Float(string="Total (%)", compute="_compute_total_percent", store=True, aggregator=None)
    # what the form lets this user touch; the server rules are in write and in the actions
    cmc_prepares = fields.Boolean(compute="_compute_cmc_profile")
    cmc_approves = fields.Boolean(compute="_compute_cmc_profile")

    @api.depends_context("uid")
    def _compute_cmc_profile(self):
        self.cmc_prepares = self.env.user.has_group("cmc_base.group_cmc_user")
        self.cmc_approves = self.env.user.has_group("cmc_base.group_cmc_manager")

    @api.depends("resource_id")
    def _compute_headcount(self):
        for survey in self:
            survey.headcount = survey.resource_id.headcount

    @api.depends("line_ids.percent")
    def _compute_total_percent(self):
        for survey in self:
            survey.total_percent = sum(survey.line_ids.mapped("percent"))

    @api.constrains("resource_id", "model_id", "date_from", "date_to")
    def _check_group(self):
        for survey in self:
            if survey.resource_id.model_id != survey.model_id:
                raise ValidationError(self.env._("%s: the group belongs to another model version.", survey.name))
            if survey.date_from > survey.date_to:
                raise ValidationError(self.env._("%s: the period ends before it starts.", survey.name))

    # ---- CRUD ---------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("state", "to_fill") != "to_fill" for vals in vals_list):
            raise UserError(self.env._("A survey is created to be filled in."))
        vals_list = [dict(vals) for vals in vals_list]
        Resource = self.env["cmc.abc.resource"]
        resources = Resource.browse([vals["resource_id"] for vals in vals_list])
        for vals, resource in zip(vals_list, resources):
            if not vals.get("user_id"):
                vals["user_id"] = self._cmc_default_compiler(resource).id
        self._cmc_propose_lines(vals_list, resources)
        quiet = self.with_context(mail_create_nolog=True, mail_create_nosubscribe=True, tracking_disable=True)
        surveys = super(CmcAbcSurvey, quiet).create(vals_list).with_env(self.env)
        for user, todo in surveys.grouped("user_id").items():
            # why quick update: the to-do is enough, one mail per group would be noise
            todo.with_context(mail_activity_quick_update=True).activity_schedule(
                "mail.mail_activity_data_todo", user_id=user.id, summary=self.env._("Fill in the time survey"))
        return surveys

    def write(self, vals):
        if "state" in vals and self.env.context.get("cmc_survey_state") is not SURVEY_STATE:
            raise UserError(self.env._("Use the buttons of the survey to change its state."))
        # why here: the compiler needs write access to save his shares through the form, the header is not his
        if not self.env.su and vals.keys() - {"line_ids"} and not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("You fill in the shares only: the rest of the survey is prepared by Controlling."))
        if {"resource_id", "model_id", "date_from", "date_to", "line_ids"} & vals.keys():
            self._cmc_check_open()
        moved = self.filtered(lambda s: s.state == "to_fill" and s.user_id.id != vals["user_id"]) if vals.get("user_id") else self.browse()
        result = super().write(vals)
        if moved:
            # why sudo: the to-do of the former compiler is moved by the system
            moved.sudo().activity_reschedule(["mail.mail_activity_data_todo"], new_user_id=vals["user_id"])
        return result

    @api.model
    def _cmc_default_compiler(self, resource):
        """The manager of the center, else the owner of the responsibility center that holds it, else the Controller."""
        center = resource.center_id
        if center.cmc_manager_id:
            return center.cmc_manager_id
        # why sudo: who answers for the center, whatever the responsibility centers the preparer reads
        holder = self.env["cmc.responsibility.center"].sudo().search(
            [("center_ids", "in", center.ids), ("company_id", "=", resource.company_id.id)], limit=1)
        if holder:
            return holder.owner_id
        manager = self.env.ref("cmc_base.group_cmc_manager")
        if self.env.user.has_group("cmc_base.group_cmc_manager"):
            return self.env.user
        return self.env["res.users"].sudo().search(
            [("all_group_ids", "in", manager.ids), ("company_ids", "in", resource.company_id.ids), ("share", "=", False)],
            order="id", limit=1) or self.env.user

    def unlink(self):
        self._cmc_check_unread()
        return super().unlink()

    # ---- actions ------------------------------------------------------------

    def action_cmc_fill(self):
        self._cmc_check_may_answer()
        self._cmc_check_open()
        for survey in self:
            if float_compare(survey.total_percent, 100.0, precision_digits=2):
                raise UserError(self.env._("The shares add up to %(total)s%%: they must be 100%%.", total="%g" % survey.total_percent))
        self._cmc_set_state("filled")
        # why sudo: the to-do is closed by the system, whoever filled the survey in
        self.sudo().activity_feedback(["mail.mail_activity_data_todo"])
        return True

    def action_cmc_reopen(self):
        self._cmc_check_may_answer()
        if self.filtered(lambda s: s.state == "approved") and not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager reopens an approved survey."))
        self._cmc_check_unread()
        self._cmc_set_state("to_fill")
        return True

    def action_cmc_approve(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves a survey."))
        if self.filtered(lambda s: s.state != "filled"):
            raise UserError(self.env._("Only a filled in survey is approved."))
        self._cmc_set_state("approved")
        return True

    # ---- helpers ------------------------------------------------------------

    def _cmc_check_may_answer(self):
        """Whoever may write the shares may also declare them filled in or take them back."""
        self.check_access("read")
        self.line_ids.check_access("write")

    def _cmc_set_state(self, state):
        # why sudo: the compiler reads the header; its state is written by the action he was allowed to run
        self.sudo().with_context(cmc_survey_state=SURVEY_STATE).write({"state": state})

    def _cmc_check_open(self):
        if self.filtered(lambda s: s.state != "to_fill"):
            raise UserError(self.env._("Reopen the survey to change it."))

    def _cmc_check_unread(self):
        # why sudo: a computed run of anybody keeps the shares it read
        if self.ids and self.env["cmc.abc.run"].sudo().search_count([("survey_ids", "in", self.ids), ("state", "=", "done")], limit=1):
            raise UserError(self.env._("The survey was read by a computed run: reset the run to draft first."))

    @api.model
    def _cmc_share_error(self, percent, model):
        if percent < 0:
            return self.env._("A share cannot be negative.")
        if model.survey_step_pct and float_compare(
            float_round(percent / model.survey_step_pct, precision_digits=0) * model.survey_step_pct, percent, precision_digits=4
        ):
            return self.env._("Use shares in steps of %(step)s%%.", step="%g" % model.survey_step_pct)
        if float_compare(percent, model.survey_max_pct, precision_digits=4) >= 0:
            return self.env._("An activity at %(maximum)s%% or more must be split into two activities.", maximum="%g" % model.survey_max_pct)
        return False

    def _cmc_propose_lines(self, vals_list, resources):
        """A survey without lines lists the activities of the center, with the shares of the previous one as proposal."""
        pending = [(vals, resource) for vals, resource in zip(vals_list, resources) if not vals.get("line_ids")]
        if not pending:
            return
        models_ = self.env["cmc.abc.model"].browse([vals["model_id"] for vals, _resource in pending])
        by_center = self.env["cmc.abc.activity"].search([
            ("model_id", "in", models_.ids), ("node_type", "=", "activity"),
            ("center_id", "in", [resource.center_id.id for _vals, resource in pending]),
        ]).grouped(lambda a: (a.model_id.id, a.center_id.id))
        chains = {}  # model id -> the version and those it descends from
        for model in models_:
            chains[model.id] = set(model._cmc_version_chain().ids)
        previous = self.search([
            ("resource_id.code", "in", [resource.code for _vals, resource in pending]),
            ("model_id", "in", list(set().union(*chains.values()))), ("state", "in", ("filled", "approved")),
        ])
        for vals, resource in pending:
            start = fields.Date.to_date(vals["date_from"])
            last = next((s for s in previous if s.resource_id.code == resource.code and s.model_id.id in chains[vals["model_id"]]
                         and s.date_from <= start), self.browse())
            shares = {line.activity_id.id: line.percent for line in last.line_ids}
            model = models_.browse(vals["model_id"])
            lines = []
            for activity in by_center.get((vals["model_id"], resource.center_id.id), []):
                origin = activity
                while origin and origin.id not in shares:
                    origin = origin.origin_id
                share = shares.get(origin.id, 0.0)
                lines.append(Command.create({
                    "activity_id": activity.id, "previous_percent": share,
                    "percent": 0.0 if self._cmc_share_error(share, model) else share,
                }))
            vals["line_ids"] = lines


class CmcAbcSurveyLine(models.Model):
    _name = "cmc.abc.survey.line"
    _description = "ABC Time Survey Line"
    _order = "survey_id, id"
    _check_company_auto = True

    survey_id = fields.Many2one("cmc.abc.survey", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="survey_id.company_id", store=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade", index=True, check_company=True)
    percent = fields.Float(string="Share of Time (%)", aggregator=None)
    previous_percent = fields.Float(string="Previous Period (%)", readonly=True, aggregator=None)
    ideal_driver = fields.Char(string="Suggested Driver")
    ideal_object_code = fields.Selection(selection="_selection_ideal_object_code", string="Suggested Object")

    _activity_uniq = models.Constraint("UNIQUE(survey_id, activity_id)", "An activity is listed once in a survey.")

    @api.model
    def _selection_ideal_object_code(self):
        return self.env["cmc.abc.activity"]._fields["ideal_object_code"]._description_selection(self.env)

    @api.constrains("percent")
    def _check_percent(self):
        for line in self:
            error = line.survey_id._cmc_share_error(line.percent, line.survey_id.model_id)
            if error:
                raise ValidationError(error)

    @api.constrains("activity_id", "survey_id")
    def _check_activity(self):
        for line in self:
            if line.activity_id.model_id != line.survey_id.model_id or line.activity_id.node_type != "activity":
                raise ValidationError(self.env._("%s: the shares go to the activities of the model version.", line.survey_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.survey_id._cmc_check_open()
        return lines

    def write(self, vals):
        if not self.env.su and vals.keys() - ANSWER_FIELDS and (
            "previous_percent" in vals or not self.env.user.has_group("cmc_base.group_cmc_user")
        ):
            raise AccessError(self.env._("You fill in the shares only: the rest of the survey is prepared by Controlling."))
        self.survey_id._cmc_check_open()
        return super().write(vals)

    def unlink(self):
        self.survey_id._cmc_check_open()
        return super().unlink()


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    def action_cmc_open_surveys(self, date_from=False, date_to=False):
        """One survey per group of people assigned by % of time; groups that already have one for the period are left alone."""
        self.ensure_one()
        self._cmc_check_controller()
        date_from = fields.Date.to_date(date_from) or self.date_from
        date_to = fields.Date.to_date(date_to) or self.date_to
        Survey = self.env["cmc.abc.survey"]
        groups = self.resource_ids.filtered(lambda r: r.cost_type == "effort" and r.driver_basis == "percent")
        groups -= Survey.search([("model_id", "=", self.id), ("date_from", "=", date_from), ("date_to", "=", date_to)]).resource_id
        name = self.env._(
            "%(model)s - times %(date_from)s - %(date_to)s", model=self.name,
            date_from=format_date(self.env, date_from), date_to=format_date(self.env, date_to))
        Survey.create([
            {"name": name, "model_id": self.id, "resource_id": group.id, "date_from": date_from, "date_to": date_to} for group in groups
        ])
        return {
            "type": "ir.actions.act_window", "name": self.env._("Time Surveys"), "res_model": Survey._name, "view_mode": "list,form",
            "domain": [("model_id", "=", self.id)],
        }
