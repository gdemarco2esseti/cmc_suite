from odoo import api, models


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    @api.depends("model_id.name")
    @api.depends_context("cmc_show_version")
    def _compute_display_name(self):
        """With ``cmc_show_version`` in the context of a lookup, the copies of an activity are told apart by their model version."""
        super()._compute_display_name()
        if self.env.context.get("cmc_show_version"):
            for activity in self.filtered("model_id"):
                activity.display_name = "%s [%s]" % (activity.display_name, activity.model_id.name)
