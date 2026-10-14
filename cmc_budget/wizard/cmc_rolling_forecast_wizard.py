from datetime import timedelta

from odoo import fields, models

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcRollingForecastWizard(models.TransientModel):
    _name = "cmc.rolling.forecast.wizard"
    _description = "Rolling Forecast"

    version_id = fields.Many2one("cmc.plan.version", required=True, domain="[('state', '=', 'done'), ('version_type', '=', 'budget')]")
    cutoff = fields.Date(
        required=True, help="Actuals up to the month of this date, budget after it.",
        default=lambda self: month_start(fields.Date.context_today(self)) - timedelta(days=1),
    )

    def action_apply(self):
        self.ensure_one()
        forecast = self.version_id._cmc_rolling_forecast(self.cutoff)
        return {
            "type": "ir.actions.act_window", "res_model": "cmc.plan.version", "res_id": forecast.id, "view_mode": "form",
            "views": [(False, "form")],
        }
