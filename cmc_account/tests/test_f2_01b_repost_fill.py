"""DL-066 «le righe del motore non sono manuali» (ronin RN-014), DL-067 «un solo riempimento di cmc_month» (RN-015) and
DL-068 «la forzatura rifiuta ogni voce datata in un mese chiuso» (RN-016).

CONTRACT (docs/decisioni.md DL-066, DL-067, DL-068)
- DL-066: the engine creates its lines (rule, distribution, employees) under the ``CMC_AUTO`` sentinel; no
  ``cmc.manual.classification`` record is born for them and they are not ``cmc_classified_manually``. Resetting to
  draft and posting again a document after the close of its month works again for the accountant. Forcings stay
  manual classifications.
- DL-067: one function fills ``cmc_month``: ``account.move.line._cmc_fill_home_months()`` (model method), called by
  the ``post_init_hook`` of cmc_account and by the migration 19.0.1.10.0. Rule: the month of the first trace (analytic
  lines or queue item) when it is later than the month of the date (a late line); else the month of the date, even
  when it is closed. A line without traces is never moved: the fill does not change the photograph of a closed month.
- DL-068: the forcing wizard refuses an item dated in a closed month, positive or negative, with the message of the
  plain line. The check holds also when the wizard is opened from a journal item without an item: the item is derived
  from the line. A negative item stays refused (DL-063).

Numbers (ronin probe 4, 21/12): R-030 on 63.10 to AMM, bill of 15/11 for 1,000.00 -> the rule line is marked
manual and has a manual record; October and November closed: the repost is refused with «The period of November 2026
is closed». The migration moves the traceless lines of closed October (interest 1,000.00 excluded «financial»,
revenue 700.00 unmapped) to November: October reads gl 0.00 and loses the completeness row. The late line of 28/10
(item on 01/11, November closed with a high threshold) is forced by the Analyst: accepted, no suite line, the
November item stays.
"""

import importlib.util
import os
from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.modules.module import get_manifest, get_module_path
from odoo.tests.common import tagged

import odoo.addons.cmc_account as cmc_account_module

from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, OCT_END, F201bCommon

DEC_DAY = date(2026, 12, 10)
DEC_END = date(2026, 12, 31)
CLOSED_NOV = r"The period of November 2026 is closed for version Actual"
VOLUME = 5  # lines per month in the small fixture of the query budget; the large one has 5x as many


def _rounded(totals):
    """The totals of the classification rounded to the cent."""
    return {
        key: ({k: round(v, 2) for k, v in value.items()} if isinstance(value, dict) else round(value or 0.0, 2))
        for key, value in totals.items()
    }


@tagged("post_install", "-at_install")
class TestF201bRepostFill(F201bCommon):
    """DL-066 repost after the close; DL-067 the single fill of the home month; DL-068 forcing of a frozen item."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _totals(self, month_from, month_to):
        return self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, month_from, month_to)

    def _completeness(self, month_from, month_to):
        return self.env["account.move.line"].with_user(self.controller)._cmc_completeness(self.company, month_from, month_to)

    def _items(self, bill):
        return sorted((item.date.replace(day=1), round(item.amount, 2)) for item in self._queue(bill))

    def _manual(self, moves, **domain):
        Manual = self.env["cmc.manual.classification"].sudo().with_context(active_test=False)
        return Manual.search([("move_line_id", "in", moves.sudo().line_ids.ids), *((key, "=", value) for key, value in domain.items())])

    def _revenue_invoice(self, amount, day):
        revenue = self.company_data["default_account_revenue"]
        invoice = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "out_invoice", "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "invoice_line_ids": [Command.create({
                "name": "F2B revenue", "quantity": 1.0, "price_unit": amount, "account_id": revenue.id,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        return invoice

    def _empty_home_months(self, lines):
        """The state of a database before the fill: `cmc_month` empty on posted lines (SQL, the guard is the ORM's)."""
        self.env.flush_all()
        self.env.cr.execute("UPDATE account_move_line SET cmc_month = NULL WHERE id IN %s", [tuple(lines.ids)])
        self.env.invalidate_all()
        self.assertEqual(set(lines.mapped("cmc_month")), {False}, "precondition: the home month is empty")

    def _fill(self):
        self.env["account.move.line"]._cmc_fill_home_months()
        self.env.invalidate_all()

    def _run_migration(self):
        path = os.path.join(get_module_path("cmc_account"), "migrations", "19.0.1.10.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("cmc_account_migration_19_0_1_10_0", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env.cr, "19.0.1.9.0")
        self.env.invalidate_all()

    def _rule_bill_closed(self):
        """RN-014: R-030 on 63.10 to AMM, bill of 15/11 for 1,000.00 classified by the rule; October and November closed."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        self.assertFalse(self._queue(bill), "precondition: the rule classifies the whole line")
        self._close(OCT, threshold=0)
        self._close(NOV, threshold=0)
        return bill

    def _october_traceless(self):
        """RN-015 (a): October with traceless lines only (interest excluded «financial», revenue unmapped), closed."""
        self._map(self.acc_interest, reason="financial")
        bill = self._bill(self.acc_interest, 1000.00, day=OCT_DAY)
        invoice = self._revenue_invoice(700.00, OCT_DAY)
        self.assertFalse(self._analytic(bill, self.acc_interest) or self._queue(bill), "precondition: no trace on the interest")
        self._close(OCT, threshold=10 ** 9)
        lines = self._gl_lines(bill, self.acc_interest) | self._gl_lines(invoice, self.company_data["default_account_revenue"])
        self.assertEqual(set(lines.mapped("cmc_month")), {OCT}, "precondition: both live in October")
        return lines

    def _late_line_with_trace(self):
        """RN-015 (b): October closed, bill of 28/10 on 63.10 (mapped, no rule): item on 01/11; November closed too."""
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: the trace of the late line is in November")
        self._close(NOV, threshold=10 ** 9)
        return self._gl_lines(bill, self.acc_consulting)

    def _late_line_in_closed_november(self):
        """RN-016: late line of 28/10 (home November) with its item in November; November closed with a high threshold;
        R-030 added afterwards (it reclassifies nothing in the closed month)."""
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        self.assertEqual(self._gl_lines(bill, self.acc_consulting).cmc_month, NOV, "precondition: late line")
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: the item waits in November")
        self._close(NOV, threshold=10 ** 9)
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        return bill

    # ---- DL-066 / RN-014: the engine lines are not manual ----------------------------------------------

    def test_dl066_rule_lines_have_no_manual_record(self):
        # DL-066 / RN-014: the line written by R-030 is the engine's: no manual record, not marked manual
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        suite = self._suite(bill, self.acc_consulting)
        self.assertTrue(suite, "precondition: R-030 wrote a suite line")
        self.assertEqual(set(suite.mapped("cmc_origin")), {"rule"})
        self.assertEqual(set(suite.mapped("cmc_classified_manually")), {False}, "an engine line is not a manual one")
        self.assertFalse(self._manual(bill), "no cmc.manual.classification is born for an engine line")

    def test_dl066_repost_same_date_after_close_by_accountant(self):
        # DL-066 / RN-014: the accountant resets the bill of 15/11 and posts it again, same date, with October and
        # November closed: it is posted; November is a photograph, December is in balance (today: refused, «The
        # period of November 2026 is closed»)
        bill = self._rule_bill_closed()
        november_before = _rounded(self._totals(NOV, NOV_END))
        bill.with_user(self.accountant).button_draft()
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closed November is a photograph")
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual(december["difference"], 0.00, "December in balance")
        self.assertEqual(december["queue"], 0.00, "the rule classifies the line again")
        self.assertFalse(self._manual(bill), "the repost creates no manual record either")

    def test_dl066_repost_redated_to_december_after_close_by_accountant(self):
        # DL-066 / RN-014: the same bill reset and posted again dated 10/12: posted; November unchanged, December in
        # balance (today: refused, «The period of November 2026 is closed»)
        bill = self._rule_bill_closed()
        november_before = _rounded(self._totals(NOV, NOV_END))
        bill.with_user(self.accountant).button_draft()
        # the sequence number of November is cleared, as the accountant does to move a draft to another month
        bill.with_user(self.accountant).write({"name": "/", "invoice_date": DEC_DAY, "date": DEC_DAY})
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closed November is a photograph")
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual(december["difference"], 0.00, "December in balance")
        self.assertEqual(december["queue"], 0.00, "the rule classifies the line again")

    def test_dl066_repost_of_a_forced_line_after_close_by_accountant(self):
        # DL-066 + DL-058: a forcing stays a manual classification, but it is not written again by the repost: the
        # bill of 15/11 forced by the Analyst to SG in open November, then October and November closed; the accountant
        # resets and posts it again: posted, the photograph of November does not move, the forced line is born again
        # in the first open month and December is in balance (today: refused, «The period of November 2026 is closed»)
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        item = self._queue(bill)
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: no rule, the line waits in November")
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "item_id": item.id, "destination_id": self.sg.id, "reason": "Consulenza dei servizi generali",
        }).action_apply()
        forcing = self._manual(bill, forced_destination=True, active=True)
        self.assertEqual(len(forcing), 1, "precondition: the forcing is a manual classification")
        self._close(OCT, threshold=0)
        self._close(NOV, threshold=0)
        november_before = _rounded(self._totals(NOV, NOV_END))
        bill.with_user(self.accountant).button_draft()
        bill.with_user(self.accountant).action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(_rounded(self._totals(NOV, NOV_END)), november_before, "closed November is a photograph")
        december = _rounded(self._totals(DEC, DEC_END))
        self.assertEqual(december["difference"], 0.00, "December in balance")
        self.assertEqual(december["queue"], 0.00, "the forcing still covers the line")
        self.assertTrue(forcing.exists() and forcing.active, "the forcing survives the repost")
        reborn = self._suite(bill, self.acc_consulting).filtered(lambda line: line.date >= DEC and line.amount < 0)
        self.assertEqual(reborn.account_id, self.sg, "the forced line is born again in December on SG")

    # ---- DL-067 / RN-015: one fill of the home month ------------------------------------------------------

    def test_dl067_fill_keeps_traceless_lines_of_closed_october(self):
        # DL-067 (a) / RN-015: the traceless lines of closed October (interest excluded, revenue unmapped) are never
        # moved: they stay in October (today the migration moves them to November)
        lines = self._october_traceless()
        self._empty_home_months(lines)
        self._fill()
        self.assertEqual(set(lines.mapped("cmc_month")), {OCT})

    def test_dl067_fill_keeps_october_totals_and_completeness(self):
        # DL-067 (a) / RN-015: the fill does not change the photograph of October: totals as before, and completeness
        # still shows the unmapped revenue account (today: October gl 0.00, completeness empty)
        lines = self._october_traceless()
        october_before = _rounded(self._totals(OCT, OCT_END))
        self.assertEqual(october_before["excluded"], {"financial": 1000.00}, "precondition")
        self._empty_home_months(lines)
        self._fill()
        self.assertEqual(_rounded(self._totals(OCT, OCT_END)), october_before)
        revenue = self.company_data["default_account_revenue"]
        rows = [row for row in self._completeness(OCT, OCT_END) if row["account_id"] == revenue.id]
        self.assertEqual([(row["status"], round(row["amount"], 2)) for row in rows], [("unmapped", 700.00)])

    def test_dl067_fill_late_line_goes_to_the_month_of_its_trace(self):
        # DL-067 (b) / RN-015: the late line of 28/10 has its first trace on 01/11, later than its date: November,
        # even if November is closed now
        line = self._late_line_with_trace()
        self._empty_home_months(line)
        self._fill()
        self.assertEqual(line.cmc_month, NOV)

    def test_dl067_fill_without_closed_months_is_the_month_of_the_date(self):
        # DL-067 (c) / DL-065: a company with nothing closed: the month of the date, cost and revenue; the balance sheet
        # lines stay empty
        bill = self._bill(self.acc_consulting, 1000.00, day=NOV_DAY)
        invoice = self._revenue_invoice(700.00, OCT_DAY)
        cost = self._gl_lines(bill, self.acc_consulting)
        revenue = self._gl_lines(invoice, self.company_data["default_account_revenue"])
        balance_sheet = self._gl_lines(bill | invoice) - cost - revenue
        self.assertFalse(self.company.sudo().cmc_closed_period_count, "precondition: nothing closed")
        self._empty_home_months(cost | revenue)
        self._fill()
        self.assertEqual((cost.cmc_month, revenue.cmc_month), (NOV, OCT))
        self.assertEqual(set(balance_sheet.mapped("cmc_month")), {False}, "no home month on the balance sheet")

    def test_dl067_post_init_hook_calls_the_fill(self):
        # DL-067: the post_init_hook of cmc_account is declared in the manifest and fills the posted lines with the same
        # rule: traceless October lines stay in October, the late line goes to November
        self.assertEqual(get_manifest("cmc_account").get("post_init_hook"), "post_init_hook")
        self.assertTrue(hasattr(cmc_account_module, "post_init_hook"), "the hook is exported by the package")
        october = self._october_traceless()
        bill = self._bill(self.acc_consulting, 1000.00, day=OCT_28)
        late = self._gl_lines(bill, self.acc_consulting)
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "precondition: late line traced in November")
        self._empty_home_months(october | late)
        cmc_account_module.post_init_hook(self.env)
        self.env.invalidate_all()
        self.assertEqual(set(october.mapped("cmc_month")), {OCT})
        self.assertEqual(late.cmc_month, NOV)

    def test_dl067_migration_uses_the_same_rule(self):
        # DL-067 / RN-015: the migration 19.0.1.10.0 fills with the same rule: the traceless October lines stay in
        # October, October keeps its totals (today: moved to November, October gl 0.00)
        lines = self._october_traceless()
        october_before = _rounded(self._totals(OCT, OCT_END))
        self._empty_home_months(lines)
        self._run_migration()
        self.assertEqual(set(lines.mapped("cmc_month")), {OCT})
        self.assertEqual(_rounded(self._totals(OCT, OCT_END)), october_before)

    def test_dl067_fill_queries_do_not_grow_with_lines(self):
        # DL-067 cost of access: the fill runs on the whole posted ledger at install/upgrade (a table that grows with
        # use): its queries do not grow with the number of lines (set-based, no per-line query)
        self.company.sudo().cmc_unclassified_threshold = 10 ** 9
        self._close(OCT)

        def ledger(count):
            # late lines of October (traced in November) and lines of November, `count` per month
            moves = self._entry([(self.acc_consulting, 10.00, None)] * count, day=OCT_28)
            moves |= self._entry([(self.acc_consulting, 10.00, None)] * count, day=NOV_DAY)
            return self._gl_lines(moves, self.acc_consulting)

        def measure(lines):
            self._empty_home_months(lines)
            with self._capture_queries() as queries:
                self._fill()
            return len(queries)

        small = ledger(VOLUME)
        measure(small)  # warm-up: ormcache of groups, rules and fields
        small_count = measure(small)
        large = small | ledger(VOLUME * 5)
        large_count = measure(large)
        self.assertEqual(set(large.mapped("cmc_month")), {NOV}, "every line filled (late ones by their trace)")
        self.assertEqual(large_count, small_count, "the fill is set-based")

    # ---- DL-068 / RN-016: the forcing refuses a frozen item ------------------------------------------------

    def _force(self, **vals):
        wizard = self.env["cmc.force.classification.wizard"].with_user(self.analyst).create(
            {"destination_id": self.sg.id, "reason": "Consulenza dei servizi generali", **vals}
        )
        return wizard.action_apply()

    def _assert_refused(self, pattern, **vals):
        with self.assertRaises(UserError) as error:
            self._force(**vals)
        self.assertRegex(str(error.exception), pattern)

    def test_dl068_forcing_a_frozen_item_refused(self):
        # DL-068 / RN-016: the item of the late line is dated in closed November: the forcing is refused with the
        # message of the plain line, and no active forcing is created (today: accepted, and it does nothing)
        bill = self._late_line_in_closed_november()
        item = self._queue(bill)
        self._assert_refused(CLOSED_NOV, item_id=item.id)
        self.assertFalse(self._manual(bill, forced_destination=True, active=True), "no active forcing")
        self.assertEqual(self._items(bill), [(NOV, 1000.00)], "the November item is untouched")

    def test_dl068_forcing_from_the_journal_item_refused(self):
        # DL-068 / RN-016: the wizard opened from the journal item, without an item: the item is derived from the line
        # and the forcing is refused the same way
        bill = self._late_line_in_closed_november()
        line = self._gl_lines(bill, self.acc_consulting)
        self._assert_refused(CLOSED_NOV, move_line_id=line.id)
        self.assertFalse(self._manual(bill, forced_destination=True, active=True), "no active forcing")
        self.assertFalse(self._suite(bill), "no forced line on the journal item")

    def test_dl068_forcing_a_negative_item_from_the_journal_item_refused(self):
        # DL-068 + DL-063: DL-058 case 9 (400.00 in closed November, distribution brought to 100%); the wizard opened from
        # the journal item, without an item. DL-090: the line has no open item (the -400.00 mirror is gone, the November
        # item archived), so the forcing is refused and the queue does not change
        self._map(self.acc_other, self.n_ond)
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1000.00, day=OCT_28, distribution=[(self.c101, 60)])
        self._close(NOV, threshold=500.00)
        self._gl_lines(bill, self.acc_other).with_user(self.accountant).write({"analytic_distribution": {str(self.c101.id): 100}})
        # DL-090: no -400.00 item any more; the stale item of November is archived
        self.assertEqual(self._items(bill), [], "precondition: DL-090, no mirror item")  # DL-090
        self.assertEqual(self._archived(bill), [(NOV, 400.00)], "precondition: DL-090, archived")  # DL-090
        # DL-090: the line still lives in closed November and has nothing in the queue: the forcing is refused
        with self.assertRaises(UserError):  # DL-090
            self._force(move_line_id=self._gl_lines(bill, self.acc_other).id)
        self.assertFalse(self._manual(bill, forced_destination=True, active=True), "no active forcing")
        self.assertEqual((self._items(bill), self._archived(bill)), ([], [(NOV, 400.00)]), "the queue is untouched")  # DL-090
