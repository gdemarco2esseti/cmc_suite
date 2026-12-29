"""Lot E7, DL-221: only what a person decided is in the distribution of a journal item; one test per row of its case table,
plus RN-123 (what covers a revenue) and RN-124 (the quantities the fill must not touch)."""

from datetime import date

from odoo import Command
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO

from .e7_common import E7Common
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END

NO_LIMIT = 1e9
DEC_DAY = date(2026, 12, 10)


@tagged("post_install", "-at_install")
class TestE7HandEdits(E7Common):
    def _column(self):
        return self.plan._column_name()

    def _cost(self, amount=1200.0, distribution=None, accrued=False):
        move = self._bill(self.acc_consulting, amount, distribution=distribution, post=False)
        if accrued:
            move.invoice_line_ids.with_user(self.accountant).write({
                "cmc_accrual_date_from": date(2026, 10, 1), "cmc_accrual_date_to": date(2027, 9, 30),
            })
        move.with_user(self.accountant).action_post()
        return move

    def _distribution(self, move, account=None):
        item = self._gl_lines(move, account or self.acc_consulting)
        item.invalidate_recordset(["analytic_distribution"])
        return item.analytic_distribution or {}

    def _total(self, move, account=None):
        return round(sum(self._analytic(move, account or self.acc_consulting).mapped("amount")), 2)

    def _by_origin(self, move, account=None):
        totals = {}
        for line in self._analytic(move, account or self.acc_consulting):
            key = (line.cmc_origin, line[self._column()].id)
            totals[key] = round(totals.get(key, 0.0) + line.amount, 2)
        return totals

    def _preview(self, month=OCT_END, date_from=OCT):
        return self.env["account.move.line"]._cmc_reclassify_diff(self.company, date_from, month)

    def _quota(self, move, month):
        return self._suite(move).filtered(lambda line: (line.date.year, line.date.month) == (month.year, month.month))

    def _force(self, move, destination):
        item = self._gl_lines(move, self.acc_consulting)
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "move_line_id": item.id, "destination_id": destination.id, "reason": "E7",
        }).action_apply()
        return self.env["cmc.manual.classification"].search([("move_line_id", "=", item.id), ("forced_destination", "=", True)])

    # ---- the case table of DL-221 ---------------------------------------------------------------------------------------

    def test_dl221_one_quota_of_a_rule_moved(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(accrued=True)
        self.assertEqual(len(self._suite(move)), 12)
        self._quota(move, NOV).write({self._column(): self.amm.id})
        self.assertEqual(self._distribution(move), {str(self.amm.id): 8.33})
        expected = {("distribution", self.amm.id): -100.0, ("rule", self.com.id): -1100.0}
        self.assertEqual(self._by_origin(move), expected)
        self.assertEqual(self._preview(), [], "8.33 % of 1,200 is 99.96: the residual is the ledger minus the line that exists")
        self._reclassify(OCT)
        self.assertEqual(self._by_origin(move), expected)
        # a rebuild of the engine lines: 1,100 left to the rule
        self._rule("R-E7B", self.amm, account=self.acc_consulting, sequence=10)
        self._reclassify(OCT)
        self.assertEqual(self._total(move), -1200.0)
        self.assertEqual(self._by_origin(move), {("distribution", self.amm.id): -100.0, ("rule", self.amm.id): -1100.0})

    def test_dl221_distribution_and_rule_on_the_same_center(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        same = self._cost(100.0, distribution=[(self.com, 40.0)])
        self._suite(same).write({"amount": -60.0})
        self.assertEqual(self._distribution(same), {str(self.com.id): 100.0}, "the two are added up by key")
        other = self._cost(100.0, distribution=[(self.com, 40.0)])
        self._analytic(other).filtered(lambda line: line.cmc_origin == "distribution").write({"amount": -30.0})
        self.assertEqual(self._distribution(other), {str(self.com.id): 30.0}, "the line of the rule stays of the engine")
        self.assertEqual(self._suite(other).cmc_origin, "rule")
        self._reclassify(OCT)
        self.assertEqual((self._total(same), self._total(other)), (-100.0, -100.0))

    def test_dl221_distribution_edited_beside_a_forcing(self):
        move = self._cost(100.0, distribution=[(self.amm, 40.0)])
        forcing = self._force(move, self.com)
        self._analytic(move).filtered(lambda line: line.cmc_origin == "distribution").write({"amount": -40.0})
        self.assertEqual(self._suite(move).cmc_origin, "forced")
        self.assertEqual(self._distribution(move), {str(self.amm.id): 40.0})
        self._reclassify(OCT)
        self.assertEqual(self._by_origin(move), {("distribution", self.amm.id): -40.0, ("forced", self.com.id): -60.0})
        forcing.with_user(self.analyst).action_cancel()
        self.assertEqual(self._by_origin(move), {("distribution", self.amm.id): -40.0})
        self.assertEqual(round(sum(self._queue(move).mapped("amount")), 2), 60.0)

    def test_dl221_revenue_in_three_equal_lines(self):
        self._routing()
        move = self._fv0412()
        line = self._routed(move)
        line.write({"amount": 4000.0})
        for center in (self.com, self.amm):
            line.copy({self._column(): center.id, "amount": 4000.0, "general_account_id": self.acc_sales.id})
        self.assertEqual(set(self._distribution(move, self.acc_sales).values()), {33.33})
        self.assertEqual(self._preview(), [])
        self._reclassify(OCT)
        self.assertFalse(self._routed(move), "nothing is routed")
        self.assertEqual(self._total(move, self.acc_sales), 12000.0)
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")

    def test_dl221_routed_line_moved(self):
        self._routing()
        move = self._fv0412()
        self._routed(move).write({self._column(): self.com.id})
        self.assertEqual(self._distribution(move, self.acc_sales), {str(self.com.id): 100.0})
        self._reclassify(OCT)
        self.assertEqual(self._by_origin(move, self.acc_sales), {("distribution", self.com.id): 12000.0})

    def test_dl221_november_quota_edited_with_october_closed_then_reopened(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(accrued=True)
        october = self._close(OCT, threshold=NO_LIMIT)
        self._quota(move, NOV).with_user(self.accountant).write({self._column(): self.amm.id})
        self.assertEqual(self._quota(move, OCT).cmc_origin, "rule")
        self.assertEqual(self._total(move), -1200.0)
        october.with_user(self.controller).action_reopen("E7 correzione")
        self.assertEqual(self._preview(), [])
        self._reclassify(OCT)
        self.assertEqual(self._quota(move, OCT).mapped("cmc_origin"), ["rule"])
        self.assertEqual(self._total(move), -1200.0)

    def test_dl221_engine_line_deleted(self):
        self._routing()
        self._rule("R-E7", self.com, account=self.acc_consulting)
        cost = self._cost(100.0, distribution=[(self.amm, 40.0)])
        sale = self._fv0412(distribution=[(self.com, 40.0)])
        self._suite(cost).unlink()
        self._routed(sale).unlink()
        self.assertEqual(self._distribution(cost), {str(self.amm.id): 40.0})
        self.assertEqual(self._distribution(sale, self.acc_sales), {str(self.com.id): 40.0})
        self._reclassify(OCT)
        self.assertEqual(self._total(cost), -100.0)
        self.assertEqual(self._total(sale, self.acc_sales), 12000.0)

    # ---- who edits, what stays as it is ----------------------------------------------------------------------------------

    def _edit_as(self, user):
        # the line is of who posted the bill: the timesheet checks of the suite refuse the lines of others
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._bill(self.acc_consulting, 100.0, user=user)
        self._suite(move).with_user(user).write({self._column(): self.amm.id})
        self.assertEqual(self._by_origin(move), {("distribution", self.amm.id): -100.0})
        self.assertEqual(self._distribution(move), {str(self.amm.id): 100.0})

    def test_dl221_edit_of_an_ordinary_analytic_user(self):
        user = new_test_user(
            self.env, login="e7_analytic", groups="base.group_user,analytic.group_analytic_accounting,account.group_account_invoice",
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)],
        )
        self._edit_as(user)

    def test_dl221_edit_of_the_accountant(self):
        self._edit_as(self.accountant)

    def test_dl221_preview_empty_on_untouched_items(self):
        self._routing()
        self._rule("R-E7", self.com, account=self.acc_consulting)
        for amount, shares in ((100.05, (33.33, 33.33)), (0.05, (50.0,)), (1200.0, (33.33, 33.33, 33.33)), (100.0, (8.33,))):
            distribution = list(zip((self.com, self.amm, self.ven), shares))
            self._cost(amount, distribution=distribution)
            self._cost(amount, distribution=distribution, accrued=True)
            self._invoice([(None, 1.0, amount, distribution, None)])
        self.assertEqual(self._preview(), [])

    # ---- RN-126: a cost left without any destination ----------------------------------------------------------------------

    def _campaign(self):
        # a new plan adds a column that the rollback removes: the registry must forget it too
        self.addCleanup(self.env.registry.reset_changes)
        plan = self.env["account.analytic.plan"].create({"name": "E7 Campagne"})
        return self.env["account.analytic.account"].create({"name": "E7 Fiera", "plan_id": plan.id, "company_id": self.company.id})

    def test_rn126_cost_left_on_a_campaign_only(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(100.0)
        campaign = self._campaign()
        self._suite(move).write({self._column(): False, campaign.plan_id._column_name(): campaign.id})
        self.assertEqual(self._suite(move).cmc_origin, "rule", "still of the engine")
        self._reclassify(OCT)
        self.assertEqual(self._total(move), -100.0)
        self.assertEqual(self._by_origin(move), {("rule", self.com.id): -100.0})

    def test_rn126_campaign_added_beside_the_center(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(100.0)
        campaign = self._campaign()
        line = self._suite(move)
        line.write({campaign.plan_id._column_name(): campaign.id})
        self.assertEqual(line.cmc_origin, "distribution")
        self._reclassify(OCT)
        self.assertEqual(self._total(move), -100.0)

    # ---- RN-125: a quota split in Analytic Items --------------------------------------------------------------------------

    def _split(self, line):
        line.with_user(self.accountant).write({"analytic_distribution": {str(self.com.id): 60.0, str(self.amm.id): 40.0}})

    def test_rn125_revenue_quota_split(self):
        self._routing()
        # the line is of the salesperson: the timesheet checks of the suite refuse the lines of others
        move = self._invoice([(self.p1, 100.0, 120.0, None, None)], salesperson=self.accountant, post=False)
        move.invoice_line_ids.with_user(self.accountant).write({
            "cmc_accrual_date_from": date(2026, 10, 1), "cmc_accrual_date_to": date(2027, 9, 30),
        })
        move.with_user(self.accountant).action_post()
        quota = self._routed(move).filtered(lambda line: (line.date.year, line.date.month) == (2026, 11))
        reference = quota.cmc_reference_date
        self._split(quota)
        pieces = self._distributed(move)
        self.assertRecordValues(pieces.sorted("amount"), [
            {"amount": 400.0, "cmc_reference_date": reference, "cmc_origin": "distribution"},
            {"amount": 600.0, "cmc_reference_date": reference, "cmc_origin": "distribution"},
        ])
        for month in (OCT, NOV):
            self.assertEqual(self._qc06(self._checks(self._period(month))).state, "passed")
        self.assertFalse(quota.copy().cmc_reference_date, "an ordinary duplicate does not take it")

    def test_rn125_cost_quota_split(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(accrued=True)
        Line = self.env["account.move.line"].with_user(self.analyst)
        deferred = Line._cmc_classification_totals(self.company, OCT, OCT_END)["deferred"]
        self._split(self._quota(move, NOV))
        self.assertEqual(self._total(move), -1200.0)
        self.assertEqual(Line._cmc_classification_totals(self.company, OCT, OCT_END)["deferred"], deferred)
        result = self._checks(self._period(OCT)).quality_result_ids.filtered(lambda r: r.code == "QC-01")
        self.assertEqual(result.state, "passed")

    # ---- what happens to the distribution afterwards ----------------------------------------------------------------------

    def test_dl221_repost_after_a_hand_edit(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(accrued=True)
        self._quota(move, NOV).write({self._column(): self.amm.id})
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).action_post()
        self.assertEqual(self._total(move), -1200.0)

    def test_dl221_distributed_line_deleted(self):
        self._rule("R-E7", self.com, account=self.acc_consulting)
        move = self._cost(100.0, distribution=[(self.amm, 40.0)])
        self._analytic(move).filtered(lambda line: line.cmc_origin == "distribution").unlink()
        self._reclassify(OCT)
        self.assertEqual(self._by_origin(move), {("rule", self.com.id): -100.0})

    # ---- RN-123 / RN-124 ------------------------------------------------------------------------------------------------

    def test_rn123_routed_line_dated_in_another_month(self):
        self._routing()
        move = self._fv0412(day=NOV_DAY)
        self._routed(move).write({"date": DEC_DAY})
        result = self._qc06(self._checks(self._period(NOV)))
        self.assertEqual((result.state, round(result.amount, 2)), ("blocking", 12000.0))
        gaps = self.env["account.move.line"].sudo()._cmc_revenue_gaps(self.company, NOV, NOV_END)
        self.assertEqual([item.move_id for item in gaps], [move.sudo()])

    def test_rn123_frozen_unrouted_invoice_covered_twice(self):
        move = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        self._routing()
        # a new plan adds a column that the rollback removes: the registry must forget it too
        self.addCleanup(self.env.registry.reset_changes)
        plan = self.env["account.analytic.plan"].create({"name": "E7 Campagne"})
        campaign = self.env["account.analytic.account"].create({"name": "E7 Fiera", "plan_id": plan.id, "company_id": self.company.id})
        move.with_user(self.accountant).button_draft()
        move.with_user(self.accountant).invoice_line_ids.analytic_distribution = {str(self.com.id): 100.0, str(campaign.id): 100.0}
        move.with_user(self.accountant).action_post()
        result = self._qc06(self._checks(self._period(NOV)))
        self.assertEqual((result.state, round(result.amount, 2)), ("blocking", -12000.0))
        self.assertFalse(self._routed(move))

    def test_rn124_fill_keeps_the_quantities_of_an_entry(self):
        self._routing()
        entry = self.env["account.move"].with_user(self.accountant).create({
            "move_type": "entry", "date": OCT_DAY, "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [
                Command.create({"account_id": self.acc_sales.id, "product_id": self.p1.id, "credit": 500.0}),
                Command.create({"account_id": self.acc_liability.id, "debit": 500.0}),
            ],
        })
        entry.action_post()
        lines = self._routed(entry)
        lines.with_context(cmc_auto_classify=CMC_AUTO, skip_analytic_sync=True).write(
            {"cmc_salesperson_id": False, "cmc_state_id": False, "cmc_country_id": False, "unit_amount": 7.0},
        )
        self.env["account.move.line"]._cmc_fill_revenue_dims(batch=1)
        self.assertEqual(lines.unit_amount, 7.0)
