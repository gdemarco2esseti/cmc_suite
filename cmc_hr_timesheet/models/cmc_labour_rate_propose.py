from odoo import fields, models

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcLabourRatePropose(models.TransientModel):
    _name = "cmc.labour.rate.propose"
    _description = "Propose Labour Rates"

    company_id = fields.Many2one("res.company", required=True, readonly=True, default=lambda self: self.env.company)
    month = fields.Date(
        required=True, default=lambda self: self.env["cmc.control.period"]._cmc_first_open_date(
            self.env.company, fields.Date.context_today(self)
        ),
    )
    warning = fields.Text(readonly=True)

    def action_propose(self):
        self.ensure_one()
        _rates, warnings = self.env["cmc.labour.rate"]._cmc_propose_rates(self.company_id, self.month)
        if warnings:
            self.warning = "\n".join(warnings)
            return {
                "type": "ir.actions.act_window", "name": self.env._("Propose Labour Rates"), "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "new",
            }
        return {
            "type": "ir.actions.act_window", "name": self.env._("Labour Rates"), "res_model": "cmc.labour.rate",
            "view_mode": "list,form", "domain": [("company_id", "=", self.company_id.id), ("date", "=", month_start(self.month))],
        }
