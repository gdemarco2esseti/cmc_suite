from odoo import fields, models

from .cmc_income_statement import SCHEMES


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_cross_subsidy_threshold = fields.Float(
        string="Cross-subsidy Signal %", default=10.0, help="Difference of the indirect unit cost between a single and a multiple base that is flagged.",
    )
    cmc_valuation_level = fields.Selection(
        [("prime", "Prime cost"), ("variable", "Variable industrial cost"), ("industrial", "Industrial cost")], string="Inventory Cost Level", required=True, default="industrial",
    )
    cmc_flow_criterion = fields.Selection([("fifo", "FIFO"), ("average", "Weighted average cost")], string="Inventory Flow", required=True, default="fifo")
    cmc_income_scheme = fields.Selection(SCHEMES, string="Income Statement Scheme", required=True, default="margins")
