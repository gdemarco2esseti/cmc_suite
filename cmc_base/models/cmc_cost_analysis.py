from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools.misc import format_amount


class CmcCostElement(models.Model):
    _name = "cmc.cost.element"
    _description = "Cost Element (nature)"
    _order = "sequence, name"
    _check_company_domain = models.check_company_domain_parent_of

    name = fields.Char(required=True, translate=True)
    code = fields.Char(index=True)
    sequence = fields.Integer(default=10)
    cmc_kind = fields.Selection(
        selection=[("real", "Real (contabile)"), ("figurative", "Figurative (co.an.)")],
        string="Kind",
        default="real",
        required=True,
        help="Figurative elements never reach co.ge.; they enter only the "
        "economico-tecnico cost level.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True
    )

    cmc_controllable = fields.Boolean(
        string="Controllable",
        default=True,
        help="The manager of the center can influence this cost.",
    )
    cmc_avoidable = fields.Boolean(string="Avoidable", help="Disappears if the activity is dropped.")
    cmc_sunk = fields.Boolean(string="Sunk", help="Already incurred: irrelevant for decisions.")
    cmc_commitment = fields.Selection(
        selection=[("committed", "Committed"), ("discretionary", "Discretionary")],
        string="Commitment",
    )

    _code_company_uniq = models.UniqueIndex(
        "(code, COALESCE(company_id, 0)) WHERE code IS NOT NULL",
        "The cost element code must be unique per company "
        "(shared records included).",
    )

    @api.constrains("cmc_sunk", "cmc_avoidable")
    def _check_cmc_sunk_not_avoidable(self):
        if self.filtered(lambda element: element.cmc_sunk and element.cmc_avoidable):
            raise ValidationError(self.env._("A sunk cost cannot be avoidable."))


class CmcCostAnalysisLine(models.Model):
    _name = "cmc.cost.analysis.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Cost Analysis Matrix Line"
    _order = "run_id, state, center_id"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.closing.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    center_id = fields.Many2one(
        # restrict, as on cmc.closing.line: results of a computed closing stay
        "account.analytic.account", required=True, index=True, ondelete="restrict"
    )
    # frozen by Compute: a related field would be rewritten on the results of
    # a computed closing when the center is reclassified
    center_type = fields.Selection(
        selection=lambda self: self.env["account.analytic.account"]._fields["cmc_center_type"]._description_selection(self.env),
        readonly=True,
    )
    element_id = fields.Many2one(
        "cmc.cost.element", string="Cost Element", index=True, check_company=True
    )
    state = fields.Selection(
        selection=[("pre", "Before Closing"), ("post", "After Closing")],
        required=True,
        index=True,
    )
    amount = fields.Monetary()

    def action_open_cost_lines(self):
        """TS-008 T3: the elementary costs of this cell; the action runs as the user (no sudo).

        A cell center x element lists the cost-base lines the closing summed into it: same cost base, period,
        company, element and first center (RN-003). The reallocation cell of a final center has no line of its
        own: it opens the closing line, whose received cost is the cell.

        The cell is frozen at Compute and read for the whole company; the list is read now, with the user's
        rights. When the two differ a warning says so before the list opens (ronin RN-001/002, decision 20/12/2026
        «avviso»): the sum of the lines today against the cell, or the lines the user does not see."""
        self.ensure_one()
        run = self.run_id
        center = self.center_id
        # the reallocated cost exists only after closing; a "pre" cell with that element comes from real lines
        if self.state == "post" and self.element_id and self.element_id == self.env.ref("cmc_base.cost_element_ribaltamento", raise_if_not_found=False):
            return {
                "type": "ir.actions.act_window",
                "name": self.env._("Reallocation received by %(center)s", center=center.display_name),
                "res_model": "cmc.closing.line",
                "view_mode": "list",
                "domain": [("run_id", "=", run.id), ("center_id", "=", center.id)],
            }
        Line = self.env["account.analytic.line"]
        col = center.plan_id._column_name()
        domain = (
            Domain(Line._cmc_cost_base_domain())
            & Domain(col, "=", center.id)
            & Line._cmc_first_center_domain(col)
            & Domain("cmc_cost_element_id", "=", self.element_id.id or False)
            & Domain("company_id", "in", [False, run.company_id.id])
            & Domain("date", ">=", run.date_from)
            & Domain("date", "<=", run.date_to)
        )
        name = self.env._(
            "Cost lines of %(center)s - %(element)s", center=center.display_name,
            element=self.element_id.display_name or self.env._("no element"),
        )
        notes = self._cmc_cell_drift_notes(domain)
        action = {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "account.analytic.line",
            "view_mode": "list,form",
            # why: with hr_timesheet the default list is the timesheet one (employee, hours), without the amount
            "views": [(self.env.ref("analytic.view_account_analytic_line_tree").id, "list"), (False, "form")],
            "domain": list(domain),
        }
        if not notes:
            return action
        # why a notification: the title of a list is cut in the breadcrumb, the warning would not be read there
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": name, "message": " · ".join(notes), "type": "warning", "sticky": True, "next": action},
        }

    def _cmc_cell_drift_notes(self, domain):
        """What the list of the cell will not show. Facts only: the code sees that two figures differ, not why
        (late lines, a module that changed the cost base, a center reclassified, ronin round 2 RN-001)."""
        Line = self.env["account.analytic.line"]
        # why sudo: only the count and the sum of the cell's lines leave this method, never the lines; the cell
        # itself was read for the whole company (_cmc_cost_groups), so this is the figure to compare it with
        [(amount, count)] = Line.sudo()._read_group(domain, aggregates=["amount:sum", "__count"])
        # why sudo: the matrix rule reads parent companies (parent_of), the company rule only the active ones, so
        # with a branch active the parent record is not readable; only its name and currency are read, and the
        # name is already on the closing the user is looking at
        company = self.run_id.company_id.sudo()
        currency = company.currency_id
        notes = []
        now = -(amount or 0.0)
        if currency.compare_amounts(now, self.amount):
            notes.append(self.env._(
                "The lines sum %(now)s today, the closing computed %(cell)s",
                now=format_amount(self.env, now, currency), cell=format_amount(self.env, self.amount, currency),
            ))
        hidden = count - Line.search_count(domain)
        if hidden and company.id not in self.env.companies.ids and company.id in self.env.user.company_ids.ids:
            # the matrix rule reads parent companies, the analytic line rule does not (ronin round 2 RN-002); the
            # advice only to who can follow it: the company must be among the allowed ones (ronin round 3 RN-001)
            notes.append(self.env._("%(count)s lines of %(company)s: activate that company", count=hidden, company=company.name))
        elif hidden:
            notes.append(self.env._("%(count)s lines not visible to your profile", count=hidden))
        return notes
