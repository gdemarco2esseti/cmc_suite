"""FS-0412 US-04: periodic refresh of a version with its three tests, surveys to the changed groups only and their default."""
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command, Domain
from odoo.tools import float_compare

from .cmc_abc_engine import RESOURCE_STAGES

SURVEY_STATUS = [("none", "None"), ("waiting", "Waiting"), ("filled", "Filled in"), ("default", "Default not confirmed")]
CHANGES = [("new", "New"), ("removed", "Removed")]
# what a person types on a refresh; everything else is written by the system
TYPED_FIELDS = {"name", "model_id", "date_from", "date_to", "previous_run_id", "group_ids"}


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    headcount_change_pct = fields.Float(string="Headcount Change Threshold (%)", default=10.0, aggregator=None)
    object_change_pct = fields.Float(string="Object Mix Threshold (% of revenue)", default=5.0, aggregator=None)
    survey_deadline_days = fields.Integer(string="Days to Answer a Survey", default=10)

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        target.write({name: self[name] for name in ("headcount_change_pct", "object_change_pct", "survey_deadline_days")})


class CmcAbcRefresh(models.Model):
    _name = "cmc.abc.refresh"
    _inherit = ["cmc.abc.typed"]
    _description = "ABC Model Refresh"
    _order = "date_from desc, id desc"
    _check_company_auto = True
    _cmc_system_fields = (
        "state", "deadline", "test_headcount", "test_objects", "test_activities", "object_share_percent", "object_ids", "activity_ids")

    name = fields.Char(required=True)
    model_id = fields.Many2one(
        "cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="model_id.company_id", store=True, index=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    state = fields.Selection([("draft", "Draft"), ("launched", "Launched")], required=True, default="draft", readonly=True, copy=False)
    previous_run_id = fields.Many2one(
        "cmc.abc.run", string="Previous Run", compute="_compute_previous_run_id", store=True, readonly=False, precompute=True,
        ondelete="set null", check_company=True)
    deadline = fields.Date(readonly=True, copy=False)
    group_ids = fields.One2many("cmc.abc.refresh.group", "refresh_id", string="Groups of People")
    test_headcount = fields.Boolean(string="Headcount or Activity Mix Changed", readonly=True, copy=False)
    test_objects = fields.Boolean(string="Object Mix Changed", readonly=True, copy=False)
    test_activities = fields.Boolean(string="Activities Added or Removed", readonly=True, copy=False)
    object_ids = fields.One2many("cmc.abc.refresh.object", "refresh_id", string="New and Removed Objects", readonly=True)
    object_share_percent = fields.Float(string="Share of Revenue Changed (%)", readonly=True, copy=False, aggregator=None)
    activity_ids = fields.One2many("cmc.abc.refresh.activity", "refresh_id", string="New and Removed Activities", readonly=True)

    @api.depends("model_id", "date_from")
    def _compute_previous_run_id(self):
        for refresh in self:
            refresh.previous_run_id = self.env["cmc.abc.run"].search([
                ("model_id", "in", refresh.model_id._cmc_version_chain().ids), ("cmc_confirmed", "=", True),
                ("date_to", "<", refresh.date_from),
            ], order="date_to desc, id desc", limit=1) if refresh.model_id and refresh.date_from else False

    def _cmc_system_message(self):
        return self.env._("A refresh is launched with its button.")

    @api.model_create_multi
    def create(self, vals_list):
        refreshes = super().create(vals_list)
        for refresh in refreshes:
            # why sudo: the groups follow the version, the user only corrects their headcount
            self.env["cmc.abc.refresh.group"].sudo().create(refresh._cmc_group_vals())
        return refreshes

    def write(self, vals):
        if not self.env.su:
            if vals.keys() - TYPED_FIELDS:
                raise UserError(self.env._("A refresh is launched with its button."))
            if "launched" in self.mapped("state"):
                raise UserError(self.env._("A launched refresh does not change."))
        return super().write(vals)

    def _cmc_group_vals(self):
        self.ensure_one()
        resources = self.model_id.resource_ids.filtered(lambda r: r.cost_type == "effort")
        earlier = self.env["cmc.abc.refresh.group"].search([
            ("refresh_id.state", "=", "launched"), ("refresh_id.model_id", "in", self.model_id._cmc_version_chain().ids),
            ("refresh_id.date_from", "<", self.date_from), ("resource_id.code", "in", resources.mapped("code")),
        ]).sorted(lambda g: (g.refresh_id.date_from, g.id))
        last = {group.resource_id.code: group.headcount for group in earlier}
        measured = self._cmc_measured_headcount(resources.center_id)
        spending = self._cmc_previous_spending()
        vals_list = []
        for resource in resources:
            previous = last.get(resource.code, resource.headcount)
            vals_list.append({
                "refresh_id": self.id, "resource_id": resource.id, "previous_headcount": previous,
                "headcount": measured.get(resource.center_id.id, previous), "previous_spending": spending.get(resource.code, 0.0),
            })
        return vals_list

    def _cmc_measured_headcount(self, centers):
        """{center id: people of the last month of the period that has a Headcount quantity}."""
        driver = self.env.ref("cmc_base.cmc_driver_headcount", raise_if_not_found=False)
        if not driver or not centers:
            return {}
        # why sudo: a fact of the company is input of the refresh, whoever prepares it
        groups = self.env["cmc.measure.quantity"].sudo()._read_group([
            ("driver_id", "=", driver.id), ("center_id", "in", centers.ids), ("company_id", "=", self.company_id.id),
            ("version_id", "=", False), ("date", ">=", self.date_from), ("date", "<=", self.date_to),
        ], ["center_id", "date:month"], ["quantity:sum"], order="date:month")
        return {center.id: quantity for center, _month, quantity in groups}

    def _cmc_previous_spending(self):
        """{resource code: cost the previous run read for it}."""
        groups = self.env["cmc.abc.flow"]._read_group(
            [("run_id", "=", self.previous_run_id.id), ("stage", "in", RESOURCE_STAGES), ("source_resource_id", "!=", False)],
            ["source_resource_id"], ["amount:sum"],
        ) if self.previous_run_id else []
        spending = {}
        for resource, amount in groups:
            spending[resource.code] = spending.get(resource.code, 0.0) + amount
        return spending

    def _cmc_object_revenue(self, date_from, date_to):
        """{cost object id: revenue} of the income lines of the analytic ledger. Extension point."""
        # why sudo: the revenue of the company, whatever the user's share of the ledger
        Line = self.env["account.analytic.line"].sudo()
        groups = Line._read_group(
            Domain([
                ("company_id", "=", self.company_id.id), ("date", ">=", date_from), ("date", "<=", date_to), ("amount", ">", 0),
                ("cmc_behavior", "=", False), ("cmc_excluded", "=", False), ("cmc_cost_object_id", "!=", False),
            ]), ["cmc_cost_object_id"], ["amount:sum"],
        )
        return {obj.id: amount for obj, amount in groups}

    def action_cmc_run_tests(self):
        self.check_access("write")
        for refresh in self:
            if refresh.state != "draft":
                raise UserError(self.env._("A launched refresh does not change."))
            refresh._cmc_run_tests()
        return True

    def _cmc_run_tests(self):
        # why sudo: the rows of the tests are written by the system
        refresh = self.sudo()
        groups = refresh.group_ids
        spending = groups.resource_id.with_env(self.env)._cmc_period_cost(self.date_from, self.date_to)
        for group in groups:
            group.spending = spending[group.resource_id.id]
        objects, share = self._cmc_object_changes()
        activities = self._cmc_activity_changes()
        refresh.object_ids.unlink()
        refresh.activity_ids.unlink()
        refresh.write({
            "test_headcount": any(groups.mapped("is_changed")),
            "test_objects": float_compare(share, self.model_id.object_change_pct, precision_digits=4) > 0,
            "test_activities": bool(activities), "object_share_percent": share,
            "object_ids": [Command.create(vals) for vals in objects],
            "activity_ids": [Command.create({"activity_id": activity, "change": change}) for activity, change in activities],
        })

    def _cmc_object_changes(self):
        """(rows of the new and removed objects, their share of revenue): new on today's revenue, removed on that of then."""
        previous = self.previous_run_id
        if not previous:
            return [], 0.0
        now = self._cmc_object_revenue(self.date_from, self.date_to)
        then = self._cmc_object_revenue(previous.date_from, previous.date_to)
        costed = set(previous.result_ids.cost_object_id.ids)
        changed = [("new", obj, amount, sum(now.values())) for obj, amount in now.items() if obj not in costed]
        changed += [("removed", obj, then[obj], sum(then.values())) for obj in costed if obj in then and obj not in now]
        rows = [
            {"cost_object_id": obj, "change": change, "amount": amount, "share_percent": amount / total * 100.0 if total else 0.0}
            for change, obj, amount, total in changed
        ]
        return rows, sum(row["share_percent"] for row in rows)

    def _cmc_activity_changes(self):
        """[(activity id, new | removed)] against the previous run, an activity and its copies being the same one."""
        previous = self.previous_run_id
        if not previous:
            return []
        current = self.model_id.activity_ids.filtered(lambda a: a.node_type == "activity")
        before = previous.activity_cost_ids.activity_id
        if previous.model_id != self.model_id:
            before |= previous.model_id.activity_ids.filtered(lambda a: a.node_type == "activity")
        target_of = self.model_id._cmc_activity_chain()
        matched = {activity.id: target_of.get(activity.id, activity.id) for activity in before}
        kept = set(matched.values())
        return [(activity.id, "new") for activity in current if activity.id not in kept] + [
            (target, "removed") for target in dict.fromkeys(matched.values()) if target not in current.ids]

    def action_cmc_launch(self):
        """The tests, then one survey to each changed group, with the shares of before and the deadline."""
        self.model_id._cmc_check_controller()
        for refresh in self:
            refresh.action_cmc_run_tests()
            deadline = fields.Date.add(fields.Date.context_today(self), days=refresh.model_id.survey_deadline_days)
            refresh._cmc_send_surveys()
            refresh.sudo().write({"state": "launched", "deadline": deadline})
        surveys = len(self.group_ids.survey_id)
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {
                "message": self.env._("Refresh launched: %s surveys to fill in.", surveys) if surveys else self.env._(
                    "Refresh launched without surveys: no group assigned by % of time has changed."),
                "type": "success" if surveys else "warning", "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _cmc_send_surveys(self):
        Survey = self.env["cmc.abc.survey"]
        groups = self.group_ids.filtered(lambda g: g.is_changed and g.resource_id.driver_basis == "percent")
        # a campaign already open for the period is the one that counts
        found = {survey.resource_id.id: survey for survey in Survey.search([
            ("resource_id", "in", groups.resource_id.ids), ("date_from", "=", self.date_from), ("date_to", "=", self.date_to)])}
        missing = groups.filtered(lambda g: g.resource_id.id not in found)
        created = Survey.create([
            {"name": self.name, "model_id": self.model_id.id, "resource_id": group.resource_id.id, "date_from": self.date_from,
             "date_to": self.date_to} for group in missing
        ])
        found.update({survey.resource_id.id: survey for survey in created})
        for group in groups:
            group.sudo().survey_id = found[group.resource_id.id]

    @api.model
    def _cron_cmc_refresh_deadline(self):
        """After the deadline the previous shares stay: the survey is closed with them, so that the run finds it (DL-451)."""
        groups = self.env["cmc.abc.refresh.group"].search([
            ("refresh_id.state", "=", "launched"), ("refresh_id.deadline", "<", fields.Date.context_today(self)),
            ("survey_id.state", "=", "to_fill"), ("defaulted", "=", False),
        ])
        defaulted = self.env["cmc.abc.survey"]
        for survey in groups.survey_id:
            lines = survey.line_ids
            # without complete and valid shares of before the survey stays open, as it was typed
            if float_compare(sum(lines.mapped("previous_percent")), 100.0, precision_digits=2) or any(
                    survey._cmc_share_error(line.previous_percent, survey.model_id) for line in lines):
                continue
            for line in lines:
                line.percent = line.previous_percent
            survey._cmc_set_state("filled")
            survey.sudo().activity_feedback(["mail.mail_activity_data_todo"])
            defaulted |= survey
        # why sudo: the groups of a launched refresh are written by the system only
        groups.filtered(lambda group: group.survey_id in defaulted).sudo().defaulted = True


class CmcAbcRefreshGroup(models.Model):
    _name = "cmc.abc.refresh.group"
    _description = "ABC Refresh Group of People"
    _order = "refresh_id, id"

    refresh_id = fields.Many2one("cmc.abc.refresh", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="refresh_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    resource_id = fields.Many2one("cmc.abc.resource", string="Group of People", required=True, ondelete="cascade", index=True)
    center_id = fields.Many2one(related="resource_id.center_id", store=True)
    previous_headcount = fields.Float(string="People Before", readonly=True)
    headcount = fields.Float(string="People Now")
    change_percent = fields.Float(string="Change (%)", compute="_compute_change", store=True, aggregator=None)
    is_changed = fields.Boolean(string="Changed", compute="_compute_change", store=True)
    previous_spending = fields.Monetary(string="Spending Before", readonly=True)
    spending = fields.Monetary(string="Spending Now", readonly=True)
    survey_id = fields.Many2one("cmc.abc.survey", string="Survey", readonly=True, ondelete="set null", index="btree_not_null")
    defaulted = fields.Boolean(readonly=True, help="The deadline passed without an answer.")
    survey_status = fields.Selection(SURVEY_STATUS, string="Survey Status", compute="_compute_survey_status", store=True)

    # why not the threshold of the version: a later change of the parameter does not move a launched refresh
    @api.depends("headcount", "previous_headcount")
    def _compute_change(self):
        for group in self:
            previous = group.previous_headcount
            group.change_percent = (group.headcount - previous) / previous * 100.0 if previous else 100.0 if group.headcount else 0.0
            group.is_changed = float_compare(
                abs(group.change_percent), group.refresh_id.model_id.headcount_change_pct, precision_digits=4) > 0

    @api.depends("survey_id.state", "defaulted")
    def _compute_survey_status(self):
        for group in self:
            if not group.survey_id:
                group.survey_status = "none"
            elif group.defaulted:
                group.survey_status = "default"
            else:
                group.survey_status = "waiting" if group.survey_id.state == "to_fill" else "filled"

    def write(self, vals):
        if not self.env.su:
            if "launched" in self.refresh_id.mapped("state"):
                raise UserError(self.env._("A launched refresh does not change."))
            if vals.keys() - {"headcount"}:
                raise UserError(self.env._("Only the people of today are typed by hand."))
        return super().write(vals)


class CmcAbcRefreshObject(models.Model):
    _name = "cmc.abc.refresh.object"
    _description = "ABC Refresh New or Removed Object"
    _order = "refresh_id, share_percent desc, id"

    refresh_id = fields.Many2one("cmc.abc.refresh", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="refresh_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    cost_object_id = fields.Many2one("cmc.cost.object", string="Cost Object", required=True, ondelete="cascade")
    change = fields.Selection(CHANGES, required=True)
    amount = fields.Monetary(string="Revenue")
    share_percent = fields.Float(string="Share of Revenue (%)", aggregator=None)


class CmcAbcRefreshActivity(models.Model):
    _name = "cmc.abc.refresh.activity"
    _description = "ABC Refresh New or Removed Activity"
    _order = "refresh_id, id"

    refresh_id = fields.Many2one("cmc.abc.refresh", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="refresh_id.company_id", store=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade")
    change = fields.Selection(CHANGES, required=True)


class CmcAbcSurvey(models.Model):
    _inherit = "cmc.abc.survey"

    def action_cmc_fill(self):
        res = super().action_cmc_fill()
        self._cmc_answered()
        return res

    def action_cmc_reopen(self):
        res = super().action_cmc_reopen()
        self._cmc_answered()
        return res

    def _cmc_answered(self):
        """An answer, or a reopening, ends the default."""
        # why sudo: the compiler has no access to the refresh
        self.env["cmc.abc.refresh.group"].sudo().search([("survey_id", "in", self.ids)]).defaulted = False
