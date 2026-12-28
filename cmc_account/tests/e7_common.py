"""Shared fixture of the Lot E7 tests (FS-0108 AC-09/10/13 revenue part, FS-0103 AC-11, FS-0110 QC-06; AD-205).

Contract: docs/plans/2026-12-21-lotto-E7-contract.md. On top of ``F201bCommon`` («Alfa Meccanica», Analyst, Controller and an
accountant without CdG groups who posts the documents):
- the revenue accounts 70.01 «Ricavi vendite» (income) and 79.01 «Plusvalenze» (income_other), the nature «Ricavi di vendita»;
- the revenue centre VEN on the plan of the centres (the destination of the routing, AD-205);
- the FS-0108 actors: Rossi Spa (Milano, Italia) with a contact of Torino, the agent G. Conti and a second salesperson;
- product P1 of the family «Valvole» and product P2.

The routing switch and its centre are written in each test (``_routing``): ``setUpClass`` never fails on the contract, each
test goes red on its own. The documents are posted by the accountant (the engine runs inside his posting).
"""

from odoo import Command
from odoo.tests.common import new_test_user

from .f2_01b_common import OCT_DAY, F201bCommon

ROUTED = "revenue"


class E7Common(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.acc_sales = Account.create({"code": "70.01", "name": "Ricavi vendite", "account_type": "income"})
        cls.acc_gain = Account.create({"code": "79.01", "name": "Plusvalenze", "account_type": "income_other"})
        cls.n_revenue = cls.env["cmc.cost.element"].create({"name": "Ricavi di vendita", "code": "N.RIC.01", "company_id": cls.company.id})
        cls.ven = cls.env["account.analytic.account"].create({
            "name": "E7 Ricavi di vendita", "code": "VEN", "plan_id": cls.plan.id, "company_id": cls.company.id, "cmc_center_type": "final",
        })
        cls.ven2 = cls.env["account.analytic.account"].create({
            "name": "E7 Ricavi estero", "code": "VEN2", "plan_id": cls.plan.id, "company_id": cls.company.id, "cmc_center_type": "final",
        })

        cls.italy = cls.env.ref("base.it")
        cls.state_mi = cls.env.ref("base.state_it_mi")
        cls.state_to = cls.env.ref("base.state_it_to")
        Partner = cls.env["res.partner"]
        cls.rossi = Partner.create({
            "name": "E7 Rossi Spa", "is_company": True, "country_id": cls.italy.id, "state_id": cls.state_mi.id,
        })
        cls.rossi_contact = Partner.create({
            "name": "E7 Mario Verdi", "parent_id": cls.rossi.id, "type": "invoice", "country_id": cls.italy.id, "state_id": cls.state_to.id,
        })
        cls.bianchi = Partner.create({
            "name": "E7 Bianchi Srl", "is_company": True, "country_id": cls.italy.id, "state_id": cls.state_to.id,
        })

        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.conti = new_test_user(cls.env, login="e7_conti", name="E7 G. Conti", groups="base.group_user", **common)
        cls.ferri = new_test_user(cls.env, login="e7_ferri", name="E7 L. Ferri", groups="base.group_user", **common)
        cls.outsider = new_test_user(cls.env, login="e7_outsider", name="E7 Senza CdG", groups="base.group_user", **common)

        cls.valves = cls.env["product.category"].create({"name": "E7 Valvole"})
        Product = cls.env["product.product"]
        cls.p1 = Product.create({"name": "E7 P1", "default_code": "P1", "categ_id": cls.valves.id, "list_price": 120.0})
        cls.p2 = Product.create({"name": "E7 P2", "default_code": "P2", "categ_id": cls.valves.id, "list_price": 50.0})

    def setUp(self):
        super().setUp()
        # the engine of the costs is on (DL-035); the routing is NOT: each test switches it
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers ----------------------------------------------------------------------------------------------------

    def _routing(self, on=True, center=None, company=None):
        """AD-205: the company setting «route the revenues» and its revenue centre (configuration of the Controller)."""
        company = company or self.company
        vals = {"cmc_revenue_routing": on}
        if on:
            vals["cmc_revenue_center_id"] = (center or self.ven).id
        company.sudo().write(vals)

    def _invoice(self, rows, partner=None, salesperson=None, day=OCT_DAY, move_type="out_invoice", post=True, user=None, company=None):
        """A customer invoice posted by the accountant; ``rows`` = [(product|None, quantity, price, distribution|None, account|None)]."""
        company = company or self.company
        lines = []
        for product, quantity, price, distribution, account in rows:
            line = {"name": "E7 %s" % (product.default_code if product else "riga"), "quantity": quantity, "price_unit": price,
                    "tax_ids": [Command.clear()]}
            if product:
                line["product_id"] = product.id
            if account:
                line["account_id"] = account.id
            elif company == self.company:
                line["account_id"] = self.acc_sales.id
            if distribution:
                line["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
            lines.append(Command.create(line))
        journal = self.company_data["default_journal_sale"] if company == self.company else self.env["account.journal"].search(
            [("company_id", "=", company.id), ("type", "=", "sale")], limit=1,
        )
        move = self.env["account.move"].with_user(user or self.accountant).with_company(company).create({
            "move_type": move_type, "partner_id": (partner or self.rossi).id, "invoice_date": day, "date": day,
            "invoice_user_id": (salesperson or self.conti).id, "journal_id": journal.id, "invoice_line_ids": lines,
        })
        if post:
            move.action_post()
        return move

    def _fv0412(self, distribution=None, day=OCT_DAY, partner=None):
        """FS-0108 AC-09: FV/2026/0412 to Rossi Spa, agent G. Conti, 100 pcs of P1 at 120.00 = 12,000.00."""
        return self._invoice([(self.p1, 100.0, 120.0, distribution, None)], partner=partner, day=day)

    def _revenue_lines(self, moves, account=None):
        # why sudo: the analytic lines are checked as they are stored, whoever reads them
        return self._analytic(moves, account or self.acc_sales)

    def _routed(self, moves, account=None):
        return self._revenue_lines(moves, account).filtered(lambda line: line.cmc_origin == ROUTED)

    def _distributed(self, moves, account=None):
        return self._revenue_lines(moves, account).filtered(lambda line: line.cmc_origin in ("distribution", "excluded"))

    def _checks(self, period, user=None):
        period.with_user(user or self.analyst).action_cmc_run_quality_checks()
        return period

    def _qc06(self, period):
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-06")
        self.assertEqual(len(result), 1, "one result of QC-06")
        return result

    def _statement(self, date_from, date_to, user=None, company=None):
        statement = self.env["cmc.coge.statement"].with_user(user or self.analyst).create({
            "company_id": (company or self.company).id, "date_from": date_from, "date_to": date_to,
        })
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _revenue_rows(statement, codes=("A", "B", "G", "CTRL")):
        rows = {}
        for code in codes:
            lines = statement.line_ids.filtered(lambda line, code=code: line.section == "revenue" and line.code == code)
            rows[code] = round(sum(lines.mapped("amount")), 2)
        return rows

    def _reclassify(self, month, user=None):
        wizard = self.env["cmc.reclassify.wizard"].with_user(user or self.controller).create({"company_id": self.company.id, "date": month})
        wizard.action_preview()
        wizard.action_apply()
        return wizard

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - before
