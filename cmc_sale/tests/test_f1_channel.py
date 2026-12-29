"""Lot F1: the sales channel (sales team) on the analytic revenues (FS-0108 AC-09 / AC-10, FS-0103 AC-11, RF-INT-015).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, F1. Fixed here where the contract leaves it open:
- ``account.analytic.line.cmc_team_id`` (Many2one ``crm.team``, "Sales Channel", readonly, index btree_not_null) is written by the
  posting on every revenue line, routed or distributed, from ``account.move.team_id``;
- the manifest of ``cmc_sale`` names a ``post_init_hook`` (any name): the test calls the function the manifest names, twice;
- the views of ``cmc_account.action_cmc_revenue_lines`` show the column, the search field and a group by filter on ``cmc_team_id``.
The documents are posted by the accountant without CdG or sales groups. The team is set on the draft by the test (as the core
default does from the salesperson); the analytic lines always come from the real posting.
"""

from lxml import etree

from odoo import SUPERUSER_ID, Command
from odoo.exceptions import AccessError
from odoo.modules.module import Manifest
from odoo.tests.common import new_test_user, tagged

import odoo.addons.cmc_sale as cmc_sale
from odoo.addons.cmc_account.tests.e7_common import E7Common
from odoo.addons.cmc_account.tests.f2_01b_common import NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END
from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO

NO_LIMIT = 1e9
KEPT_FIELDS = ["amount", "date", "unit_amount", "cmc_origin", "cmc_salesperson_id", "partner_id", "account_id"]


@tagged("post_install", "-at_install")
class TestF1Channel(E7Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Team = cls.env["crm.team"].sudo()
        cls.team_italy = Team.create({"name": "F1 Italia diretto", "company_id": False})
        cls.team_export = Team.create({"name": "F1 Estero", "company_id": False})
        cls.direction = new_test_user(
            cls.env, login="f1_direction", name="F1 Direzione", groups="base.group_user,cmc_base.group_cmc_direction",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    # ---- helpers ----------------------------------------------------------------------------------------------------

    def _team_invoice(self, team, rows=None, **kwargs):
        """The invoice FV/2026/0412 (100 pcs of P1 at 120.00) of the sales team ``team`` (None = no team), posted."""
        move = self._invoice(rows or [(self.p1, 100.0, 120.0, None, None)], post=False, **kwargs)
        # why sudo: the team is a sales datum, prepared by whoever sells; the posting stays with the accountant
        move.sudo().team_id = team or False
        move.action_post()
        return move

    def _refund(self, invoice, quantity=5.0, day=NOV_DAY, team=None):
        refund = invoice.with_user(self.accountant)._reverse_moves([{"date": day, "invoice_date": day}])
        refund.write({"invoice_line_ids": [Command.update(refund.invoice_line_ids.id, {"quantity": quantity})]})
        if team:
            refund.sudo().team_id = team
        refund.action_post()
        return refund

    def _channel(self, company=None):
        return self.env["cmc.cost.object.type"].sudo().create({"company_id": (company or self.company).id, "object_type": "channel"})

    def _by(self, object_type, user=None, date_from=OCT, date_to=OCT_END, company=None):
        result = self.env["account.analytic.line"].with_user(user or self.analyst)._cmc_revenue_by_object(
            company or self.company, date_from, date_to, object_type,
        )
        return {record: (round(amount, 2), round(quantity, 2)) for record, (amount, quantity) in result.items()}

    def _without_team(self, lines):
        """The revenue lines as they were before ``cmc_sale``: every other dimension, no team."""
        lines.sudo().with_context(cmc_auto_classify=CMC_AUTO, skip_analytic_sync=True).write({"cmc_team_id": False})

    def _run_hook(self):
        name = Manifest.for_addon("cmc_sale").get("post_init_hook")
        self.assertTrue(name, "the manifest names a post_init_hook")
        getattr(cmc_sale, name)(self.env(user=SUPERUSER_ID, su=True))
        self.env.flush_all()
        self.env.invalidate_all()

    def _other(self):
        other = self.setup_other_company(name="F1 other")["company"]
        center = self.env["account.analytic.account"].create({
            "name": "F1 Ricavi altra", "code": "VENF1", "cmc_center_type": "final", "plan_id": self.plan.id, "company_id": other.id,
        })
        self._routing(center=center, company=other)
        return other

    # ---- 1. AC-09: the channel is one of the dimensions of the revenue -----------------------------------------------

    def test_ac09_invoice_carries_every_dimension(self):
        """FS-0108 AC-09: FV/2026/0412 -> 12,000.00, 100 pcs, P1, Valvole, Rossi Spa, Italia diretto, MI, G. Conti."""
        self._routing()
        lines = self._revenue_lines(self._team_invoice(self.team_italy))
        self.assertRecordValues(lines, [{
            "amount": 12000.00, "unit_amount": 100.0, "product_id": self.p1.id, "partner_id": self.rossi.id,
            "cmc_team_id": self.team_italy.id, "cmc_state_id": self.state_mi.id, "cmc_salesperson_id": self.conti.id,
        }])
        self.assertEqual(lines.product_category, self.valves)

    def test_ac09_distributed_and_routed_shares_carry_the_team(self):
        """FS-0108 AC-09: 60 % distributed on COM and 40 % routed to VEN are the same sale: the same channel on both."""
        self._routing()
        invoice = self._team_invoice(self.team_italy, rows=[(self.p1, 100.0, 120.0, [(self.com, 60.0)], None)])
        self.assertRecordValues(self._distributed(invoice), [{"amount": 7200.00, "unit_amount": 60.0, "cmc_team_id": self.team_italy.id}])
        self.assertRecordValues(self._routed(invoice), [{"amount": 4800.00, "unit_amount": 40.0, "cmc_team_id": self.team_italy.id}])

    def test_field_definition(self):
        """Contract F1: a readonly link to the sales team, indexed where it is filled."""
        field = self.env["account.analytic.line"]._fields.get("cmc_team_id")
        self.assertTrue(field, "account.analytic.line.cmc_team_id exists")
        self.assertEqual((field.comodel_name, field.string, field.readonly, field.index), ("crm.team", "Sales Channel", True, "btree_not_null"))

    # ---- 2. AC-10: the credit note, and what a later change does ------------------------------------------------------

    def test_ac10_credit_note_of_november_keeps_the_team_of_the_invoice(self):
        """FS-0108 AC-10: the return of 5 pcs in November is -600.00, -5 pcs, of the channel of the invoice, whatever team the
        credit note itself has; October does not change."""
        self._routing()
        invoice = self._team_invoice(self.team_italy)
        october = self._revenue_lines(invoice).read(["cmc_team_id", *KEPT_FIELDS])
        refund = self._refund(invoice, team=self.team_export)
        self.assertRecordValues(self._revenue_lines(refund), [{
            "amount": -600.00, "unit_amount": -5.0, "date": NOV_DAY, "cmc_team_id": self.team_italy.id,
            "cmc_salesperson_id": self.conti.id, "cmc_state_id": self.state_mi.id,
        }])
        self.assertEqual(self._revenue_lines(invoice).read(["cmc_team_id", *KEPT_FIELDS]), october, "October does not change")

    def test_ac10_team_held_by_the_line_wins_over_the_invoice_of_today(self):
        """FS-0108 AC-10: the invoice moved to another team after its posting: the credit note still reads what the original line
        holds."""
        self._routing()
        invoice = self._team_invoice(self.team_italy)
        invoice.sudo().team_id = self.team_export
        self.assertEqual(self._revenue_lines(self._refund(invoice)).cmc_team_id, self.team_italy)

    def test_ac10_team_held_when_it_is_the_only_dimension(self):
        """The same for a customer without area and an invoice without salesperson: the team alone makes the line one that holds
        its dimensions."""
        self._routing()
        bare = self.env["res.partner"].create({"name": "F1 Senza area", "is_company": True, "country_id": False, "state_id": False})
        move = self._invoice([(self.p1, 100.0, 120.0, None, None)], partner=bare, post=False)
        move.sudo().invoice_user_id = False
        move.sudo().team_id = self.team_italy
        move.action_post()
        line = self._revenue_lines(move)
        self.assertFalse(line.cmc_salesperson_id or line.cmc_state_id or line.cmc_country_id, "precondition: no other dimension")
        move.sudo().team_id = self.team_export
        self.assertEqual(self._revenue_lines(self._refund(move)).cmc_team_id, self.team_italy)

    def test_ac10_credit_note_without_origin_takes_its_own_team(self):
        """FS-0108 §11: no link to the original invoice -> the dimensions of the credit note itself."""
        self._routing()
        refund = self._team_invoice(self.team_export, rows=[(self.p1, 5.0, 120.0, None, None)], move_type="out_refund")
        self.assertRecordValues(self._revenue_lines(refund), [{"amount": -600.00, "cmc_team_id": self.team_export.id}])

    def test_later_change_of_team_changes_nothing(self):
        """Contract F1: the invoice, the customer and the salesperson pass to another team: the posted revenue does not move, not even
        when the reclassification of the open month builds its line again on another revenue center."""
        self._routing()
        invoice = self._team_invoice(self.team_italy)
        self.team_export.sudo().member_ids = [Command.link(self.conti.id)]
        self.rossi.user_id = self.ferri
        invoice.sudo().team_id = self.team_export
        self.assertEqual(self._revenue_lines(invoice).cmc_team_id, self.team_italy)
        self._routing(center=self.ven2)
        self._reclassify(OCT)
        self.assertRecordValues(self._routed(invoice), [{"account_id": self.ven2.id, "amount": 12000.00, "cmc_team_id": self.team_italy.id}])

    def test_i1_closed_month_untouched(self):
        """I1: October closed, the invoice moved to another team, a credit note in November: the October lines are not written."""
        self._routing()
        invoice = self._team_invoice(self.team_italy)
        self._close(OCT, threshold=NO_LIMIT)
        fnames = ["cmc_team_id", "write_date", *KEPT_FIELDS]
        lines = self._revenue_lines(invoice)
        before = lines.read(fnames)
        invoice.sudo().team_id = self.team_export
        self._refund(invoice)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(self._revenue_lines(invoice), lines, "the same lines")
        self.assertEqual(lines.read(fnames), before)

    # ---- 3. deferral entries (Enterprise) ----------------------------------------------------------------------------

    def _deferral(self, invoices):
        if "deferred_original_move_ids" not in self.env["account.move"]._fields:
            self.skipTest("account_accountant not installed")
        entry = self.env["account.move"].sudo().create({
            "move_type": "entry", "date": OCT_DAY, "journal_id": self.company_data["default_journal_misc"].id,
            "deferred_original_move_ids": [Command.set(invoices.ids)],
            "line_ids": [
                Command.create({"name": "F1 risconto", "account_id": self.acc_sales.id, "debit": 0.0, "credit": 500.0}),
                Command.create({"name": "F1 risconto", "account_id": self.acc_liability.id, "debit": 500.0, "credit": 0.0}),
            ],
        })
        entry.action_post()
        lines = self._routed(entry)
        self.assertEqual(lines.mapped("amount"), [500.00], "precondition: the deferral is routed")
        return lines

    def test_deferral_entry_takes_the_team_its_invoices_agree_on(self):
        """Contract F1: a deferral entry has no team of its own: the one of the invoices it defers, as the salesperson."""
        self._routing()
        invoices = self._team_invoice(self.team_italy) | self._team_invoice(self.team_italy)
        self.assertEqual(self._deferral(invoices).cmc_team_id, self.team_italy)

    def test_deferral_entry_of_two_teams_has_none(self):
        """Contract F1: the deferred invoices disagree: no channel is guessed."""
        self._routing()
        invoices = self._team_invoice(self.team_italy) | self._team_invoice(self.team_export)
        self.assertFalse(self._deferral(invoices).cmc_team_id)

    # ---- 4. revenues by channel --------------------------------------------------------------------------------------

    def test_ac09_revenue_by_channel_conserves_the_total(self):
        """FS-0103 AC-11 / FS-0108 AC-13: Italia 12,000.00 (100 pcs), Estero 500.00 (10 pcs), 300.00 without a team under the empty
        record: 12,800.00 as the general ledger, and no analytic account is created for a channel."""
        accounts = self.env["account.analytic.account"].sudo().with_context(active_test=False)
        before = accounts.search_count([])
        self._routing()
        self._team_invoice(self.team_italy)
        self._team_invoice(self.team_export, rows=[(self.p2, 10.0, 50.0, None, None)], partner=self.bianchi)
        self._team_invoice(None, rows=[(self.p2, 6.0, 50.0, None, None)], partner=self.bianchi)
        rows = self._by(self._channel())
        self.assertEqual(rows, {
            self.team_italy: (12000.00, 100.0), self.team_export: (500.00, 10.0), self.env["crm.team"]: (300.00, 6.0),
        })
        totals = self.env["account.move.line"].with_user(self.analyst)._cmc_revenue_totals(self.company, OCT, OCT_END)
        self.assertEqual(round(sum(amount for amount, _quantity in rows.values()), 2), round(totals["gl_total"], 2))
        self.assertEqual(accounts.search_count([]), before)

    def test_ac10_credit_note_nets_on_the_channel(self):
        """FS-0108 AC-10: November reads -600.00 on Italia, October keeps its 12,000.00."""
        self._routing()
        self._refund(self._team_invoice(self.team_italy), team=self.team_export)
        channel = self._channel()
        self.assertEqual(self._by(channel), {self.team_italy: (12000.00, 100.0)})
        self.assertEqual(self._by(channel, date_from=NOV, date_to=NOV_END), {self.team_italy: (-600.00, -5.0)})

    def test_rights_on_the_revenue_by_channel(self):
        """FS-0108 §3: Direction and the Analyst read the channels, without any sales group; a user outside the CdG does not."""
        self._routing()
        self._team_invoice(self.team_italy)
        channel = self._channel()
        for user in (self.direction, self.analyst):
            with self.subTest(user=user.login):
                self.assertEqual(self._by(channel, user=user), {self.team_italy: (12000.00, 100.0)})
        with self.assertRaises(AccessError):
            self._by(channel, user=self.outsider)

    def test_multi_company_isolation(self):
        """FS-0111: a team shared by two companies: Alfa reads its own revenue only, and not the channels of the other company."""
        other = self._other()
        self._routing()
        self._team_invoice(self.team_italy)
        self._team_invoice(
            self.team_italy, rows=[(self.p1, 1.0, 999.0, None, None)], company=other, user=self.env.user, salesperson=self.env.user,
        )
        self.assertEqual(self._by(self._channel()), {self.team_italy: (12000.00, 100.0)})
        with self.assertRaises(AccessError):
            self._by(self._channel(company=other), company=other)

    # ---- 5. the lines that already exist (post_init_hook) -------------------------------------------------------------

    def test_hook_fills_existing_lines_closed_months_included(self):
        """Contract F1 / DL-220: the installation gives their team to the revenue lines of before, in a closed month and in every
        company; the credit note takes the team of its invoice; nothing else changes."""
        other = self._other()
        self._routing()
        invoice = self._team_invoice(self.team_italy, rows=[(self.p1, 100.0, 120.0, [(self.com, 60.0)], None)])
        plain = self._team_invoice(None)
        foreign = self._team_invoice(
            self.team_export, rows=[(self.p1, 1.0, 999.0, None, None)], company=other, user=self.env.user, salesperson=self.env.user,
        )
        self._close(OCT, threshold=NO_LIMIT)
        refund = self._refund(invoice, team=self.team_export)
        lines = self._revenue_lines(invoice | plain | refund) | foreign.sudo().line_ids.analytic_line_ids
        self._without_team(lines)
        before = lines.read(KEPT_FIELDS)
        self._run_hook()
        self.assertEqual(self._revenue_lines(invoice).mapped("cmc_team_id"), self.team_italy)
        self.assertEqual(len(self._revenue_lines(invoice)), 2, "distributed and routed")
        self.assertTrue(all(line.cmc_team_id for line in self._revenue_lines(invoice)))
        self.assertEqual(self._revenue_lines(refund).cmc_team_id, self.team_italy)
        self.assertEqual(foreign.sudo().line_ids.analytic_line_ids.cmc_team_id, self.team_export)
        self.assertFalse(self._revenue_lines(plain).cmc_team_id, "an invoice without a team stays without")
        self.assertEqual(lines.read(KEPT_FIELDS), before, "amounts, dates, quantities and origin do not change")

    def test_hook_second_run_writes_nothing(self):
        """Contract F1: idempotent, lines without a team included."""
        self._routing()
        lines = self._revenue_lines(self._team_invoice(self.team_italy) | self._team_invoice(None))
        self._without_team(lines)
        self._run_hook()
        self.env.cr.execute("UPDATE account_analytic_line SET write_date = '2000-01-01' WHERE id IN %s", [tuple(lines.ids)])
        self.env.invalidate_all()
        self._run_hook()
        self.assertEqual({line.write_date.year for line in lines}, {2000})

    # ---- 6. the view «Revenues and quantities» ------------------------------------------------------------------------

    def test_view_column_search_and_group_by(self):
        """Contract F1: the Analyst has the channel as a column, a search field and a group by."""
        action = self.env.ref("cmc_account.action_cmc_revenue_lines").sudo()
        views = self.env["account.analytic.line"].with_user(self.analyst).get_views(
            [(action.view_id.id, "list"), (action.search_view_id.id, "search")],
        )["views"]
        self.assertTrue(etree.fromstring(views["list"]["arch"]).xpath("//field[@name='cmc_team_id']"), "column")
        search = etree.fromstring(views["search"]["arch"])
        self.assertTrue(search.xpath("//field[@name='cmc_team_id']"), "search field")
        self.assertTrue([node for node in search.xpath("//filter[@context]") if "cmc_team_id" in node.get("context")], "group by")

    def test_group_by_channel_as_the_analyst(self):
        """The group by of the view works for the Analyst, who has no sales group."""
        self._routing()
        invoices = self._team_invoice(self.team_italy) | self._team_invoice(self.team_export, rows=[(self.p2, 10.0, 50.0, None, None)])
        rows = self.env["account.analytic.line"].with_user(self.analyst)._read_group(
            [("id", "in", self._revenue_lines(invoices).ids)], ["cmc_team_id"], ["amount:sum"],
        )
        self.assertEqual({team.id: round(amount, 2) for team, amount in rows}, {self.team_italy.id: 12000.00, self.team_export.id: 500.00})

    # ---- 7. query counts (unbounded: invoice lines, history of the database) -------------------------------------------

    def _many(self, invoices, lines):
        for index in range(invoices):
            self._team_invoice(
                self.team_italy if index % 2 else self.team_export,
                rows=[(self.p1 if line % 2 else self.p2, 1.0 + line, 10.0 + index, [(self.com, 50.0)] if line % 3 == 0 else None, None)
                      for line in range(lines)],
            )

    def test_query_count_reader_and_hook_constant(self):
        """Invariant of Lot F: the revenue by channel and the fill of the past cost the same for 4 or 64 invoice lines."""
        self._routing()
        channel = self._channel()
        Line = self.env["account.analytic.line"].sudo()

        def measure():
            reader = self._count_queries(lambda: self._by(channel))
            self._without_team(Line.search([("cmc_team_id", "in", (self.team_italy | self.team_export).ids)]))
            return reader, self._count_queries(self._run_hook)

        self._many(2, 2)
        measure()  # warm the caches
        small = measure()
        self._many(10, 6)
        large = measure()
        self.assertGreaterEqual(Line.search_count([("cmc_team_id", "in", (self.team_italy | self.team_export).ids)]), 64)
        for name, low, high in zip(("reader", "hook"), small, large, strict=True):
            self.assertLessEqual(high, low + 3, f"{name} grows with the lines: {low} -> {high}")

    def test_query_count_posting_independent_of_lines(self):
        """Invariant of Lot F: the team adds no query per invoice line: what the routed revenue lines with their team add to a
        posting is the same for 1 and for 30 lines."""

        def post(lines):
            move = self._invoice([(self.p1, 1.0, 10.0 + line, None, None) for line in range(lines)], post=False)
            move.sudo().team_id = self.team_italy
            return self._count_queries(move.action_post)

        self._routing(on=False)
        post(1)
        off_1, off_30 = post(1), post(30)
        self._routing()
        post(1)
        on_1, on_30 = post(1), post(30)
        self.assertEqual(self.env["account.analytic.line"].sudo().search_count([("cmc_team_id", "=", self.team_italy.id)]), 32)
        self.assertLessEqual(on_30 - off_30, (on_1 - off_1) + 3)
