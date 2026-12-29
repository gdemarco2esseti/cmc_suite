from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .account_move_line import EXPENSE_TYPES, REVENUE_TYPES

RESULT_FIELDS = ("coge_amount", "coan_amount", "excluded_amount", "figurative_amount", "neutral_amount", "unexplained_amount", "coan_no_gl")


class CmcCogeReconciliation(models.Model):
    _name = "cmc.coge.reconciliation"
    _description = "COGE - COAN reconciliation"
    _inherit = ["cmc.run.mixin"]
    _order = "date_to desc, id desc"

    _cmc_input_fields = ("company_id", "date_from", "date_to")
    _cmc_output_fields = RESULT_FIELDS

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    coge_amount = fields.Monetary(string="General Ledger Cost", readonly=True, copy=False)
    coan_amount = fields.Monetary(string="Management Accounting Cost", readonly=True, copy=False)
    excluded_amount = fields.Monetary(
        string="Excluded (twin lines)", readonly=True, copy=False,
        help="Cost of the excluded analytic lines: their ledger entry is in the general ledger cost, "
        "while the cost is counted elsewhere.",
    )
    figurative_amount = fields.Monetary(readonly=True, copy=False)
    neutral_amount = fields.Monetary(string="Neutral (no analytic)", readonly=True, copy=False)
    unexplained_amount = fields.Monetary(readonly=True, copy=False)
    coan_no_gl = fields.Monetary(string="Analytic Cost without GL", readonly=True, copy=False)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(rec.date_from > rec.date_to for rec in self):
            raise ValidationError(self.env._("The start date must not be after the end date."))

    def _cmc_compute(self):
        Line = self.env["account.move.line"]
        AnalyticLine = self.env["account.analytic.line"]
        for rec in self:
            company = rec.company_id
            gl = Line._cmc_posted_domain(company, rec.date_from, rec.date_to) & Domain("account_id.account_type", "in", EXPENSE_TYPES)
            # C-3: `= False` is refused by analytic.mixin search, `in [False]` is the supported form
            # a line the engine routed (rule, forcing) has analytic lines of its own: it is COAN, not neutral
            neutral = gl & Domain("analytic_distribution", "in", [False]) & Domain("analytic_line_ids", "=", False)
            scope = Line._cmc_reader_scope(company)
            (coge,) = scope._read_group(gl, aggregates=["balance:sum"])[0]
            (neutral_amount,) = scope._read_group(neutral, aggregates=["balance:sum"])[0]
            base = Domain([
                ("company_id", "=", company.id),
                ("date", ">=", rec.date_from), ("date", "<=", rec.date_to),
            ]) & (Domain("general_account_id", "=", False) | Domain("general_account_id.account_type", "not in", REVENUE_TYPES))
            figurative_domain = Domain("cmc_cost_element_id.cmc_kind", "=", "figurative")
            # no-GL lines that are not figurative have no ledger counterpart: shown apart, not in COAN
            no_gl = base & Domain("general_account_id", "=", False) & ~figurative_domain
            active = Domain("cmc_excluded", "=", False)
            coan_domain = base & active & ~no_gl
            # excluded twins keep their ledger entry in COGE: they explain the difference
            excluded_domain = base & Domain("cmc_excluded", "=", True) & Domain("general_account_id", "!=", False)
            # why sudo: the controller reconciles without read access to every analytic line
            analytic = AnalyticLine.sudo()
            (coan,) = analytic._cmc_cost_read_group(coan_domain)[0]
            (figurative,) = analytic._cmc_cost_read_group(coan_domain & figurative_domain)[0]
            (coan_no_gl,) = analytic._cmc_cost_read_group(no_gl & active)[0]
            (excluded,) = analytic._cmc_cost_read_group(excluded_domain)[0]
            coge, neutral_amount = coge or 0.0, neutral_amount or 0.0
            rec.write({
                "coge_amount": coge, "coan_amount": coan, "figurative_amount": figurative,
                "neutral_amount": neutral_amount, "coan_no_gl": coan_no_gl, "excluded_amount": excluded,
                "unexplained_amount": coge - (coan + excluded - figurative + neutral_amount),
            })
