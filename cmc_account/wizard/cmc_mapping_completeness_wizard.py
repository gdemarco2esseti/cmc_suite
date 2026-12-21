from odoo import Command, api, fields, models
from odoo.tools import format_date

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start


class CmcMappingCompletenessWizard(models.TransientModel):
    _name = "cmc.mapping.completeness.wizard"
    _description = "Mapping Completeness Check"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Month", required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    line_ids = fields.One2many("cmc.mapping.completeness.line", "wizard_id", string="Accounts to map")
    total_unmapped = fields.Monetary(compute="_compute_total_unmapped")

    @api.depends("company_id", "date")
    def _compute_display_name(self):
        for wizard in self:
            wizard.display_name = self.env._("Mapping completeness – %(month)s", month=format_date(self.env, wizard.date, date_format="MMMM y"))

    @api.depends("line_ids.amount")
    def _compute_total_unmapped(self):
        # a proposal or an exclusion nobody confirmed is an account nobody mapped (DL-036): the total is the sum of the lines
        for wizard in self:
            wizard.total_unmapped = sum(wizard.line_ids.mapped("amount"))

    @api.model_create_multi
    def create(self, vals_list):
        wizards = super().create([
            {**vals, "date": month_start(fields.Date.to_date(vals["date"]))} if vals.get("date") else vals for vals in vals_list
        ])
        for wizard in wizards:
            rows = self.env["account.move.line"]._cmc_completeness(wizard.company_id, wizard.date, month_end(wizard.date))
            wizard.line_ids = [Command.create(row) for row in rows]
        return wizards


class CmcMappingCompletenessLine(models.TransientModel):
    _name = "cmc.mapping.completeness.line"
    _description = "Mapping Completeness Line"
    _order = "amount desc"

    wizard_id = fields.Many2one("cmc.mapping.completeness.wizard", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    account_id = fields.Many2one("account.account", required=True)
    amount = fields.Monetary()
    status = fields.Selection(
        selection=[("unmapped", "Not mapped"), ("to_approve", "Exclusion to approve"), ("proposed", "Proposal to confirm")],
        required=True,
    )

    def action_map(self):
        """Open the mapping form of the account, to map it or to confirm what is proposed."""
        self.ensure_one()
        wizard = self.wizard_id
        Mapping = self.env["cmc.account.mapping"]
        open_from = Mapping._cmc_open_from(wizard.company_id)
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Account mapping"),
            "res_model": "cmc.account.mapping",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_company_id": wizard.company_id.id,
                "default_account_id": self.account_id.id,
                "default_date_from": max(wizard.date, open_from) if open_from else wizard.date,
            },
        }
