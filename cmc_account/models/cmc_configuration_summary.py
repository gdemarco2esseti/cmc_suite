from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_quality_check import domain_literal, open_rows_action
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start


class CmcConfigurationSummary(models.TransientModel):
    """FS-0109 AC-07: the costs of the company by cost configuration. Computed at every opening."""

    _name = "cmc.configuration.summary"
    _description = "Costs by Cost Configuration"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    date_to = fields.Date(required=True, default=lambda self: month_end(fields.Date.context_today(self)))
    # why compute_sudo=False: the gate of the readers is on the user, a compute in sudo would pass it
    line_ids = fields.One2many(
        "cmc.configuration.summary.line", "summary_id", string="Rows", compute="_compute_line_ids", store=True, compute_sudo=False,
    )
    note = fields.Char(compute="_compute_note")

    @api.depends("company_id")
    def _compute_display_name(self):
        for summary in self:
            summary.display_name = self.env._("Costs by Cost Configuration")

    @api.depends("company_id", "date_from", "date_to")
    def _compute_line_ids(self):
        AnalyticLine = self.env["account.analytic.line"]
        names = (
            ("full", self.env._("Full cost")), ("figurative", self.env._("Figurative costs")),
            ("economic", self.env._("Economic-technical cost")),
        )
        for summary in self:
            company, date_from, date_to = summary.company_id, summary.date_from, summary.date_to
            if not (company and date_from and date_to):
                summary.line_ids = [Command.clear()]
                continue
            totals = AnalyticLine._cmc_configuration_totals(company, date_from, date_to)
            domains = AnalyticLine._cmc_configuration_domains(company, date_from, date_to)
            summary.line_ids = [Command.clear()] + [
                Command.create({
                    "sequence": sequence, "code": code, "name": name, "amount": company.currency_id.round(totals[code]),
                    "res_model": "account.analytic.line" if code in domains else False,
                    "domain": domain_literal(domains[code]) if code in domains else False,
                })
                for sequence, (code, name) in enumerate(names)
            ]

    @api.depends("company_id", "date_from", "date_to")
    def _compute_note(self):
        for summary in self:
            natures = self.env["cmc.cost.element"]
            if summary.company_id and summary.date_from and summary.date_to:
                natures = self.env["cmc.figurative.setting"].search(
                    Domain("company_id", "=", summary.company_id.id) & Domain("date_from", "<=", summary.date_to)
                    & (Domain("date_to", "=", False) | Domain("date_to", ">=", summary.date_from))
                ).neutralized_element_ids
            summary.note = bool(natures) and self.env._(
                "The natures to neutralize are not subtracted: %(natures)s", natures=", ".join(natures.mapped("name")),
            )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(summary.date_from > summary.date_to for summary in self):
            raise ValidationError(self.env._("The start date must not be after the end date."))

    # why on the form and not on a row: a form button saves the changed dates first
    def action_open_full(self):
        return self._cmc_open_row("full")

    def action_open_figurative(self):
        return self._cmc_open_row("figurative")

    def _cmc_open_row(self, code):
        self.ensure_one()
        return self.line_ids.filtered(lambda line: line.code == code).action_open_lines()


class CmcConfigurationSummaryLine(models.TransientModel):
    _name = "cmc.configuration.summary.line"
    _description = "Costs by Cost Configuration Row"
    _order = "sequence, id"

    summary_id = fields.Many2one("cmc.configuration.summary", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    code = fields.Selection(
        selection=[("full", "Full cost"), ("figurative", "Figurative costs"), ("economic", "Economic-technical cost")],
        required=True,
    )
    name = fields.Char(required=True)
    amount = fields.Float(digits=(16, 2))
    res_model = fields.Char()
    domain = fields.Char()

    def action_open_lines(self):
        self.ensure_one()
        return open_rows_action(self.env, self.name, self.res_model, safe_eval(self.domain or "[]"))
