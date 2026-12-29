import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command

_logger = logging.getLogger(__name__)

# the value-added scale of before the specification: readable on old records, never offered for a model version
OLD_VALUE_ADDED = ("VA", "BVA", "NVA")
# line field -> code of the shipped attribute it judges
JUDGEMENTS = {"value_added_id": "VA_CLASS", "importance_id": "IMPORTANCE", "performance_id": "PERFORMANCE", "efficiency_id": "IMPROVEMENT"}


class CmcAttribute(models.Model):
    _inherit = "cmc.attribute"

    @api.model
    def _cmc_ship_attributes(self):
        """Create the shared judgement attributes of the activities, on install and upgrade.

        Why not data records: a company may already use one of the codes, and the shared attribute would be refused."""
        # English source: the Italian names come from the catalogue through the external ids
        scales = (
            ("IMPORTANCE", "Importance", 60, (
                ("critical", "Critical", 0.0), ("essential", "Essential", 0.0), ("necessary", "Necessary", 0.0),
                ("deferrable", "Deferrable", 0.0))),
            ("PERFORMANCE", "Performance", 70, (
                ("exceeds", "Exceeds expectations", 0.0), ("meets", "Meets expectations", 0.0), ("below", "Below expectations", 0.0))),
            ("IMPROVEMENT", "Room for improvement", 80, (
                ("I1", "1 - Below 5%", 1.0), ("I2", "2 - 5 to 15%", 2.0), ("I3", "3 - 15 to 25%", 3.0),
                ("I4", "4 - 25 to 50%", 4.0), ("I5", "5 - 50 to 100%", 5.0))),
            ("VARIABILITY", "Short-term variability", 90, (("flexible", "Flexible", 0.0), ("committed", "Committed", 0.0))),
        )
        target = self.env["ir.model"]._get("cmc.abc.activity")
        for code, name, sequence, values in scales:
            xmlid = "cmc_abc.cmc_attribute_%s" % code.lower()
            if self.env.ref(xmlid, raise_if_not_found=False):
                continue
            if self.with_context(active_test=False).search_count([("code", "=", code)], limit=1):
                _logger.warning("Attribute code %s is already used: the shipped attribute is not created.", code)
                continue
            attribute = self.create({
                "name": name, "code": code, "sequence": sequence, "company_id": False, "target_model_ids": [Command.link(target.id)],
                "value_ids": [
                    Command.create({"code": value_code, "name": value_name, "weight": weight, "sequence": index * 10})
                    for index, (value_code, value_name, weight) in enumerate(values, 1)
                ],
            })
            self.env["ir.model.data"]._update_xmlids([{"xml_id": xmlid, "record": attribute, "noupdate": True}] + [
                {"xml_id": "cmc_abc.cmc_attribute_value_%s_%s" % (code.lower(), value.code.lower()), "record": value, "noupdate": True}
                for value in attribute.value_ids
            ])


class CmcAbcAttributeLog(models.Model):
    _name = "cmc.abc.attribute.log"
    _description = "ABC Activity Attribute History"
    _order = "activity_id, id"

    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="activity_id.company_id", store=True, index=True)
    attribute_id = fields.Many2one("cmc.attribute", required=True, ondelete="cascade")
    value_id = fields.Many2one("cmc.attribute.value", help="Empty: the value was removed.")
    user_id = fields.Many2one("res.users", string="Author", required=True)
    date = fields.Date(required=True)


class CmcAbcCampaign(models.Model):
    _name = "cmc.abc.campaign"
    _description = "ABC Attribute Campaign"
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(required=True)
    model_id = fields.Many2one(
        "cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True,
        domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="model_id.company_id", store=True, precompute=True, index=True)
    blind = fields.Boolean(default=True, help="The Responsible judges without seeing the cost of the activities.")
    state = fields.Selection([("draft", "Draft"), ("open", "Open"), ("closed", "Closed")], required=True, default="draft", readonly=True, copy=False)
    line_ids = fields.One2many("cmc.abc.campaign.line", "campaign_id", string="Lines")
    missing_activity_ids = fields.Many2many(
        "cmc.abc.activity", string="Activities to Judge", compute="_compute_missing_activity_ids",
        help="Activities without the four judgement attributes.",
    )

    missing_judgement_count = fields.Integer(string="Missing Judgements", compute="_compute_missing_judgement_count")

    @api.depends("line_ids.activity_id.cmc_attribute_value_ids")
    def _compute_missing_judgement_count(self):
        codes = set(JUDGEMENTS.values())
        for campaign in self:
            campaign.missing_judgement_count = sum(
                len(codes - set(line.activity_id.cmc_attribute_value_ids.attribute_id.mapped("code"))) for line in campaign.line_ids)

    def action_cmc_ask_close(self):
        self.ensure_one()
        self._cmc_check_controller()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Close Campaign"), "res_model": self._name, "res_id": self.id,
            "views": [(self.env.ref("cmc_abc.view_cmc_abc_campaign_close_form").id, "form")], "target": "new",
        }

    @api.depends("line_ids.activity_id.cmc_attribute_value_ids")
    def _compute_missing_activity_ids(self):
        codes = set(JUDGEMENTS.values())
        for campaign in self:
            campaign.missing_activity_ids = campaign.line_ids.activity_id.filtered(
                lambda a: codes - set(a.cmc_attribute_value_ids.attribute_id.mapped("code")))

    def _cmc_check_controller(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager opens or closes an attribute campaign."))

    def action_cmc_open(self):
        self._cmc_check_controller()
        for campaign in self:
            if campaign.state != "draft" or campaign.model_id.state != "draft":
                raise UserError(self.env._("A new campaign is opened on a draft model version."))
        self.env["cmc.abc.campaign.line"].create([
            {"campaign_id": campaign.id, "activity_id": activity.id}
            for campaign in self for activity in campaign.model_id.activity_ids.filtered(lambda a: a.active and a.node_type == "activity")
        ])
        self.state = "open"
        return True

    def action_cmc_close(self):
        self._cmc_check_controller()
        if self.filtered(lambda c: c.state != "open"):
            raise UserError(self.env._("Only an open campaign is closed."))
        self.state = "closed"
        return True


class CmcAbcCampaignLine(models.Model):
    _name = "cmc.abc.campaign.line"
    _description = "ABC Attribute Campaign Line"
    _order = "campaign_id, activity_id"
    _check_company_auto = True

    campaign_id = fields.Many2one("cmc.abc.campaign", required=True, ondelete="cascade", index=True, readonly=True)
    activity_id = fields.Many2one("cmc.abc.activity", required=True, ondelete="cascade", index=True, readonly=True, check_company=True)
    center_id = fields.Many2one(related="activity_id.center_id", store=True, precompute=True, index=True)
    company_id = fields.Many2one(related="campaign_id.company_id", store=True, precompute=True, index=True)
    blind = fields.Boolean(related="campaign_id.blind")
    value_added_id = fields.Many2one(
        "cmc.attribute.value", string="Value Added", compute="_compute_judgements", readonly=False,
        domain=[("attribute_id.code", "=", "VA_CLASS"), ("code", "not in", OLD_VALUE_ADDED)],
    )
    importance_id = fields.Many2one(
        "cmc.attribute.value", string="Importance", compute="_compute_judgements", readonly=False,
        domain=[("attribute_id.code", "=", "IMPORTANCE")],
    )
    performance_id = fields.Many2one(
        "cmc.attribute.value", string="Performance", compute="_compute_judgements", readonly=False,
        domain=[("attribute_id.code", "=", "PERFORMANCE")],
    )
    efficiency_id = fields.Many2one(
        "cmc.attribute.value", string="Room for Improvement", compute="_compute_judgements", readonly=False,
        domain=[("attribute_id.code", "=", "IMPROVEMENT")],
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    last_cost = fields.Monetary(compute="_compute_last_cost", help="Cost of the activity in the latest computed run of the version.")

    _activity_uniq = models.Constraint("UNIQUE(campaign_id, activity_id)", "An activity is listed once per campaign.")

    @api.depends("activity_id.cmc_attribute_value_ids")
    def _compute_judgements(self):
        for line in self:
            value_of = {value.attribute_id.code: value for value in line.activity_id.cmc_attribute_value_ids}
            for fname, code in JUDGEMENTS.items():
                line[fname] = value_of.get(code, False)

    @api.depends("activity_id", "campaign_id.blind")
    @api.depends_context("uid")
    def _compute_last_cost(self):
        sees_blind = self.env.su or self.env.user.has_group("cmc_base.group_cmc_direction")
        # why sudo: DL-498, any open blind campaign of the company hides the costs, whatever the user reads of it
        shown = self.filtered(lambda line: sees_blind or not line.company_id.sudo().cmc_abc_campaign_ids.filtered(
            lambda c: c.state == "open" and c.blind))
        costs = {}
        if shown:
            # why sudo: the Responsible has no access to the runs; only the lines he reads are priced
            runs = self.env["cmc.abc.run"].sudo().search(
                [("state", "=", "done"), ("model_id", "in", shown.campaign_id.model_id.ids)], order="date_to, id")
            latest = {run.model_id.id: run.id for run in runs}
            if latest:
                costs = {
                    activity.id: cost for activity, cost in self.env["cmc.abc.activity.cost"].sudo()._read_group(
                        [("run_id", "in", list(latest.values())), ("activity_id", "in", shown.activity_id.ids)],
                        ["activity_id"], ["total_cost:sum"])
                }
        for line in self:
            line.last_cost = costs.get(line.activity_id.id, 0.0) if line in shown else 0.0

    def write(self, vals):
        self.check_access("write")
        # why: Direction and Analyst inherit the Responsible profile, not his right to judge
        user = self.env.user
        if not self.env.su and user.has_group("cmc_base.group_cmc_direction") and not user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Activities are judged by the Responsible of their center and by the Controller."))
        if {"campaign_id", "activity_id"} & vals.keys():
            raise UserError(self.env._("The activity of a campaign line cannot change."))
        if self.campaign_id.filtered(lambda c: c.state != "open"):
            raise UserError(self.env._("The campaign is not open: no more judgements are accepted."))
        vals = dict(vals)
        judged = {fname: self.env["cmc.attribute.value"].browse(vals.pop(fname)) for fname in JUDGEMENTS if fname in vals}
        for fname, value in judged.items():
            if value and value.attribute_id.code != JUDGEMENTS[fname]:
                raise ValidationError(self.env._("%(value)s is not a value of %(field)s.", value=value.name, field=self._fields[fname].string))
        if judged:
            codes = {JUDGEMENTS[fname] for fname in judged}
            new_ids = [value.id for value in judged.values() if value]
            # why sudo: the Responsible does not write the dictionary; his right is the line, checked above
            for activity in self.activity_id.sudo():
                kept = activity.cmc_attribute_value_ids.filtered(lambda v: v.attribute_id.code not in codes)
                activity.cmc_attribute_value_ids = [Command.set(kept.ids + new_ids)]
            self.invalidate_recordset(list(JUDGEMENTS))
        return super().write(vals) if vals else True
