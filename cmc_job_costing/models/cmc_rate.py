from odoo import api, models
from odoo.exceptions import ValidationError


class CmcRate(models.Model):
    _inherit = "cmc.rate"

    @api.constrains("holder_model", "holder_id", "origin_model", "origin_id")
    def _check_baseline_holder(self):
        rates = self.filtered(lambda rate: rate.origin_model == "cmc.plan.version")
        # why sudo: the kind of the version must be read whatever the user's rules show
        baselines = self.env["cmc.plan.version"].sudo().search([("id", "in", rates.mapped("origin_id")), ("version_type", "=", "baseline")])
        for rate in rates.filtered(lambda rate: rate.origin_id in baselines.ids):
            holder = rate.holder_ref
            if rate.holder_model != "account.analytic.account" or not holder.cmc_center_type:
                raise ValidationError(self.env._("The rate card of a baseline is held by CMC cost centers."))
