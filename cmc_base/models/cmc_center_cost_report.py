from odoo import fields, models, tools
from odoo.fields import Domain
from odoo.tools import SQL

from .cmc_utils import month_end


class CmcCenterCostReport(models.Model):
    _name = "cmc.center.cost.report"
    _description = "Cost by Center and Roll-up"
    _auto = False
    _order = "date desc"
    _rec_name = "center_id"
    # why: the view reads the STORED center of the line, a computed field the ORM writes at flush; a search on the
    # report must flush it first, or a line created in the same transaction is missing (CONSOLIDA)
    _depends = {
        "account.analytic.line": [
            "cmc_center_id", "company_id", "cmc_cost_element_id", "date", "amount", "cmc_excluded", "cmc_behavior",
        ],
        "account.analytic.account": ["cmc_parent_id"],
    }

    company_id = fields.Many2one("res.company", readonly=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Booked on", readonly=True)
    rollup_center_id = fields.Many2one("account.analytic.account", string="Rolled up to", readonly=True)
    depth = fields.Integer(readonly=True, help="0 = the center itself, 1 = its parent...")
    element_id = fields.Many2one("cmc.cost.element", string="Cost Element", readonly=True)
    controllable = fields.Boolean(readonly=True)
    date = fields.Date(string="Month", readonly=True)
    cost = fields.Monetary(readonly=True, aggregator="sum")

    def _query(self):
        # why: the cost base is the ORM domain (cmc_account overrides it), the SQL only aggregates its lines;
        # RN-003: a line is the cost of its stored center (CONSOLIDA)
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        booked = SQL(
            """SELECT l.company_id, l.center_id, l.element_id, date_trunc('month', l.date)::date AS date, -SUM(l.amount) AS cost
                 FROM (%(lines)s) l
                GROUP BY 1, 2, 3, 4""",
            lines=Line._search(Domain(Line._cmc_cost_base_domain()) & Line._cmc_center_domain()).select(
                SQL.identifier("account_analytic_line", "company_id"),
                SQL("%s AS center_id", SQL.identifier("account_analytic_line", "cmc_center_id")),
                SQL("%s AS element_id", SQL.identifier("account_analytic_line", "cmc_cost_element_id")),
                SQL.identifier("account_analytic_line", "date"),
                SQL.identifier("account_analytic_line", "amount"),
            ),
        )
        return SQL(
            """WITH RECURSIVE booked AS (%(booked)s),
                tree(center_id, rollup_center_id, depth) AS (
                    SELECT center_id, center_id, 0 FROM (SELECT DISTINCT center_id FROM booked) c
                    UNION ALL
                    SELECT t.center_id, a.cmc_parent_id, t.depth + 1
                      FROM tree t
                      JOIN account_analytic_account a ON a.id = t.rollup_center_id
                     WHERE a.cmc_parent_id IS NOT NULL
                )
                SELECT row_number() OVER (ORDER BY b.date, b.center_id, t.rollup_center_id, b.element_id, b.company_id) AS id,
                       b.company_id, b.center_id, t.rollup_center_id, t.depth, b.element_id,
                       COALESCE(e.cmc_controllable, false) AS controllable, b.date, b.cost
                  FROM booked b
                  JOIN tree t ON t.center_id = b.center_id
             LEFT JOIN cmc_cost_element e ON e.id = b.element_id""",
            booked=booked,
        )

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(SQL("CREATE VIEW %s AS (%s)", SQL.identifier(self._table), self._query()))

    def action_open_lines(self):
        self.ensure_one()
        return self.center_id.action_cmc_drilldown(self.date, month_end(self.date))


class AccountAnalyticPlan(models.Model):
    _inherit = "account.analytic.plan"

    def _sync_plan_column(self, model):
        res = super()._sync_plan_column(model)
        if model == "account.analytic.line":
            self.env["cmc.center.cost.report"].init()
        return res

    def unlink(self):
        res = super().unlink()
        # why: dropping a plan drops its column with CASCADE, which silently drops the view
        self.env["cmc.center.cost.report"].init()
        return res
