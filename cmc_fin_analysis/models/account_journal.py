from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = "account.journal"

    cmc_year_end_closing = fields.Boolean(
        string="Year-end closing",
        help="The financial analysis ignores this journal by default (it holds the closing entries that zero the income statement).",
    )
