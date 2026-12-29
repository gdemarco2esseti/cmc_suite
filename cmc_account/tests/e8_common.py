"""Shared fixture of the Lot E8 tests (FS-0109 figurative costs, FS-0110 row J and QC-14; AD-207).

Contract: docs/plans/2026-12-21-lotto-E8-contract.md. On top of ``F201bCommon`` («Alfa Meccanica», centres AMM / MAG / SG,
Analyst, Controller, accountant without CdG groups):
- the three figurative natures of FS-0109 §6 (interest, rent = ``n_fig`` of the common, owner compensation);
- the general ledger accounts 10.01 «Capitale sociale» and 10.02 «Riserve» (equity) and 64.20 «Compensi amministratori»;
- the owner «A. Martini» and a second director «B. Neri» (the compensation is read per person);
- a user outside the CdG.

The settings of FS-0109 §7.1 are created by the Controller in each test (``_october_settings``): ``setUpClass`` never
fails on the contract, each test goes red on its own. The figurative lines are always produced by the real generator
(``cmc.figurative.setting._cmc_generate`` or the period action of the Analyst), never written by hand.
"""

from datetime import date

from odoo import Command
from odoo.fields import Domain
from odoo.tests.common import new_test_user

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .f2_01b_common import JAN, OCT, OCT_DAY, F201bCommon

OCT_LAST = date(2026, 10, 31)
INTEREST = 1666.67  # 500,000.00 x 4.00 % / 12
RENT = 2500.00
COMPENSATION = 6000.00
FIGURATIVE = 10166.67  # FS-0109 §8.2
RATE_NOTE = "Rendimento BTP 10 anni + 0,5%, rilevato al 02/01/2026"
NO_LIMIT = 1e9
RELOCATION_LOCK = r"Lines posted by a run change only by computing or resetting it"


class E8Common(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Element = cls.env["cmc.cost.element"]
        cls.n_fig_int = Element.create({
            "name": "Interessi figurativi sul capitale proprio", "code": "E8.FIG.INT", "company_id": cls.company.id,
            "cmc_kind": "figurative",
        })
        cls.n_fig_rent = cls.n_fig  # «Affitto figurativo», N.FIG.01 of the common
        cls.n_fig_comp = Element.create({
            "name": "Compenso figurativo dell'imprenditore", "code": "E8.FIG.COMP", "company_id": cls.company.id,
            "cmc_kind": "figurative",
        })
        Account = cls.env["account.account"].with_company(cls.company)
        cls.acc_capital = Account.create({"code": "10.01", "name": "Capitale sociale", "account_type": "equity"})
        cls.acc_reserves = Account.create({"code": "10.02", "name": "Riserve", "account_type": "equity"})
        cls.acc_admin_comp = Account.create({"code": "64.20", "name": "Compensi amministratori", "account_type": "expense"})

        Partner = cls.env["res.partner"]
        cls.martini = Partner.create({"name": "E8 A. Martini (titolare)"})
        cls.neri = Partner.create({"name": "E8 B. Neri (amministratore)"})
        cls.outsider = new_test_user(
            cls.env, login="e8_outsider", name="E8 Senza CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def setUp(self):
        super().setUp()
        # the classification engine is on (DL-035), so a bill reaches G of the statement
        self._map(self.acc_consulting, self.n_con)

    # ---- settings (configuration of the Controller, FS-0109 §5.1) -----------------------------------------------------

    def _setting(self, figurative_type, user=None, company=None, **vals):
        values = {
            "company_id": (company or self.company).id, "figurative_type": figurative_type, "date_from": JAN, **vals,
        }
        Setting = self.env["cmc.figurative.setting"].with_user(user or self.controller)
        # another company is reached through the allowed companies, as the company switcher does
        return (Setting.with_company(company) if company else Setting).create(values)

    def _interest(self, **vals):
        """FS-0109 §7.1 step 1: equity 500,000.00 (manual), rate 4.00 %, centre AMM."""
        values = {
            "element_id": self.n_fig_int.id, "center_id": self.amm.id, "equity_source": "manual",
            "equity_amount": 500000.00, "rate": 4.0, "rate_note": RATE_NOTE, **vals,
        }
        return self._setting("interest", **values)

    def _rent(self, **vals):
        """FS-0109 §7.1 step 2: the owner's warehouse, 2,500.00 a month, centre MAG."""
        values = {
            "element_id": self.n_fig_rent.id, "center_id": self.mag.id, "monthly_rent": RENT,
            "property_name": "Magazzino via Roma, proprietà del titolare", "property_owned": False, **vals,
        }
        return self._setting("rent", **values)

    def _compensation(self, **vals):
        """FS-0109 §7.1 step 3: market 6,000.00 a month, account 64.20, centre AMM."""
        values = {
            "element_id": self.n_fig_comp.id, "center_id": self.amm.id, "partner_id": self.martini.id,
            "market_compensation": COMPENSATION, "compensation_account_ids": [Command.set(self.acc_admin_comp.ids)], **vals,
        }
        return self._setting("owner_compensation", **values)

    def _october_settings(self, person=None):
        """`person`: a further round of settings needs another one, one compensation per person and period (DL-222)."""
        return self._interest() | self._rent() | self._compensation(**({"partner_id": person.id} if person else {}))

    # ---- the generator ------------------------------------------------------------------------------------------------

    def _generate(self, month=OCT, company=None):
        """The model entry point: {"lines": analytic lines, "warnings": [str]}."""
        return self.env["cmc.figurative.setting"]._cmc_generate(company or self.company, month)

    def _generate_as_analyst(self, month=OCT, user=None):
        """FS-0109 §7.1 step 4: the Analyst presses «Compute» on the period of the month (Controlling > Collection)."""
        period = self._period_of(month)
        return period.with_user(user or self.analyst).action_cmc_generate_figurative()

    def _period_of(self, month=OCT, company=None):
        company = company or self.company
        period = self.env["cmc.control.period"].sudo().search([
            ("company_id", "=", company.id), ("version_id", "=", False), ("date", "=", month),
        ])
        return period.sudo(False) if period else self._period(month, company=company)

    def _figurative_lines(self, month=OCT, company=None):
        # why sudo: the generated lines are checked as they are stored, whoever reads them
        return self.env["account.analytic.line"].sudo().search(
            Domain("company_id", "=", (company or self.company).id) & Domain("cmc_figurative_setting_id", "!=", False)
            & Domain("date", ">=", month) & Domain("date", "<=", month_end(month))
        )

    @staticmethod
    def _cost(lines):
        return round(-sum(lines.mapped("amount")), 2)

    # ---- ledger -----------------------------------------------------------------------------------------------------

    def _compensation_entry(self, amount, partner, day=OCT_DAY, lines=1):
        """Director compensation booked on 64.20 for ``partner`` (``lines`` equal lines of ``amount`` each)."""
        rows = [
            Command.create({"name": "E8 compenso", "account_id": self.acc_admin_comp.id, "partner_id": partner.id,
                            "debit": amount, "credit": 0.0})
            for _index in range(lines)
        ]
        rows.append(Command.create({
            "name": "E8 contropartita", "account_id": self.acc_liability.id, "debit": 0.0, "credit": amount * lines,
        }))
        move = self.env["account.move"].create({
            "move_type": "entry", "date": day, "journal_id": self.company_data["default_journal_misc"].id, "line_ids": rows,
        })
        move.action_post()
        return move

    def _equity_entry(self, capital, reserves=0.0, day=date(2025, 12, 31)):
        """Equity at the start of the fiscal year: credit balances of 10.01 and 10.02 (negative amount = debit)."""
        rows = [(self.acc_capital, -capital, None)]
        if reserves:
            rows.append((self.acc_reserves, -reserves, None))
        return self._entry(rows, day=day)

    # ---- October analytic costs (FS-0109 §8.1) ------------------------------------------------------------------------

    def _october_costs(self):
        """282,000.00 of non-figurative classified cost: AMM 22,000.00, MAG 10,000.00, the rest on SG (FS-0109 §8.1)."""
        AL = self.env["account.analytic.line"]
        for center, nature, amount in (
            (self.amm, self.n_per, 18000.00), (self.amm, self.n_con, 2000.00), (self.amm, self.n_amm, 2000.00),
            (self.mag, self.n_per, 9000.00), (self.mag, self.n_amm, 1000.00), (self.sg, self.n_ond, 250000.00),
        ):
            AL.create({
                "name": "E8 costo classificato", "account_id": center.id, "amount": -amount, "date": OCT_DAY,
                "company_id": self.company.id, "cmc_cost_element_id": nature.id, "cmc_behavior": "fixed",
            })

    # ---- checks and statement -----------------------------------------------------------------------------------------

    def _checks(self, month=OCT, user=None):
        period = self._period_of(month)
        period.with_user(user or self.analyst).action_cmc_run_quality_checks()
        return period

    def _qc14(self, period):
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-14")
        self.assertEqual(len(result), 1, "one result of QC-14")
        return result

    def _statement(self, date_from=OCT, date_to=OCT_LAST, user=None):
        statement = self.env["cmc.coge.statement"].with_user(user or self.analyst).create({
            "company_id": self.company.id, "date_from": date_from, "date_to": date_to,
        })
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _row(statement, code):
        lines = statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)
        return round(sum(lines.mapped("amount")), 2)

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - before
