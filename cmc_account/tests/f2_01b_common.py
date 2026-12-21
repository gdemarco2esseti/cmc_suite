"""Shared fixture of the Fase 2 area 01 lot B1 tests in cmc_account (FS-0101 mapping, FS-0106 classification).

The company of ``AccountTestInvoicingCommon`` («Alfa Meccanica»), with:
- the CdG centers of the spec on the root plan of the centers: MON, VER, MAN, MAG, COM, AMM, SG (final) and the job
  C-101 (same plan, no center type: a project account, DL-032);
- the general ledger accounts of FS-0106 §8.1 (codes with dots, as in the spec) and a liability counterpart;
- the natures used by the tests (plain ``cmc.cost.element`` records: no new field, so ``setUpClass`` never fails on
  the contract - each test goes red on its own);
- the actors of DL-047: Analyst (``group_cmc_user``), Controller (``group_cmc_manager``) and an accountant without any
  CdG group (``account.group_account_invoice``) who posts the documents.

Everything the contract adds (mappings, rules with destination, queue) is created inside the tests or in ``setUp``,
through the helpers below.

The mixin is a plain class (no test methods): several test files reuse it.
"""

from contextlib import contextmanager
from datetime import date

from odoo import Command
from odoo.tests.common import new_test_user

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

JAN = date(2026, 1, 1)
OCT = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_23 = date(2026, 10, 23)
OCT_28 = date(2026, 10, 28)
OCT_END = date(2026, 10, 31)
NOV = date(2026, 11, 1)
NOV_DAY = date(2026, 11, 15)
NOV_END = date(2026, 11, 30)
DEC = date(2026, 12, 1)
CLOSED_OCT = r"The period of October 2026 is closed for version Actual"


class F201bCommon(AccountTestInvoicingCommon):
    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; he builds the configuration here (DL-002). Every action
        # of the spec's roles is run with_user() as the dedicated users below.
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        Center = cls.env["account.analytic.account"]
        for code in ("MON", "VER", "MAN", "MAG", "COM", "AMM", "SG"):
            setattr(cls, code.lower(), Center.create({
                "name": "F2B %s" % code, "code": code, "plan_id": cls.plan.id, "cmc_center_type": "final",
                "company_id": cls.company.id,
            }))
        cls.c101 = Center.create({"name": "F2B C-101", "code": "C-101", "plan_id": cls.plan.id, "company_id": cls.company.id})

        Account = cls.env["account.account"].with_company(cls.company)
        accounts = {
            "materials": ("60.01", "Acquisti materie prime", "expense_direct_cost"),
            "stock_change": ("60.90", "Variazione rimanenze materie", "expense_direct_cost"),
            "salaries": ("64.01", "Salari e stipendi", "expense"),
            "social": ("64.02", "Oneri sociali", "expense"),
            "tfr": ("64.03", "TFR", "expense"),
            "energy": ("62.01", "Energia elettrica", "expense"),
            "rent": ("61.05", "Affitto capannone", "expense"),
            "consulting": ("63.10", "Consulenze", "expense"),
            "consulting_tax": ("63.11", "Consulenze fiscali", "expense"),
            "depreciation": ("68.01", "Ammortamenti", "expense_depreciation"),
            "interest": ("71.01", "Interessi passivi bancari", "expense"),
            "loss": ("75.01", "Minusvalenze", "expense"),
            "other": ("66.99", "Altri oneri diversi", "expense"),
        }
        for key, (code, name, account_type) in accounts.items():
            setattr(cls, "acc_%s" % key, Account.create({"code": code, "name": name, "account_type": account_type}))
        cls.acc_liability = Account.create({"code": "29.99", "name": "F2B counterpart", "account_type": "liability_current"})
        cls.acc_bank = Account.create({"code": "18.99", "name": "F2B bank", "account_type": "asset_current"})

        Element = cls.env["cmc.cost.element"]
        natures = {
            "n_con": ("N.CON.01", "Consulenze"),
            "n_ond": ("N.OND.01", "Oneri diversi di gestione"),
            "n_per": ("N.PER.01", "Personale"),
            "n_ene": ("N.ENE.01", "Energia"),
            "n_god": ("N.GOD.01", "Godimento beni di terzi"),
            "n_amm": ("N.AMM.01", "Ammortamenti"),
            "n_mat": ("N.MAT.01", "Materie prime dirette"),
            "n_mat2": ("N.MAT.02", "Materie prime indirette"),
        }
        for key, (code, name) in natures.items():
            setattr(cls, key, Element.create({"name": name, "code": code, "company_id": cls.company.id}))
        cls.n_fig = Element.create(
            {"name": "Affitto figurativo", "code": "N.FIG.01", "company_id": cls.company.id, "cmc_kind": "figurative"}
        )

        cls.partner_gamma = cls.env["res.partner"].create({"name": "Studio Fiscale Gamma"})
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.analyst = new_test_user(
            cls.env, login="f2b_analyst", name="F2B Analista", groups="base.group_user,cmc_base.group_cmc_user", **common,
        )
        cls.controller = new_test_user(
            cls.env, login="f2b_controller", name="F2B Controller", groups="base.group_user,cmc_base.group_cmc_manager",
            **common,
        )
        cls.accountant = new_test_user(
            cls.env, login="f2b_accountant", name="F2B Contabile", groups="base.group_user,account.group_account_invoice",
            **common,
        )

    # ---- contract helpers (fail per test, not per class) ------------------------------------

    def _map(self, account, nature=None, reason=None, date_from=JAN, approve=True, user=None, **vals):
        """A confirmed mapping (DL-033); an exclusion is approved by the Controller unless ``approve=False``."""
        values = {
            "company_id": self.company.id, "account_id": account.id, "date_from": date_from,
            "outcome": "excluded" if reason else "mapped", **vals,
        }
        if reason:
            values["exclusion_reason"] = reason
        else:
            values["element_id"] = nature.id
        mapping = self.env["cmc.account.mapping"].with_user(user or self.controller).create(values)
        if reason and approve:
            mapping.with_user(self.controller).action_approve()
        return mapping

    def _rule(self, code, destination=None, sequence=30, account=None, user=None, **vals):
        values = {
            "name": "%s rule" % code, "code": code, "sequence": sequence, "company_id": self.company.id,
            "rule_type": "account", "date_from": JAN, **vals,
        }
        if account:
            values["general_account_id"] = account.id
        if destination:
            values["destination_id"] = destination.id
        return self.env["cmc.classification.rule"].with_user(user or self.controller).create(values)

    def _bill(self, account, amount, day=OCT_DAY, distribution=None, partner=None, user=None, lines=1, post=True):
        """A vendor bill posted by the accountant without CdG rights (the engine runs inside his posting)."""
        line = {"name": "F2B %s" % account.code, "quantity": 1.0, "price_unit": amount, "account_id": account.id,
                "tax_ids": [Command.clear()]}
        if distribution:
            line["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
        move = self.env["account.move"].with_user(user or self.accountant).create({
            "move_type": "in_invoice", "partner_id": (partner or self.partner_a).id, "invoice_date": day, "date": day,
            "journal_id": self.company_data["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create(dict(line)) for _i in range(lines)],
        })
        if post:
            move.action_post()
        return move

    def _entry(self, rows, day=OCT_DAY, user=None):
        """A posted miscellaneous entry: ``rows`` = [(account, debit amount (negative = credit), distribution|None)],
        balanced on the liability counterpart."""
        line_ids = []
        total = 0.0
        for account, amount, distribution in rows:
            vals = {"name": "F2B %s" % account.code, "account_id": account.id,
                    "debit": max(amount, 0.0), "credit": max(-amount, 0.0)}
            if distribution:
                vals["analytic_distribution"] = {str(acc.id): pct for acc, pct in distribution}
            line_ids.append(Command.create(vals))
            total += amount
        line_ids.append(Command.create({
            "name": "F2B counterpart", "account_id": self.acc_liability.id,
            "debit": max(-total, 0.0), "credit": max(total, 0.0),
        }))
        move = self.env["account.move"].with_user(user or self.env.user).create({
            "move_type": "entry", "date": day, "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": line_ids,
        })
        move.action_post()
        return move

    @staticmethod
    def _gl_lines(moves, account=None):
        lines = moves.sudo().line_ids
        return lines.filtered(lambda ml: ml.account_id == account) if account else lines

    def _analytic(self, moves, account=None):
        # why sudo: the analytic lines are checked as they are, whoever reads them
        return self._gl_lines(moves, account).analytic_line_ids.sudo()

    def _suite(self, moves, account=None):
        return self._analytic(moves, account).filtered(lambda line: line.cmc_origin in ("rule", "forced"))

    def _queue(self, moves=None):
        Item = self.env["cmc.unclassified.item"].sudo()
        if moves is None:
            return Item.search([("company_id", "=", self.company.id)])
        return Item.search([("move_line_id", "in", moves.sudo().line_ids.ids)])

    def _archived(self, moves):
        """DL-090: [(month, amount)] of the archived queue items of `moves` (stale items of a closed month)."""
        # why sudo: the items are checked as they are stored, archived ones included
        Item = self.env["cmc.unclassified.item"].sudo().with_context(active_test=False)
        items = Item.search([("move_line_id", "in", moves.sudo().line_ids.ids), ("active", "=", False)])
        return sorted((item.date.replace(day=1), round(item.amount, 2)) for item in items)

    def _period(self, month=OCT, company=None):
        return self.env["cmc.control.period"].create({"company_id": (company or self.company).id, "date": month})

    def _close(self, month=OCT, threshold=None):
        if threshold is not None:
            self.company.sudo().cmc_unclassified_threshold = threshold
        period = self._period(month)
        period.with_user(self.controller).action_close()
        return period

    @contextmanager
    def _capture_queries(self):
        # same hook as assertQueries, without its exact-match assertion
        queries = []
        yield from self._patchExecute(queries, flush=True)
