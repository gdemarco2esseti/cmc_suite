"""FS-0111 AC-06, AC-09, AC-10, AC-12 and the Contabile CdG profile - DL-112, DL-116, DL-117 (lot D1).

CONTRACT (see ``cmc_base/tests/f2_01k_common.py``)
- ``cmc_account.group_cmc_accountant`` (NEW, own privilege): the same reading as Direction, plus the account mapping
  (propose), the unclassified queue and the forcings; never approves an exclusion, never changes a center or a rule
  (AC-06, matrix §3);
- AC-09: a user of Alfa only sees no center, rule or analytic line of Beta;
- AC-10: a classification rule (destination, split destinations) of Alfa pointing to a center of Beta is refused with
  "The center belongs to another company" (DL-116), next to the core check_company;
- AC-12: a vendor bill of 1,000.00 USD at 1.08 (company in EUR) -> the suite analytic line is 925.93 EUR, the
  company-currency amount of its journal item (core behaviour, regression guard).
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import ACCOUNTANT, COMPANY_MSG, DIRECTION

from .f2_01b_common import JAN, OCT_23, OCT_DAY, F201bCommon

FORCE_REASON = "Quota associativa di categoria"


class F201kAccountCommon(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_missing = set()
        groups = cls.env.ref("base.group_user") | cls.env.ref("account.group_account_invoice")
        for xmlid in (ACCOUNTANT,):
            group = cls.env.ref(xmlid, raise_if_not_found=False)
            if group:
                groups |= group
            else:
                cls._f2k_missing.add(xmlid)
        cls.cdg_accountant = new_test_user(
            cls.env, login="f2k_cdg_accountant", name="F2K Contabile CdG", group_ids=groups.ids,
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _f2k_require(self, *keys):
        missing = sorted(set(keys) & self._f2k_missing)
        if missing:
            self.fail("D1 contract missing: %s" % ", ".join(missing))


@tagged("post_install", "-at_install")
class TestF201kAccountant(F201kAccountCommon):
    """FS-0111 §3 «Contabile»: maps the accounts (proposal), works the queue, forces; reads the model."""

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self.company.sudo().write({"cmc_queue_accountant_id": self.cdg_accountant.id, "cmc_queue_analyst_id": self.analyst.id})
        self.bill = self._bill(self.acc_other, 1500.00, day=OCT_23)

    def _item(self):
        items = self._queue(self.bill)
        self.assertEqual(len(items), 1, "precondition: the 1,500.00 line is in the queue")
        return items

    def test_accountant_group_outside_the_cdg_chain(self):
        # DL-112: own privilege; the Controller does not imply it and it does not imply the Analyst
        self._f2k_require(ACCOUNTANT)
        group = self.env.ref(ACCOUNTANT)
        manager = self.env.ref("cmc_base.group_cmc_manager")
        self.assertNotEqual(group.privilege_id, manager.privilege_id)
        self.assertNotIn(group, manager.all_implied_ids)
        self.assertFalse(self.cdg_accountant.has_group("cmc_base.group_cmc_user"))

    def test_accountant_reads_what_direction_reads(self):
        # DL-117: «la stessa lettura della Direzione»
        self._f2k_require(ACCOUNTANT, DIRECTION)
        direction = new_test_user(
            self.env, login="f2k_acc_direction", groups="base.group_user,%s" % DIRECTION,
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)],
        )
        Access = self.env["ir.model.access"]
        models = [m for m in self.env["ir.model"].sudo().search([("transient", "=", False), ("model", "=like", "cmc.%")]).mapped("model")
                  if m in self.env and not self.env[m]._abstract]
        missing = [m for m in models if Access.with_user(direction).check(m, "read", False)
                   and not Access.with_user(self.cdg_accountant).check(m, "read", False)]
        self.assertFalse(missing, "the Contabile cannot read: %s" % ", ".join(sorted(missing)))

    def test_ac06_accountant_reads_center_but_cannot_change_it(self):
        # AC-06: the form of MON is read-only for the Contabile, editable for the Controller
        self._f2k_require(ACCOUNTANT)
        Center = self.env(user=self.cdg_accountant, su=False)["account.analytic.account"]
        self.assertEqual(Center.search([("id", "in", (self.mon | self.ver).ids)]), self.mon | self.ver, "all the centers (no perimeter)")
        with self.assertRaises(AccessError):
            self.mon.with_user(self.cdg_accountant).write({"name": "MON renamed"})
        self.mon.with_user(self.controller).write({"name": "F2B MON Montaggio"})
        self.assertEqual(self.mon.name, "F2B MON Montaggio")

    def test_accountant_proposes_a_mapping(self):
        # FS-0111 §3: «Mappatura dei conti: C (propone)»
        self._f2k_require(ACCOUNTANT)
        mapping = self._map(self.acc_other, self.n_ond, state="proposed", user=self.cdg_accountant)
        self.assertRecordValues(mapping, [{"state": "proposed", "create_uid": self.cdg_accountant.id}])

    def test_accountant_cannot_approve_an_exclusion(self):
        # FS-0111 §3: «C (approva)» is the Controller's; the Contabile proposes the exclusion first (no false green)
        self._f2k_require(ACCOUNTANT)
        exclusion = self._map(self.acc_loss, reason="extraordinary", approve=False, user=self.cdg_accountant)
        with self.assertRaises(AccessError):
            exclusion.with_user(self.cdg_accountant).action_approve()
        self.assertFalse(exclusion.approved)

    def test_accountant_works_the_queue(self):
        # FS-0111 §3: «Coda e forzature: C (coda conti)»: he reads the item and hands it over
        self._f2k_require(ACCOUNTANT)
        item = self._item()
        Item = self.env(user=self.cdg_accountant, su=False)["cmc.unclassified.item"]
        self.assertEqual(Item.search([("company_id", "=", self.company.id)]), item)
        item.with_user(self.cdg_accountant).write({"user_id": self.analyst.id})
        self.assertEqual(item.user_id, self.analyst)

    def test_accountant_forces_a_line(self):
        # DL-117: «più ... le forzature»
        self._f2k_require(ACCOUNTANT)
        self.env["cmc.force.classification.wizard"].with_user(self.cdg_accountant).create({
            "item_id": self._item().id, "destination_id": self.sg.id, "reason": FORCE_REASON,
        }).action_apply()
        self.assertRecordValues(self._suite(self.bill), [{"account_id": self.sg.id, "amount": -1500.00, "cmc_origin": "forced"}])
        self.assertFalse(self._queue(self.bill))

    def test_accountant_reads_rules_but_cannot_change_them(self):
        # FS-0111 §3: «Regole di classificazione: L»
        self._f2k_require(ACCOUNTANT)
        rule = self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        Rule = self.env(user=self.cdg_accountant, su=False)["cmc.classification.rule"]
        self.assertEqual(Rule.search([("id", "=", rule.id)]), rule)
        with self.assertRaises(AccessError):
            rule.with_user(self.cdg_accountant).write({"sequence": 31})


@tagged("post_install", "-at_install")
class TestF201kCompanies(F201kAccountCommon):
    """FS-0111 US-04: the data of the companies stay apart."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data_b = cls.setup_other_company(name="F2K Beta Servizi")
        cls.company_b = cls.data_b["company"]
        cls.center_b = cls.env["account.analytic.account"].create({
            "name": "F2K AMM-B", "code": "AMM-B", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company_b.id,
        })
        cls.rule_b = cls.env["cmc.classification.rule"].create({
            "name": "R-B rule", "code": "R-B", "sequence": 30, "company_id": cls.company_b.id, "rule_type": "account",
            "date_from": JAN, "general_account_id": cls.data_b["default_account_expense"].id, "destination_id": cls.center_b.id,
        })
        cls.line_b = cls.env["account.analytic.line"].create({
            "name": "F2K B cost", "account_id": cls.center_b.id, "amount": -3000.0, "date": OCT_DAY,
            "company_id": cls.company_b.id, "cmc_behavior": "fixed",
        })
        cls.line_a = cls.env["account.analytic.line"].create({
            "name": "F2K A cost", "account_id": cls.mon.id, "amount": -59000.0, "date": OCT_DAY,
            "company_id": cls.company.id, "cmc_behavior": "fixed",
        })
        cls.controller_ab = new_test_user(
            cls.env, login="f2k_controller_ab", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=cls.company.id, company_ids=[Command.set((cls.company | cls.company_b).ids)],
        )

    def test_ac09_user_of_alfa_sees_nothing_of_beta(self):
        # AC-09: U1 (Analyst of Alfa only) opens centers, rules and analytic lines: nothing of Beta
        env = self.env(user=self.analyst, su=False)
        self.assertIn(self.mon, env["account.analytic.account"].search([]), "precondition: he sees Alfa")
        self.assertNotIn(self.center_b, env["account.analytic.account"].search([]))
        self.assertFalse(env["cmc.classification.rule"].search([("company_id", "=", self.company_b.id)]))
        lines = env["account.analytic.line"].search([("id", "in", (self.line_a | self.line_b).ids)])
        self.assertEqual(lines, self.line_a)
        with self.assertRaises(AccessError):
            self.line_b.with_user(self.analyst).read(["amount"])

    def test_ac10_rule_with_destination_of_another_company(self):
        # AC-10: «Il centro appartiene a un'altra azienda» (the Controller sees both companies: only the check refuses)
        with self.assertRaisesRegex(UserError, COMPANY_MSG):
            self._rule("R-AB", self.center_b, sequence=40, account=self.acc_consulting, user=self.controller_ab)

    def test_ac10_rule_changed_to_destination_of_another_company(self):
        # AC-10: the same when an existing rule is changed
        rule = self._rule("R-AB", self.amm, sequence=40, account=self.acc_consulting, user=self.controller_ab)
        with self.assertRaisesRegex(UserError, COMPANY_MSG):
            rule.with_user(self.controller_ab).write({"destination_id": self.center_b.id})
        self.env.invalidate_all()
        self.assertEqual(rule.destination_id, self.amm)

    def test_ac10_split_destination_of_another_company(self):
        # §11 «e analoghi»: a share of a split rule towards Beta is refused the same way
        with self.assertRaisesRegex(UserError, COMPANY_MSG):
            self._rule(
                "R-ABS", rule_type="split", account=self.acc_energy, user=self.controller_ab,
                split_line_ids=[Command.create({"destination_id": self.mon.id, "percentage": 60.0}),
                                Command.create({"destination_id": self.center_b.id, "percentage": 40.0})],
            )


@tagged("post_install", "-at_install")
class TestF201kCurrency(F201bCommon):
    """FS-0111 US-05 / AC-12: foreign currency enters the analytic at the rate of the general ledger."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.data_eur = cls.setup_other_company(name="F2K Alfa EUR", currency_id=eur.id)
        cls.alfa = cls.data_eur["company"]
        cls.usd = cls.env.ref("base.USD")
        cls.usd.active = True
        cls.env["res.currency.rate"].create({"name": "2026-10-01", "rate": 1.08, "currency_id": cls.usd.id, "company_id": cls.alfa.id})
        cls.mon_eur = cls.env["account.analytic.account"].create({
            "name": "F2K MON EUR", "code": "MON", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.alfa.id,
        })
        cls.expense = cls.data_eur["default_account_expense"]
        nature = cls.env["cmc.cost.element"].create({"name": "Materie", "code": "N.MAT.EUR", "company_id": cls.alfa.id})
        cls.env["cmc.account.mapping"].create({
            "company_id": cls.alfa.id, "account_id": cls.expense.id, "date_from": JAN, "outcome": "mapped", "element_id": nature.id,
        })
        cls.env["cmc.classification.rule"].create({
            "name": "R-EUR rule", "code": "R-EUR", "sequence": 30, "company_id": cls.alfa.id, "rule_type": "account",
            "date_from": JAN, "general_account_id": cls.expense.id, "destination_id": cls.mon_eur.id,
        })

    def test_ac12_foreign_currency_bill_at_the_ledger_rate(self):
        # AC-12: 1,000.00 USD at 1.08 -> 925.93 EUR on MON, equal to the journal item in EUR
        self.assertEqual(self.alfa.currency_id, self.env.ref("base.EUR"), "precondition: Alfa in EUR")
        move = self.env["account.move"].with_company(self.alfa).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": OCT_DAY, "date": OCT_DAY,
            "currency_id": self.usd.id, "journal_id": self.data_eur["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create({
                "name": "F2K USD", "quantity": 1.0, "price_unit": 1000.0, "account_id": self.expense.id, "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        gl = move.line_ids.filtered(lambda ml: ml.account_id == self.expense)
        self.assertAlmostEqual(gl.balance, 925.93, places=2)
        suite = gl.analytic_line_ids.sudo().filtered(lambda line: line.cmc_origin == "rule")
        self.assertRecordValues(suite, [{"account_id": self.mon_eur.id, "amount": -925.93, "currency_id": self.env.ref("base.EUR").id}])
