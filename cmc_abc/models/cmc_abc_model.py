from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date

from .cmc_abc_extend import ABC_COPY, ABC_STATE
from .cmc_abc_sample import SAMPLE


class CmcAbcModel(models.Model):
    _name = "cmc.abc.model"
    _description = "ABC Model Version"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    kind = fields.Selection(
        [("prototype", "Prototype"), ("strategic", "Strategic"), ("operational", "Operational")], required=True, default="strategic",
    )
    maturity = fields.Selection(
        [("repeatable", "Repeatable Base"), ("integrated", "Integrated System")], string="Maturity Stage", required=True, default="repeatable",
        help="A repeatable base is computed again every period; an integrated system also feeds budgets, prices and decisions.")
    date_from = fields.Date(string="Valid From", required=True)
    date_to = fields.Date(string="Valid To", required=True)
    state = fields.Selection(
        [("draft", "Draft"), ("approved", "Approved"), ("archived", "Archived")], required=True, default="draft", readonly=True, copy=False,
    )
    origin_id = fields.Many2one("cmc.abc.model", string="Copied From", readonly=True, copy=False, index=True, check_company=True)
    assumptions = fields.Text(help="Assumptions of the period, needed to approve the model and to refresh it later.")
    materiality_pct = fields.Float(string="Materiality Threshold (%)", default=5.0, aggregator=None)
    max_driver_count = fields.Integer(string="Recommended Drivers", default=25)
    max_activity_count = fields.Integer(string="Recommended Activities", compute="_compute_max_activity_count", store=True, readonly=False)
    approval_warning = fields.Text(compute="_compute_approval_warning")
    approval_confirmed = fields.Boolean(string="Confirmed Anyway", copy=False)
    activity_ids = fields.One2many("cmc.abc.activity", "model_id", string="Activities")
    resource_ids = fields.One2many("cmc.abc.resource", "model_id", string="Resources")
    macro_ids = fields.One2many("cmc.abc.macro", "model_id", string="Macro-activities")
    log_ids = fields.One2many("cmc.abc.model.log", "model_id", string="Change Log")

    @api.depends("kind")
    def _compute_max_activity_count(self):
        for model in self:
            model.max_activity_count = 300 if model.kind == "operational" else 60

    @api.depends("kind", "max_activity_count", "activity_ids.active", "activity_ids.node_type")
    def _compute_approval_warning(self):
        counts = {
            model.id: count for model, count in self.env["cmc.abc.activity"]._read_group(
                [("model_id", "in", self.ids), ("node_type", "=", "activity")], ["model_id"], ["__count"])
        }
        for model in self:
            count = counts.get(model.id, 0)
            model.approval_warning = self._cmc_size_message(model.kind, count, model.max_activity_count) if count > model.max_activity_count else False

    def _cmc_size_message(self, kind, count, limit):
        # literals repeated in env._ so that each one is exported for translation
        if kind == "operational":
            return self.env._(
                "The model has %(count)s activities: the recommended size of an operational model is 20-%(limit)s.", count=count, limit=limit)
        if kind == "prototype":
            return self.env._("The model has %(count)s activities: the recommended size of a prototype model is 20-%(limit)s.", count=count, limit=limit)
        return self.env._("The model has %(count)s activities: the recommended size of a strategic model is 20-%(limit)s.", count=count, limit=limit)

    @api.constrains("state", "date_from", "date_to", "company_id")
    def _check_validity(self):
        for model in self:
            if model.date_from > model.date_to:
                raise ValidationError(self.env._("%s: the validity ends before it starts.", model.name))
        approved = self.filtered(lambda m: m.state == "approved")
        if not approved:
            return
        # why sudo: the rule holds on every approved model of the company, whatever the user sees
        peers = self.sudo().search([("state", "=", "approved"), ("company_id", "in", approved.company_id.ids)])
        for model in approved:
            if any(
                peer.id != model.id and peer.company_id == model.company_id and peer.date_from <= model.date_to and peer.date_to >= model.date_from
                for peer in peers
            ):
                raise ValidationError(self.env._("An approved model already exists for these periods."))

    # ---- CRUD ---------------------------------------------------------------

    def _cmc_unlocked(self):
        return self.env.context.get("cmc_abc_state") is ABC_STATE

    @api.model_create_multi
    def create(self, vals_list):
        versions = super().create(vals_list)
        if not self._cmc_unlocked() and any(model.state != "draft" or model.origin_id for model in versions):
            raise UserError(self.env._("A model version is created as a draft: use its buttons to approve, archive or copy it."))
        return versions

    def write(self, vals):
        if not self._cmc_unlocked():
            if {"state", "origin_id"} & vals.keys():
                raise UserError(self.env._("A model version is created as a draft: use its buttons to approve, archive or copy it."))
            self._cmc_check_editable()
        return super().write(vals)

    def unlink(self):
        self._cmc_check_editable()
        # why in this order: a task restricts its activity and an activity its process
        activities = self.with_context(active_test=False).activity_ids
        activities.filtered(lambda a: a.node_type == "task").unlink()
        activities.exists().filtered(lambda a: a.node_type == "activity").unlink()
        processes = activities.exists()
        processes.filtered("parent_id").write({"parent_id": False})
        processes.unlink()
        return super().unlink()

    # ---- rules and log ------------------------------------------------------

    def _cmc_check_editable(self):
        """The content of a version read by a confirmed run does not move."""
        # why sudo: a confirmed run of another user locks the version all the same
        if self.ids and self.env["cmc.abc.run"].sudo().search_count([("model_id", "in", self.ids), ("cmc_confirmed", "=", True)], limit=1):
            raise UserError(self.env._("Model used by confirmed runs: create a new version."))

    def _cmc_version_chain(self):
        """The version and those it was copied from."""
        chain = self
        while chain[-1:].origin_id - chain:
            chain |= chain[-1].origin_id
        return chain

    def _cmc_activity_chain(self):
        """{activity id of this version or of one it descends from: the activity of this version} (DL-376)."""
        target_of = {}
        # why sudo: the dictionary chain is engine input, whoever presses Compute
        level = [(activity, activity.id) for activity in self.sudo().with_context(active_test=False).activity_ids]
        while level:
            for activity, target in level:
                target_of.setdefault(activity.id, target)
            level = [(activity.origin_id, target) for activity, target in level if activity.origin_id]
        return target_of

    def _cmc_log(self, kind, description):
        # why sudo: the log is written by the system, users only read it
        self.env["cmc.abc.model.log"].sudo().create([
            {"model_id": model.id, "kind": kind, "description": description, "user_id": self.env.uid} for model in self
        ])

    def _cmc_check_controller(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves, archives or copies a model version."))

    def _cmc_set_state(self, state):
        self.with_context(cmc_abc_state=ABC_STATE).write({"state": state})

    # ---- actions ------------------------------------------------------------

    def action_cmc_approve(self):
        self._cmc_check_controller()
        if self.filtered(lambda m: m.state != "draft"):
            raise UserError(self.env._("Only a draft model is approved."))
        for model in self:
            if not (model.assumptions or "").strip():
                raise UserError(self.env._("Document the assumptions of the model before approving it."))
        timed = self._cmc_activities_without_driver()
        incomplete = self.activity_ids.filtered(lambda a: a.node_type == "activity" and (
            not a.center_id or not a.process_id
            or (a.activity_type == "primary" and a.cost_level != "facility" and not a.driver_id and a not in timed)))
        if incomplete:
            raise UserError(self.env._(
                "These activities miss the cost center, the process or the activity driver: %s", ", ".join(incomplete.mapped("name"))))
        for model in self:
            if model.approval_warning and not model.approval_confirmed:
                raise UserError(model.approval_warning)
        self._cmc_set_state("approved")
        self._cmc_log("approval", self.env._("Model approved"))
        return True

    def _cmc_activities_without_driver(self):
        """Activities charged otherwise than by an activity driver (e.g. a time equation). Extension point."""
        return self.env["cmc.abc.activity"]

    def action_cmc_archive_version(self):
        self._cmc_check_controller()
        self._cmc_set_state("archived")
        self._cmc_log("archive", self.env._("Model archived"))
        return True

    def action_cmc_new_version(self):
        self.ensure_one()
        self._cmc_check_controller()
        target = self.with_context(cmc_abc_state=ABC_STATE).create({
            "name": self.env._("%s (new version)", self.name), "company_id": self.company_id.id, "kind": self.kind,
            "date_from": self.date_from, "date_to": self.date_to, "origin_id": self.id, "assumptions": self.assumptions,
            "materiality_pct": self.materiality_pct, "max_driver_count": self.max_driver_count, "max_activity_count": self.max_activity_count,
        }).with_context(cmc_abc_state=False)
        self._cmc_copy_content(target.with_context(cmc_abc_copy=ABC_COPY))
        target._cmc_log("copy", self.env._("Copied from %s", self.name))
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": target.id, "view_mode": "form"}

    def _cmc_copy_content(self, target):
        """Copy the content of this version into ``target``. Extension point: each module adds its own with super()."""
        self.ensure_one()
        source = self.with_context(active_test=False)
        macros = source.macro_ids
        new_macros = target.env["cmc.abc.macro"].create([{"name": macro.name, "model_id": target.id} for macro in macros])
        macro_of = dict(zip(macros.ids, new_macros.ids))

        activity_of = {}
        nested = []  # processes under a process: linked once every process exists
        for node_type in ("process", "activity", "task"):
            records = source.activity_ids.filtered(lambda a, node_type=node_type: a.node_type == node_type)
            vals_list = records.copy_data()
            for record, vals in zip(records, vals_list):
                vals.update(
                    model_id=target.id, origin_id=record.id, is_sustaining=record.is_sustaining,
                    macro_id=macro_of.get(record.macro_id.id, False), parent_id=activity_of.get(record.parent_id.id, False),
                )
                if node_type == "process" and record.parent_id:
                    nested.append(record)
            new_records = target.env["cmc.abc.activity"].create(vals_list)
            activity_of.update(zip(records.ids, new_records.ids))
            self._cmc_copy_names(records, new_records)
        Activity = target.env["cmc.abc.activity"]
        for record in nested:
            Activity.browse(activity_of[record.id]).parent_id = activity_of[record.parent_id.id]

        resources = source.resource_ids
        new_resources = target.env["cmc.abc.resource"].create(
            [dict(vals, model_id=target.id) for vals in resources.copy_data()])
        self._cmc_copy_names(resources, new_resources)

        # the judgements are inherited with their author and date
        target.env["cmc.abc.attribute.log"].sudo().create([  # why sudo: history is written by the system
            {"activity_id": activity_of[log.activity_id.id], "attribute_id": log.attribute_id.id, "value_id": log.value_id.id,
             "user_id": log.user_id.id, "date": log.date}
            for log in source.activity_ids.attribute_log_ids
        ])

    def _cmc_copy_names(self, sources, targets):
        """Carry the translations of ``name`` to the copies (one batched update per language at flush)."""
        langs = self.env["res.lang"].get_installed()
        if len(langs) < 2:
            return
        for code, _name in langs:
            for source, target in zip(sources, targets):
                target.with_context(lang=code).name = source.with_context(lang=code).name

    def action_cmc_load_sample(self):
        """The sample dictionary of a small manufacturer: the codes the version already has are left alone."""
        self.ensure_one()
        self._cmc_check_controller()
        Activity = self.env["cmc.abc.activity"]
        existing = {a.code: a for a in self.with_context(active_test=False).activity_ids}
        base = {"model_id": self.id, "company_id": self.company_id.id}
        processes = [(code, name) for code, name, _activities in SAMPLE if code not in existing]
        created = Activity.create([{**base, "code": code, "name": str(name), "node_type": "process"} for code, name in processes])
        process_of = {**{code: record.id for code, record in existing.items()}, **{record.code: record.id for record in created}}
        loaded = Activity.create([
            {**base, "code": code, "name": str(name), "cost_level": level, "parent_id": process_of[process]}
            for process, _name, activities in SAMPLE for code, name, level in activities if code not in existing
        ])
        drivers = loaded.driver_id
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {
                "message": self.env._(
                    "Sample dictionary loaded: %(processes)s processes, %(activities)s activities and %(drivers)s activity drivers assigned. "
                    "Choose the drivers among the ready-made ones in Activity Drivers.",
                    processes=len(created), activities=len(loaded), drivers=len(drivers)),
                "type": "success", "next": {"type": "ir.actions.act_window_close"},
            },
        }


class CmcAbcModelLog(models.Model):
    _name = "cmc.abc.model.log"
    _description = "ABC Model Change Log"
    _order = "date desc, id desc"

    model_id = fields.Many2one("cmc.abc.model", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="model_id.company_id", store=True, index=True)
    kind = fields.Selection(
        [("copy", "Copy"), ("driver", "Driver"), ("approval", "Approval"), ("archive", "Archive")], required=True,
    )
    description = fields.Char(required=True)
    user_id = fields.Many2one("res.users", string="Author", required=True)
    date = fields.Datetime(required=True, default=fields.Datetime.now)


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    @api.constrains("model_id", "resource_line_ids", "line_ids", "capacity_line_ids")
    def _check_version(self):
        self._cmc_check_version()

    def _cmc_check_version(self):
        """Resources and activities of a run belong to the version it declares (none without a version)."""
        for run in self:
            activities = run.resource_line_ids.activity_id | run.line_ids.activity_id | run.line_ids.target_activity_id \
                | run.capacity_line_ids.activity_id
            if any(record.model_id != run.model_id for record in activities) or any(
                resource.model_id != run.model_id for resource in run.resource_line_ids.resource_id
            ):
                raise ValidationError(self.env._(
                    "%s: activities and resources of a run must belong to its model version.", run.display_name))

    def action_cmc_confirm(self):
        self._cmc_check_manager()
        for run in self.filtered(lambda r: not r.cmc_confirmed and r.model_id and r.model_id.state != "approved"):
            raise UserError(self.env._("The model %s is not approved: approve it before confirming the run.", run.model_id.name))
        for run in self.filtered(lambda r: not r.cmc_confirmed):
            message = run._cmc_outside_version()
            if message:
                raise UserError(message)
        return super().action_cmc_confirm()

    def _cmc_outside_version(self):
        """Why the figures of the run are not those of its version in force, or False."""
        self.ensure_one()
        model = self.model_id
        if not model or not (self.date_from and self.date_to) or model.date_from <= self.date_from and self.date_to <= model.date_to:
            return False
        return self.env._(
            "The period of the run is outside the validity of the model %(name)s (%(start)s - %(end)s): the run serves a comparison and cannot be confirmed.",
            name=model.name, start=format_date(self.env, model.date_from), end=format_date(self.env, model.date_to))
