from odoo import api, models

# what the links of the screens of the Responsible may point to that he cannot open
CLOSED_MODELS = {
    "cmc.abc.activity", "cmc.abc.run", "cmc.abc.model", "cmc.abc.resource", "cmc.plan.version", "cmc.cost.element", "cmc.cost.object",
}


class CmcAbcLinksMixin(models.AbstractModel):
    """Screens the Responsible reaches: a link he could not open is plain text for him."""

    _name = "cmc.abc.links.mixin"
    _description = "Links Closed to the Responsible"

    @api.model
    def _cmc_abc_plain_responsible(self):
        user = self.env.user
        return (user.has_group("cmc_base.group_cmc_responsible") and not user.has_group("cmc_base.group_cmc_user")
                and not user.has_group("cmc_base.group_cmc_direction"))

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        key = super()._get_view_cache_key(view_id, view_type, **options)
        return (*key, self._cmc_abc_plain_responsible())

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type in ("form", "list") and self._cmc_abc_plain_responsible():
            # why: their forms show data he may not read, a link would only end in an access error
            for node in arch.iter("field"):
                model = self
                for parent in reversed([ancestor.get("name") for ancestor in node.iterancestors("field")]):
                    model = self.env[model._fields[parent].comodel_name]
                field = model._fields.get(node.get("name"))
                if field and field.type == "many2one" and field.comodel_name in CLOSED_MODELS:
                    node.set("options", "{'no_open': True, 'no_create': True}")
        return arch, view


class CmcAbcActivityCost(models.Model):
    _name = "cmc.abc.activity.cost"
    _inherit = ["cmc.abc.activity.cost", "cmc.abc.links.mixin"]


class CmcAbcFlow(models.Model):
    _name = "cmc.abc.flow"
    _inherit = ["cmc.abc.flow", "cmc.abc.links.mixin"]


class CmcAbcCapacitySheet(models.Model):
    _name = "cmc.abc.capacity.sheet"
    _inherit = ["cmc.abc.capacity.sheet", "cmc.abc.links.mixin"]


class CmcAbcCamReport(models.Model):
    _name = "cmc.abc.cam.report"
    _inherit = ["cmc.abc.cam.report", "cmc.abc.links.mixin"]


class CmcAbcSurvey(models.Model):
    _name = "cmc.abc.survey"
    _inherit = ["cmc.abc.survey", "cmc.abc.links.mixin"]


class CmcAbcCampaignLine(models.Model):
    _name = "cmc.abc.campaign.line"
    _inherit = ["cmc.abc.campaign.line", "cmc.abc.links.mixin"]


class CmcAbmInitiative(models.Model):
    _name = "cmc.abm.initiative"
    _inherit = ["cmc.abm.initiative", "cmc.abc.links.mixin"]
