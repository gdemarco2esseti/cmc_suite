import io
from collections import defaultdict

import xlsxwriter

from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import format_date
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_quality_check import domain_literal, open_rows_action
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

from .account_move_line import EXPENSE_TYPES, REVENUE_TYPES
from .cmc_gl_month_balance import GL_ROWS

XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXCLUSION_REASONS = ("financial", "extraordinary", "tax")
# (section, account types, sign): a revenue is read with the sign turned, so every amount of the statement is positive
SECTIONS = (("cost", EXPENSE_TYPES, 1.0), ("revenue", REVENUE_TYPES, -1.0))


class CmcCogeStatement(models.TransientModel):
    """FS-0110 §5.1 / DL-104: from the general ledger to the analytic total, row by row. Computed at every opening."""

    _name = "cmc.coge.statement"
    _description = "General / Analytic Accounting Reconciliation"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    date_to = fields.Date(required=True, default=lambda self: month_end(fields.Date.context_today(self)))
    name = fields.Char(compute="_compute_name")
    line_ids = fields.One2many("cmc.coge.statement.line", "statement_id", string="Rows")

    @api.depends("company_id", "date_from", "date_to")
    def _compute_name(self):
        for statement in self:
            statement.name = self.env._(
                "Reconciliation %(company)s %(from)s - %(to)s", company=statement.company_id.name or "",
                **{"from": format_date(self.env, statement.date_from) if statement.date_from else "",
                   "to": format_date(self.env, statement.date_to) if statement.date_to else ""},
            )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(statement.date_from > statement.date_to for statement in self):
            raise ValidationError(self.env._("The start date must not be after the end date."))

    @api.onchange("company_id", "date_from", "date_to")
    def _onchange_period(self):
        # never the header of one period over the rows of another
        self.line_ids = [Command.clear()]

    def write(self, vals):
        # the export and the print carry the period in the header: the rows always follow it
        # why before: the same save may drop the rows the screen has emptied
        computed = self.filtered("line_ids") if vals.keys() & {"company_id", "date_from", "date_to"} else self.browse()
        res = super().write(vals)
        for statement in computed:
            statement._cmc_compute_lines()
        return res

    # ---- rows ------------------------------------------------------------------------------------

    @api.model
    def _cmc_statement_contributions(self, company, date_from, date_to):
        """[row values] the bridges add (H): {section, code, name, amount, sequence, res_model, domain}."""
        return []

    def action_compute(self):
        self._cmc_compute_lines()
        return True

    def _cmc_compute_lines(self):
        """(Re)build the rows: one unlink and one batch create, a fixed number of reads whatever the months and lines."""
        self.ensure_one()
        company, date_from, date_to = self.company_id, self.date_from, self.date_to
        # gate of the readers: a user outside the CdG, or of another company, reads nothing
        scope = self.env["account.move.line"]._cmc_reader_scope(company)
        closed = bool(self.env["cmc.control.period"]._cmc_closed_months(company, date_from, date_to))
        rows = []
        for section, types, sign in SECTIONS:
            rows += self._cmc_ledger_rows(scope, company, date_from, date_to, section, types, sign, closed)
        rows += self._cmc_analytic_rows(company, date_from, date_to, rows)
        self.line_ids.unlink()
        self.env["cmc.coge.statement.line"].create([
            {
                "statement_id": self.id, "section": row["section"], "code": row["code"], "reason": row.get("reason", False),
                "name": row["name"], "amount": company.currency_id.round(row["amount"]), "sequence": row["sequence"],
                "res_model": row.get("res_model", False),
                "domain": domain_literal(row["domain"]) if row.get("domain") is not None else False,
            }
            for row in rows
        ])

    @api.model
    def _cmc_ledger_rows(self, scope, company, date_from, date_to, section, types, sign, closed):
        """The rows A..G and the control row of a section, from the ledger by date and the figures of the window reader."""
        _ = self.env._
        Line = scope.env["account.move.line"]
        by_type = Domain("account_id.account_type", "in", types)
        posted = Line._cmc_posted_domain(company, date_from, date_to)
        ((balance,),) = scope._read_group(posted & by_type, [], ["balance:sum"])
        figures = self.env["cmc.gl.month.balance"]._cmc_window_figures(company, date_from, date_to, by_type)

        def total(component):
            return sign * sum(figures[component].values())

        excluded, accounts = defaultdict(float), defaultdict(list)
        for (account, _day, reason), amount in figures["excluded"].items():
            excluded[reason] += sign * amount
            accounts[reason].append(account.id)
        ledger = sign * (balance or 0.0)
        # F: what the ledger holds by date and the window does not (late postings), negative where they arrive
        late = Line._cmc_posted_domain(company, False, date_to) & by_type & (
            Domain("date", ">=", date_from) & Domain("cmc_month", ">", date_to)
            | Domain("cmc_month", ">=", month_start(date_from)) & Domain("date", "<", date_from)
        )
        window = Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to)
        analytic = Domain("company_id", "=", company.id) & window & Domain("general_account_id.account_type", "in", types)
        queue = Domain("company_id", "=", company.id) & window & (
            Domain("active", "in", [True, False]) if closed else Domain("active", "=", True)
        )
        deferred = Domain("company_id", "=", company.id) & Domain("cmc_excluded", "=", False) & Domain("cmc_reference_date", "!=", False) & (
            window | Domain("cmc_reference_date", ">=", month_start(date_from)) & Domain("cmc_reference_date", "<=", date_to)
        ) & Domain("general_account_id.account_type", "in", types)
        spec = [
            ("A", 10, _("General ledger"), ledger, "account.move.line", posted & by_type, None),
            *[
                ("B", 20 + index, _("Excluded: %s", self._cmc_reason_label(reason)), excluded[reason], "account.move.line",
                 posted & Domain("account_id", "in", accounts[reason]), reason)
                for index, reason in enumerate(EXCLUSION_REASONS)
            ],
            ("C", 30, _("Replaced by operational sources"), excluded["replaced"], "account.move.line",
             posted & Domain("account_id", "in", accounts["replaced"]), None),
            ("D", 40, _("Not classified (queue)"), total("queue"), "cmc.unclassified.item", queue, None),
            ("E", 50, _("Deferred by accrual"), total("deferred"), "account.analytic.line", deferred, None),
            ("F", 60, _("Posted after the close"), ledger - total("photo"), "account.move.line", late, None),
            ("G", 70, _("Classified from the general ledger"), total("classified"), "account.analytic.line",
             analytic & Domain("cmc_excluded", "=", False) & GL_ROWS, None),
        ]
        rows = [
            {"section": section, "code": code, "sequence": sequence, "name": name, "amount": amount, "res_model": res_model,
             "domain": domain, "reason": reason}
            for code, sequence, name, amount, res_model, domain, reason in spec
        ]
        by_code = defaultdict(float)
        for row in rows:
            by_code[row["code"]] += row["amount"]
        control = by_code["A"] - sum(amount for code, amount in by_code.items() if code != "A")
        return rows + [{"section": section, "code": "CTRL", "sequence": 130, "name": _("Control row"), "amount": control}]

    @api.model
    def _cmc_reason_label(self, reason):
        return dict(self.env["cmc.account.mapping"]._fields["exclusion_reason"]._description_selection(self.env)).get(reason, reason)

    @api.model
    def _cmc_merged_contributions(self, company, date_from, date_to):
        """AD-201: the contributions of the bridges that share a code become one row: amounts summed, domains OR-ed."""
        merged = {}
        for row in self._cmc_statement_contributions(company, date_from, date_to):
            if row["code"] in merged:
                merged[row["code"]]["amount"] += row["amount"]
                merged[row["code"]]["domains"].append(Domain(row["domain"]))
            else:
                merged[row["code"]] = {**row, "domains": [Domain(row["domain"])]}
        return [
            {**{key: value for key, value in row.items() if key != "domains"}, "domain": Domain.OR(row["domains"])}
            for row in merged.values()
        ]

    @api.model
    def _cmc_consumption_gap(self, company, date_from, date_to):
        """{"C", "H", "I"} of the statement (cost section) without building its rows: QC-04 reads the same figures."""
        by_type = Domain("account_id.account_type", "in", EXPENSE_TYPES)
        figures = self.env["cmc.gl.month.balance"]._cmc_window_figures(company, date_from, date_to, by_type)
        replaced = sum(amount for (_account, _day, reason), amount in figures["excluded"].items() if reason == "replaced")
        consumed = sum(row["amount"] for row in self._cmc_merged_contributions(company, date_from, date_to) if row["code"] == "H")
        round_ = company.currency_id.round
        return {"C": round_(replaced), "H": round_(consumed), "I": round_(round_(replaced) - round_(consumed))}

    @api.model
    def _cmc_analytic_rows(self, company, date_from, date_to, rows):
        """J, OTHER, I, K, L and the rows of the bridges (H): the analytic lines that have no general account."""
        _ = self.env._
        # why sudo: aggregates of the analytic lines, read inside the gate of the ledger readers
        Analytic = self.env["account.analytic.line"].sudo()
        extra = self._cmc_merged_contributions(company, date_from, date_to)
        window = Domain("company_id", "=", company.id) & Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to)
        figurative = window & Domain("general_account_id", "=", False) & Domain("cmc_excluded", "=", False) & Domain("cmc_cost_element_id.cmc_kind", "=", "figurative")
        # AD-202/AD-203: row L is built here from the one transfer predicate, whatever the bridges
        legs = window & Domain(Analytic._cmc_transfer_leg_domain())
        other = (
            window & Domain("general_account_id", "=", False) & Domain("cmc_is_relocation", "=", False)
            & Domain(Analytic._cmc_cost_base_domain()) & ~figurative & ~legs
        )
        for row in extra:
            if row["res_model"] == "account.analytic.line":
                other &= ~Domain(row["domain"])
        ((transfers,),) = Analytic._read_group(legs, [], ["amount:sum"])
        costs = {}
        for code, domain in (("J", figurative), ("OTHER", other)):
            ((amount,),) = Analytic._read_group(domain, [], ["amount:sum"])
            costs[code] = -(amount or 0.0)
        cost = {row["code"]: row["amount"] for row in rows if row["section"] == "cost"}
        claimed = sum(row["amount"] for row in extra if row["code"] == "H")
        base = {"section": "cost", "res_model": "account.analytic.line"}
        return [
            *[{"section": "cost", **row} for row in extra],
            {
                **base, "code": "L", "sequence": 120, "name": _("Internal transfers (informative)"),
                "amount": company.currency_id.round(-(transfers or 0.0)), "domain": legs,
            },
            {**base, "code": "I", "sequence": 90, "name": _("Difference C - H"), "amount": cost["C"] - claimed, "res_model": False},
            {**base, "code": "J", "sequence": 100, "name": _("Figurative costs (analytic only)"), "amount": costs["J"], "domain": figurative},
            {**base, "code": "OTHER", "sequence": 105, "name": _("Other analytic lines without accounting"), "amount": costs["OTHER"], "domain": other},
            {
                "section": "cost", "code": "K", "sequence": 110, "name": _("Total analytic costs"),
                "amount": cost["G"] + claimed + costs["J"] + costs["OTHER"],
            },
        ]

    # ---- opening and export ----------------------------------------------------------------------

    def _cmc_compute_missing_lines(self):
        """A document asked for before Compute: never headers only. One pass, whatever it gives."""
        for statement in self.filtered(lambda statement: not statement.line_ids):
            statement._cmc_compute_lines()

    def action_export_xlsx(self):
        self.ensure_one()
        self._cmc_compute_missing_lines()
        attachment = self._cmc_attach_xlsx("%s.xlsx" % self._cmc_file_stem(), self)
        return {"type": "ir.actions.act_url", "url": "/web/content/%s?download=true" % attachment.id, "target": "self"}

    def _cmc_file_stem(self):
        """<company> <YYYY-MM>[_<YYYY-MM>]"""
        months = dict.fromkeys(day.strftime("%Y-%m") for day in (self.date_from, self.date_to))
        return "%s %s" % (self.company_id.name, "_".join(months))

    def _cmc_attach_xlsx(self, name, record):
        """The computed rows as an .xlsx attached to `record`: the one content of the export and of the copy of the close."""
        self.ensure_one()
        return self.env["ir.attachment"].create({
            "name": name, "raw": self._cmc_xlsx_content(), "res_model": record._name, "res_id": record.id,
            "mimetype": XLSX_MIMETYPE,
        })

    def _cmc_xlsx_content(self):
        _ = self.env._
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = book.add_worksheet(_("Reconciliation"))
        bold = book.add_format({"bold": True})
        number = book.add_format({"num_format": "#,##0.00"})
        sections = dict(self.env["cmc.coge.statement.line"]._fields["section"]._description_selection(self.env))
        header = [
            self.name, _("Company: %s", self.company_id.name),
            _("Period: %(from)s - %(to)s", **{"from": format_date(self.env, self.date_from), "to": format_date(self.env, self.date_to)}),
            _("Extraction date: %s", format_date(self.env, fields.Date.context_today(self))),
        ]
        for index, text in enumerate(header):
            sheet.write(index, 0, text, bold)
        for column, title in enumerate((_("Section"), _("Code"), _("Description"), _("Amount"))):
            sheet.write(5, column, title, bold)
        for index, line in enumerate(self.line_ids.sorted(lambda line: (line.section, line.sequence)), start=6):
            sheet.write(index, 0, sections[line.section])
            sheet.write(index, 1, line.code)
            sheet.write(index, 2, line.name)
            sheet.write_number(index, 3, line.amount, number)
        sheet.set_column(0, 2, 28)
        sheet.set_column(3, 3, 18)  # why: a narrower amount column shows ####
        book.close()
        return output.getvalue()


class ReportCmcCogeStatement(models.AbstractModel):
    _name = "report.cmc_account.report_cmc_coge_statement"
    _description = "General / Analytic Accounting Reconciliation Print"

    # why here and not on the button: every way to print goes through the report
    @api.model
    def _get_report_values(self, docids, data=None):
        statements = self.env["cmc.coge.statement"].browse(docids)
        statements._cmc_compute_missing_lines()
        return {"doc_ids": docids, "doc_model": statements._name, "docs": statements}


class CmcCogeStatementLine(models.TransientModel):
    _name = "cmc.coge.statement.line"
    _description = "General / Analytic Accounting Reconciliation Row"
    _order = "section, sequence, id"

    statement_id = fields.Many2one("cmc.coge.statement", required=True, ondelete="cascade", index=True)
    section = fields.Selection(selection=[("cost", "Costs"), ("revenue", "Revenues")], required=True)
    code = fields.Char(required=True)
    reason = fields.Selection(
        selection=[("financial", "Financial management"), ("extraordinary", "Extraordinary / neutral"), ("tax", "Income taxes")],
    )
    name = fields.Char(required=True)
    amount = fields.Float(digits=(16, 2))
    sequence = fields.Integer()
    res_model = fields.Char()
    domain = fields.Char()

    def action_open_lines(self):
        self.ensure_one()
        return open_rows_action(self.env, self.name, self.res_model, safe_eval(self.domain or "[]"), {"active_test": False})
