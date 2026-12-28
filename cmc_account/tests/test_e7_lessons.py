"""Lot E7: a closed month never moves and no revenue is lost silently (I1, AD-205), as the Accountant who posts, the Analyst
who checks and the Controller who reclassifies."""

from datetime import date

from odoo import Command
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO

from .e7_common import E7Common
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END

NO_LIMIT = 1e9
DEC_DAY = date(2026, 12, 10)


@tagged("post_install", "-at_install")
class TestE7Lessons(E7Common):
    def _net(self, date_from, date_to):
        totals = self.env["account.move.line"].with_user(self.analyst)._cmc_revenue_totals(self.company, date_from, date_to)
        return round(totals["difference"], 2)

    def _rows(self):
        return self._revenue_rows(self._statement(OCT, OCT_END))

    def _distribute(self, move, percentage):
        move.invoice_line_ids.with_user(self.accountant).write({"analytic_distribution": {str(self.com.id): percentage}})

    def _repost(self, move):
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).action_post()

    def _routed_total(self, date_from, date_to):
        lines = self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("general_account_id", "=", self.acc_sales.id),
            ("account_id", "=", self.ven.id), ("date", ">=", date_from), ("date", "<=", date_to),
        ])
        return round(sum(lines.mapped("amount")), 2)

    def test_closed_routed_distribution_edit_after_switch_off(self):
        self._routing()
        move = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        before = self._rows()
        self._routing(on=False)
        self._distribute(move, 60.0)
        self.assertEqual(self._rows(), before)
        self.assertEqual(self._net(NOV, NOV_END), 0.0, "reversal, distribution and routed rest net out")
        self.assertEqual(self._routed_total(NOV, NOV_END), -7200.00)

    def test_closed_unrouted_distribution_edit_after_switch_on_adds_no_routed_line(self):
        move = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        self._routing()
        self._distribute(move, 100.0)
        self._distribute(move, 60.0)
        self.assertFalse(self._routed_total(OCT, NOV_END), "the closed month was not routed: nothing is routed later")
        self._assert_qc06(self._period(NOV), "passed", rest="-7,200.00")  # DL-220

    def test_repost_of_closed_month_keeps_the_routing(self):
        self._routing()
        routed = self._fv0412()
        self._routing(on=False)
        unrouted = self._invoice([(self.p2, 10.0, 50.0, None, None)])
        self._close(OCT, threshold=NO_LIMIT)
        before = self._rows()
        self._routing(center=self.ven2)
        self._repost(routed)
        self._repost(unrouted)
        self.assertEqual(self._rows(), before)
        self.assertEqual(self._net(NOV, NOV_END), 0.0)
        self.assertFalse(self._analytic(unrouted, self.acc_sales))
        self.assertEqual(self._routed(routed).account_id, self.ven, "the centre it had")
        self._reclassify(NOV)
        self.assertEqual(self._net(NOV, NOV_END), 0.0)
        self.assertFalse(self._analytic(unrouted, self.acc_sales))

    def test_credit_note_of_a_closed_month_invoice(self):
        self._routing()
        invoice = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        before = self._rows()
        refund = invoice.with_user(self.accountant)._reverse_moves([{"date": OCT_DAY, "invoice_date": OCT_DAY}])
        refund.with_user(self.accountant).action_post()
        self.assertRecordValues(self._routed(refund), [{
            "date": NOV, "amount": -12000.00, "unit_amount": -100.0, "cmc_salesperson_id": self.conti.id,
        }])
        # A reads the ledger by date (the credit note is dated in October); G and the control row hold
        self.assertEqual({k: v for k, v in self._rows().items() if k != "A"}, {k: v for k, v in before.items() if k != "A"})
        self.assertEqual(self._net(NOV, NOV_END), 0.0)

    def test_archived_revenue_center_never_blocks_the_accountant(self):
        self._routing()
        self.ven.sudo().active = False
        move = self._fv0412()
        self.assertEqual(move.state, "posted")
        period = self._checks(self._period(OCT))
        self.assertEqual(period.quality_result_ids.filtered(lambda r: r.code == "QC-13").state, "blocking", "not silent")

    def test_accrued_revenue_and_cents_match_the_ledger(self):
        self._routing()
        move = self._invoice([(self.p1, 3.0, 33.337, [(self.com, 33.33), (self.amm, 33.33)], None)], post=False)
        move.invoice_line_ids.with_user(self.accountant).write({
            "cmc_accrual_date_from": date(2026, 10, 1), "cmc_accrual_date_to": date(2026, 12, 31),
        })
        move.with_user(self.accountant).action_post()
        for date_from, date_to in ((OCT, OCT_END), (NOV, NOV_END)):
            self.assertEqual(self._net(date_from, date_to), 0.0)
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")

    def _campaign(self):
        # a new plan adds a column that the rollback removes: the registry must forget it too
        self.addCleanup(self.env.registry.reset_changes)
        plan = self.env["account.analytic.plan"].create({"name": "E7 Campagne"})
        return self.env["account.analytic.account"].create({"name": "E7 Fiera", "plan_id": plan.id, "company_id": self.company.id})

    def test_revenue_tagged_on_another_plan_enters_once(self):
        """DL-219: a campaign tag is a distribution, only the rest is routed; the month closes."""
        self._routing()
        campaign = self._campaign()
        for percentage, routed in ((100.0, 0.0), (40.0, 7200.0)):
            move = self._fv0412(distribution=[(campaign, percentage)])
            self.assertEqual(round(sum(self._routed(move).mapped("amount")), 2), routed)
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")

    def test_revenue_distributed_twice_is_listed_by_qc06(self):
        """100 % on a center and 100 % on a campaign, on two rows: the user counted it twice, QC-06 says so."""
        self._routing()
        move = self._fv0412(distribution=[(self.com, 100.0), (self._campaign(), 100.0)])
        self.assertFalse(self._routed(move))
        result = self._qc06(self._checks(self._period(OCT)))
        self.assertEqual((result.state, round(result.amount, 2)), ("blocking", -12000.00))
        gaps = self.env["account.move.line"].sudo()._cmc_revenue_gaps(self.company, OCT, OCT_END)
        self.assertEqual(list(gaps), list(self._gl_lines(move, self.acc_sales).sudo()))

    def test_opposite_gaps_do_not_cancel_out(self):
        """DL-220: one invoice not routed and one distributed twice, same amount: both are listed and the month stays blocked."""
        missing = self._fv0412()
        self._routing()
        doubled = self._fv0412(distribution=[(self.com, 100.0), (self._campaign(), 100.0)])
        result = self._qc06(self._checks(self._period(OCT)))
        self.assertEqual((result.state, round(result.amount, 2)), ("blocking", 24000.00))
        gaps = self.env["account.move.line"].sudo()._cmc_revenue_gaps(self.company, OCT, OCT_END)
        self.assertEqual({item.move_id for item in gaps}, {missing.sudo(), doubled.sudo()})

    def test_classification_off_at_posting_is_fixed_by_reclassification(self):
        self._routing()
        self.company.sudo().cmc_classify_on_post = False
        move = self._fv0412()
        self.assertFalse(self._routed(move))
        period = self._checks(self._period(OCT))
        self.assertEqual(self._qc06(period).state, "blocking")
        self._reclassify(OCT)
        self.assertEqual(round(sum(self._routed(move).mapped("amount")), 2), 12000.00)
        self.assertEqual(self._qc06(self._checks(period)).state, "passed")


    # ---- DL-220: the case table of QC-06 (FV 12,000, October closed without routing, then switched on) ------------------

    def _assert_qc06(self, period, state, amount=0.0, rest=None, listed=None):
        result = self._qc06(self._checks(period))
        self.assertEqual((result.state, round(result.amount, 2)), (state, amount))
        message = result.message or ""
        if rest:
            self.assertIn("do not come from the entries of this month (closed months, or lines without a journal item) and are not compared", message)
            self.assertIn(rest, message.replace("\N{ZERO WIDTH NO-BREAK SPACE}", ""))
        else:
            self.assertNotIn("closed months", message)
        lines = self.env["account.move.line"].sudo()
        if result.res_model:
            lines = lines.search(safe_eval(result.domain))
        self.assertEqual(lines, listed.sudo() if listed else lines.browse())

    def _closed_unrouted(self):
        move = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        self._routing()
        return move

    def test_dl220_cancelled_invoice(self):
        move = self._closed_unrouted()
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).button_cancel()
        self._assert_qc06(self._period(NOV), "passed", rest="12,000.00")
        self._assert_qc06(self._period(DEC), "passed")

    def test_dl220_invoice_reposted_with_another_amount(self):
        move = self._closed_unrouted()
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).invoice_line_ids.price_unit = 130.0
        move.with_user(self.accountant).action_post()
        self._assert_qc06(self._period(NOV), "passed", rest="1,000.00")
        self._assert_qc06(self._period(DEC), "passed")

    def test_dl220_invoice_moved_to_december_is_decided_again(self):
        move = self._closed_unrouted()
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).write({"invoice_date": DEC_DAY, "date": DEC_DAY})
        move.with_user(self.accountant).action_post()
        self.assertEqual(round(sum(self._routed(move).mapped("amount")), 2), 12000.00)
        self._assert_qc06(self._period(NOV), "passed", rest="12,000.00")
        self._assert_qc06(self._period(DEC), "passed")

    def test_dl220_distribution_on_the_confirmed_invoice(self):
        move = self._closed_unrouted()
        self._distribute(move, 60.0)
        self._assert_qc06(self._period(NOV), "passed", rest="7,200.00")
        self._assert_qc06(self._period(DEC), "passed")

    def test_dl220_november_invoice_not_routed(self):
        self._close(OCT, threshold=NO_LIMIT)
        move = self._fv0412(day=NOV_DAY)
        self._routing()
        self._assert_qc06(self._period(NOV), "blocking", 12000.0, listed=self._gl_lines(move, self.acc_sales))
        self._assert_qc06(self._period(DEC), "passed")

    def test_dl220_revenue_distributed_twice_in_november(self):
        self._close(OCT, threshold=NO_LIMIT)
        self._routing()
        move = self._fv0412(distribution=[(self.com, 100.0), (self._campaign(), 100.0)], day=NOV_DAY)
        self._assert_qc06(self._period(NOV), "blocking", -12000.0, listed=self._gl_lines(move, self.acc_sales))
        self._assert_qc06(self._period(DEC), "passed")

    # ---- RN-120: a line the engine added, rewritten by the core from the analytic lines --------------------------------

    def _edit_and_reclassify(self, period, move, line, vals):
        line.write(vals)
        self.env.flush_all()
        self._reclassify(OCT)
        self.assertEqual(round(sum(self._revenue_lines(move).mapped("amount")), 2), 12000.00)
        self.assertEqual(self._qc06(self._checks(period)).state, "passed")

    def test_rn120_routed_line_moved_by_hand(self):
        self._routing()
        move = self._fv0412()
        self._edit_and_reclassify(self._period(OCT), move, self._routed(move), {self.plan._column_name(): self.com.id})
        self.assertEqual(self._revenue_lines(move).account_id, self.com)

    def test_rn120_distributed_sibling_of_a_routed_line_edited(self):
        self._routing()
        period = self._period(OCT)
        for target in (self.com, self.ven):
            move = self._fv0412(distribution=[(target, 40.0)])
            line = self._distributed(move)
            self._edit_and_reclassify(period, move, line, {"amount": 2400.0})
            move.with_user(self.accountant).button_draft()
            move.with_user(self.accountant).button_cancel()

    def _edit_cost(self, move):
        line = self._suite(move)
        line.write({self.plan._column_name(): self.amm.id})
        self.env.flush_all()
        self._reclassify(OCT)
        self.assertEqual(round(sum(self._analytic(move).mapped("amount")), 2), -100.00)
        self.assertEqual(self._analytic(move).account_id, self.amm)

    def test_rn120_cost_line_of_a_rule_moved_by_hand(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._bill(self.acc_consulting, 100.0)
        self.assertEqual(self._suite(move).cmc_origin, "rule")
        self._edit_cost(move)

    def test_rn120_cost_line_of_a_forcing_moved_by_hand(self):
        move = self._bill(self.acc_consulting, 100.0)
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "move_line_id": self._gl_lines(move, self.acc_consulting).id, "destination_id": self.com.id, "reason": "E7",
        }).action_apply()
        self.assertEqual(self._suite(move).cmc_origin, "forced")
        self._edit_cost(move)

    # ---- RN-121: entries that are no invoice, lines distributed before E7 ----------------------------------------------

    def test_rn121_manual_entry_and_its_reversal_have_no_quantity(self):
        self._routing()
        entry = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "entry", "date": OCT_DAY, "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [
                Command.create({"account_id": self.acc_sales.id, "product_id": self.p1.id, "credit": 500.0}),
                Command.create({"account_id": self.acc_liability.id, "debit": 500.0}),
            ],
        })
        entry.action_post()
        reversal = entry._reverse_moves([{"date": OCT_DAY}])
        reversal.action_post()
        lines = self._routed(entry | reversal)
        self.assertRecordValues(lines.sorted("amount"), [{"amount": -500.0, "unit_amount": 0.0}, {"amount": 500.0, "unit_amount": 0.0}])

    def test_rn121_deferral_entry_takes_the_salesperson_of_its_invoice(self):
        if "deferred_original_move_ids" not in self.env["account.move"]._fields:
            self.skipTest("account_accountant not installed")
        invoice = self._fv0412()
        entry = self.env["account.move"].sudo().create({
            "move_type": "entry", "date": OCT_DAY, "journal_id": self.company_data["default_journal_misc"].id,
            "deferred_original_move_ids": [Command.set(invoice.ids)],
        })
        self.assertEqual(entry._cmc_revenue_salesperson(), self.conti)

    def test_rn121_fill_of_the_lines_distributed_before_e7(self):
        invoice = self._fv0412(distribution=[(self.com, 60.0), (self.amm, 40.0)])
        refund = invoice.with_user(self.accountant)._reverse_moves([{"date": OCT_DAY, "invoice_date": OCT_DAY}])
        refund.with_user(self.accountant).action_post()
        lines = self._revenue_lines(invoice | refund)
        # as they were before E7: no dimensions, the whole quantity on every line
        lines.with_context(cmc_auto_classify=CMC_AUTO).write(
            {"cmc_salesperson_id": False, "cmc_state_id": False, "cmc_country_id": False, "unit_amount": 100.0},
        )
        self._close(OCT, threshold=NO_LIMIT)
        kept = lines.read(["amount", "date", "cmc_origin"])
        Line = self.env["account.move.line"]
        Line._cmc_fill_revenue_dims()
        self.assertEqual(lines.read(["amount", "date", "cmc_origin"]), kept)
        self.assertEqual(lines.cmc_salesperson_id, self.conti)
        self.assertEqual((lines.cmc_state_id, lines.cmc_country_id), (self.state_mi, self.italy))
        self.assertEqual(sorted(lines.mapped("unit_amount")), [-60.0, -40.0, 40.0, 60.0])
        self.env.flush_all()
        self.env.cr.execute("UPDATE account_analytic_line SET write_date = '2000-01-01' WHERE id IN %s", [tuple(lines.ids)])
        self.env.invalidate_all()
        Line._cmc_fill_revenue_dims()
        self.env.flush_all()
        self.assertEqual({line.write_date.year for line in lines}, {2000}, "a second run writes nothing")
