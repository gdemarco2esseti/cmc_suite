"""Lot E8, lessons of E5-E7 applied to the figurative costs: closed months never move, guards on the settings and on the
natures, the close of a company without settings, the readers that build their own domain."""

from datetime import date

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged
from odoo.tools import mute_logger

from .e8_common import NO_LIMIT, OCT_LAST, RELOCATION_LOCK, RENT, E8Common
from .f2_01b_common import CLOSED_OCT, NOV, NOV_DAY, OCT, OCT_DAY


@tagged("post_install", "-at_install")
class TestE8Lessons(E8Common):
    def _close_october(self):
        # why sudo: company configuration, not the subject of the test
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period = self._period_of(OCT)
        period.with_user(self.controller).action_close()
        return period

    def test_close_without_settings_posts_nothing(self):
        period = self._close_october()
        self.assertEqual((period.state, self._qc14(period).state), ("closed", "not_applicable"))
        self.assertFalse(self._figurative_lines())

    def test_closed_month_survives_archive_and_change_of_the_setting(self):
        rent = self._rent()
        self._close_october()
        posted = self._figurative_lines()
        rent.with_user(self.controller).write({"center_id": self.amm.id, "monthly_rent": 9.0})
        rent.with_user(self.controller).active = False
        self.assertEqual(self._figurative_lines(), posted)
        self.assertEqual((posted.account_id, self._cost(posted)), (self.mag, RENT))

    def test_reopened_month_is_computed_again_at_the_next_close(self):
        rent = self._rent()
        period = self._close_october()
        period.with_user(self.controller).action_reopen("E8 rettifica")
        rent.with_user(self.controller).monthly_rent = 3000.0
        period.with_user(self.controller).action_close()
        self.assertEqual(self._cost(self._figurative_lines()), 3000.0)

    def test_late_equity_entry_does_not_move_a_closed_month(self):
        self._equity_entry(500000.0)
        self._interest(equity_source="balance", equity_amount=0.0)
        self._close_october()
        before = self._cost(self._figurative_lines())
        self._equity_entry(100000.0, day=date(2025, 12, 31))
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            self._generate()
        self.assertEqual(self._cost(self._figurative_lines()), before)

    def test_setting_with_lines_keeps_its_company_and_cannot_be_deleted(self):
        rent = self._rent()
        self._generate()
        with self.assertRaisesRegex(UserError, "cannot be deleted: set its end date or archive it"), self.env.cr.savepoint():
            rent.with_user(self.controller).unlink()
        other = self.setup_other_company(name="E8 lessons other")["company"]
        with self.assertRaisesRegex(UserError, "keeps its company"), self.env.cr.savepoint():
            rent.sudo().company_id = other
        unused = self._rent()
        unused.with_user(self.controller).unlink()
        self.assertFalse(unused.exists())

    def test_nature_kind_cannot_move_the_figures(self):
        rent = self._rent()
        with self.assertRaisesRegex(ValidationError, "must be a figurative nature"), self.env.cr.savepoint():
            rent.element_id.with_user(self.controller).cmc_kind = "real"
        self._october_costs()
        self._close_october()
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            self.n_per.with_user(self.controller).cmc_kind = "figurative"

    def test_hand_reset_of_a_generated_line_is_refused(self):
        self._rent()
        self._generate()
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK), self.env.cr.savepoint():
            self._figurative_lines().with_user(self.analyst).action_cmc_restore_auto_classification()

    def test_hand_figurative_line_out_of_report_and_drilldown(self):
        """A figurative line typed by hand (as before the upgrade) leaves the cost report and its drill-down, like a generated one."""
        self._october_costs()
        hand = self.env["account.analytic.line"].create({
            "name": "E8 a mano", "account_id": self.mag.id, "amount": -100.0, "date": OCT_DAY, "company_id": self.company.id,
            "cmc_cost_element_id": self.n_fig_rent.id, "cmc_behavior": "fixed",
        })
        self.env.flush_all()
        rows = self.env["cmc.center.cost.report"].sudo()._read_group(
            Domain("rollup_center_id", "=", self.mag.id) & Domain("date", "=", OCT), [], ["cost:sum"])
        self.assertEqual(rows[0][0], 10000.0)
        drill = self.mag.action_cmc_drilldown(OCT, OCT_LAST)
        self.assertNotIn(hand, self.env["account.analytic.line"].search(drill["domain"]))

    def test_version_period_refused(self):
        version = self.env["cmc.plan.version"].create({
            "name": "E8 budget", "version_type": "budget", "company_id": self.company.id,
            "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31),
        })
        period = self.env["cmc.control.period"].create({"company_id": self.company.id, "version_id": version.id, "date": OCT})
        with self.assertRaisesRegex(UserError, "computed in the Actual only"), self.env.cr.savepoint():
            period.with_user(self.analyst).action_cmc_generate_figurative()

    def test_reader_without_natures_gets_the_same_base(self):
        """A reader of the analytic lines with no CdG group (no access to the natures) reads the base without errors."""
        self._october_costs()
        self._rent()
        self._generate()
        reader = new_test_user(
            self.env, login="e8_analytic", name="E8 Analitica", groups="base.group_user,analytic.group_analytic_accounting",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        Line = self.env["account.analytic.line"].with_user(reader)
        self.assertFalse(self.env["cmc.cost.element"].with_user(reader).has_access("read"))
        domain = Domain(Line._cmc_cost_base_domain()) & Domain("account_id", "=", self.mag.id)
        ((amount,),) = self.env["account.analytic.line"].sudo()._read_group(domain, [], ["amount:sum"])
        self.assertEqual(amount, -10000.0)
        Line.search_count(Domain(Line._cmc_cost_base_domain()))

    # ---- DL-222: no figurative nature on a cost of the general ledger ----------------------------------------------------

    NOT_ON_LEDGER = "A figurative nature cannot classify a cost of the general ledger"

    def _ledger_line(self):
        self._bill(self.acc_consulting, 2000.00, distribution=[(self.amm, 100.0)])
        return self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("general_account_id", "=", self.acc_consulting.id),
        ])

    def _rule(self):
        return self.env["cmc.classification.rule"].create({
            "name": "E8 regola", "company_id": self.company.id, "general_account_id": self.acc_consulting.id, "cmc_behavior": "variable",
        })

    def _old_figurative(self, record, fname="cmc_cost_element_id"):
        """As stored before DL-222: written under the ORM."""
        record.flush_recordset()
        self.env.cr.execute(f"UPDATE {record._table} SET {fname} = %s WHERE id IN %s", (self.n_fig_rent.id, tuple(record.ids)))
        record.invalidate_recordset([fname])

    def test_dl222_rule_refuses_a_figurative_nature(self):
        rule = self._rule()
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            rule.cmc_cost_element_id = self.n_fig_rent

    def test_dl222_analytic_line_refuses_a_figurative_nature(self):
        line = self._ledger_line().with_user(self.controller)
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            line.cmc_cost_element_id = self.n_fig_rent
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            self.env["account.analytic.line"].with_user(self.controller).create({
                "name": "E8 con conto", "account_id": self.amm.id, "amount": -1.0, "date": OCT_DAY, "company_id": self.company.id,
                "general_account_id": self.acc_consulting.id, "cmc_cost_element_id": self.n_fig_rent.id,
            })

    def test_dl222_manual_and_forced_classification_refuse_it(self):
        line = self._ledger_line()
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            self.env["cmc.manual.classification"].with_user(self.analyst).create({
                "move_line_id": line.move_line_id.id, "center_id": self.mag.id, "cmc_cost_element_id": self.n_fig_rent.id,
            })
        wizard = self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "move_line_id": line.move_line_id.id, "destination_id": self.mag.id, "element_id": self.n_fig_rent.id, "reason": "E8",
        })
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            wizard.action_apply()

    def test_dl222_old_records_keep_working_and_never_stop_a_posting(self):
        rule = self._rule()
        self._old_figurative(rule)
        line = self._ledger_line()
        self.assertEqual((line.cmc_cost_element_id, line.cmc_behavior), (self.n_con, "variable"), "the rule applies, not its nature")
        self._old_figurative(line)
        line.with_user(self.controller).write({"cmc_behavior": "fixed", "cmc_cost_element_id": self.n_fig_rent.id})
        self.assertEqual((line.cmc_behavior, line.cmc_cost_element_id), ("fixed", self.n_fig_rent))
        move = line.move_line_id.move_id
        move.button_draft()
        move.action_post()
        again = self.env["account.analytic.line"].sudo().search([("move_line_id.move_id", "=", move.id)])
        self.assertEqual(again.cmc_cost_element_id, self.n_con, "the old forcing is restored without its figurative nature")

    def test_dl222_nature_used_by_the_ledger_cannot_become_figurative(self):
        self._ledger_line()
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            self.n_con.with_user(self.controller).cmc_kind = "figurative"

    def test_dl222_one_owner_compensation_per_person_and_period(self):
        first = self._compensation(date_to=date(2026, 9, 15))
        with self.assertRaisesRegex(ValidationError, "already has an owner compensation in the same period"), self.env.cr.savepoint():
            self._compensation(date_from=date(2026, 9, 16))
        later = self._compensation(date_from=OCT)
        with self.assertRaisesRegex(ValidationError, "already has an owner compensation"), self.env.cr.savepoint():
            first.with_user(self.controller).date_to = NOV
        self._compensation(partner_id=self.neri.id)
        later.with_user(self.controller).active = False
        self.assertTrue(self._compensation(date_from=OCT, compensation_account_ids=[Command.set(self.acc_admin_comp.ids)]))

    # ---- DL-223: the nature is protected ---------------------------------------------------------------------------------

    NOT_POSTED = "A figurative nature cannot be used for the costs the system posts"

    def test_dl223_nature_with_lines_cannot_be_deleted(self):
        self._october_costs()
        with self.assertRaisesRegex(UserError, "A nature with analytic lines cannot be deleted: archive it"), self.env.cr.savepoint():
            self.n_ond.with_user(self.controller).unlink()

    def test_dl223_allocation_refuses_a_figurative_nature(self):
        driver = self.env.ref("cmc_base.cmc_driver_headcount")
        with self.assertRaisesRegex(ValidationError, self.NOT_POSTED), self.env.cr.savepoint():
            self.env["cmc.allocation"].create({
                "name": "E8", "company_id": self.company.id, "source_account_id": self.sg.id, "driver_id": driver.id,
                "amount": 1.0, "element_id": self.n_fig_rent.id,
            })

    def test_dl223_open_month_keeps_the_kind_of_a_nature_on_the_ledger_only(self):
        self._october_costs()
        self.n_per.with_user(self.controller).cmc_kind = "figurative"  # hand-made lines, no account and no source
        self._ledger_line()
        with self.assertRaisesRegex(ValidationError, self.NOT_ON_LEDGER), self.env.cr.savepoint():
            self.n_con.with_user(self.controller).cmc_kind = "figurative"

    # ---- DL-223: registered compensation by control month -------------------------------------------------------------

    def test_dl223_late_compensation_counts_in_its_control_month(self):
        self._compensation()
        self._close_october()
        self._compensation_entry(2000.0, self.martini)
        self._generate(NOV)
        total = self._cost(self._figurative_lines(OCT)) + self._cost(self._figurative_lines(NOV)) + 2000.0
        self.assertEqual(total, 12000.0)

    def test_dl223_accrued_compensation_counts_by_quota(self):
        self._compensation()
        move = self.env["account.move"].create({
            "move_type": "entry", "date": date(2026, 1, 15), "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [
                Command.create({
                    "name": "E8 annuo", "account_id": self.acc_admin_comp.id, "partner_id": self.martini.id, "debit": 24000.0,
                    "cmc_accrual_date_from": date(2026, 1, 1), "cmc_accrual_date_to": date(2026, 12, 31),
                }),
                Command.create({"name": "E8 contropartita", "account_id": self.acc_liability.id, "credit": 24000.0}),
            ],
        })
        move.action_post()
        figurative = []
        for month in range(1, 13):
            self._generate(date(2026, month, 1))
            figurative.append(self._cost(self._figurative_lines(date(2026, month, 1))))
        self.assertEqual(figurative, [4000.0] * 12)
        self.assertEqual(sum(figurative) + 24000.0, 72000.0)

    def test_dl223_two_owners_of_one_company_are_not_summed(self):
        company = self.env["res.partner"].create({"name": "E8 Studio", "is_company": True})
        first, second = self.env["res.partner"].create([{"name": name, "parent_id": company.id} for name in ("E8 Uno", "E8 Due")])
        settings = self._compensation(partner_id=first.id) | self._compensation(partner_id=second.id)
        self._compensation_entry(2000.0, first)
        self._compensation_entry(1000.0, second)
        self._generate()
        lines = self._figurative_lines()
        self.assertEqual([self._cost(lines.filtered(lambda line: line.cmc_figurative_setting_id == s)) for s in settings], [4000.0, 5000.0])

    def test_dl223_compensation_without_a_person_warns(self):
        self._compensation()
        self._compensation_entry(2000.0, self.env["res.partner"])
        result = self._generate()
        self.assertEqual(self._cost(result["lines"]), 6000.0)
        self.assertEqual(result["warnings"], ["Registered compensation without a person on the chosen accounts (2,000.00): it is not deducted"])

    def test_dl223_compensation_on_the_company_of_the_person_warns(self):
        company = self.env["res.partner"].create({"name": "E8 Studio", "is_company": True})
        person = self.env["res.partner"].create({"name": "E8 Uno", "parent_id": company.id})
        self._compensation(partner_id=person.id)
        self._compensation_entry(2000.0, company)
        result = self._generate()
        self.assertEqual(self._cost(result["lines"]), 6000.0)
        self.assertEqual(result["warnings"], ["Compensation registered on E8 Studio and not on E8 Uno (2,000.00): it is not deducted"])

    # ---- DL-223: equity as in the balance sheet -----------------------------------------------------------------------

    def _interest_on_balances(self, *profits, closed=False):
        """Capital 500,000.00 and the results of 2025 booked on a revenue account; `closed`: moved to the reserves."""
        self._equity_entry(500000.0)
        revenue = self.company_data["default_account_revenue"]
        for profit in profits:
            self._entry([(revenue, -profit, None)], day=date(2025, 6, 30))
            if closed:
                self._entry([(revenue, profit, None), (self.acc_reserves, -profit, None)], day=date(2025, 12, 31))
        self._interest(equity_source="balance", equity_amount=0.0)
        return self._generate()

    def test_dl223_unclosed_prior_profit_is_equity(self):
        self.assertEqual(self._cost(self._interest_on_balances(100000.0)["lines"]), 2000.0)

    def test_dl223_prior_year_closed_by_an_entry_counts_once(self):
        self.assertEqual(self._cost(self._interest_on_balances(100000.0, closed=True)["lines"]), 2000.0)

    def test_dl223_prior_loss_makes_the_equity_negative(self):
        result = self._interest_on_balances(-600000.0)
        self.assertEqual((self._cost(result["lines"]), result["warnings"]), (0.0, ["The reference equity is negative: no figurative interest"]))

    def test_dl223_zero_equity_warns_and_the_warning_stays_on_the_period(self):
        self._interest(equity_source="balance", equity_amount=0.0)
        self.assertEqual(self._generate()["warnings"], ["The reference equity is zero: no figurative interest"])
        self.assertIn("The reference equity is zero", self._close_october().check_summary)

    # ---- DL-223: doubles ----------------------------------------------------------------------------------------------

    def test_dl223_two_interest_settings_warn(self):
        self._interest()
        self._interest()
        result = self._generate()
        self.assertEqual(len(result["lines"]), 2)
        self.assertIn("Two or more figurative interest settings", result["warnings"][0])

    def test_dl223_second_line_of_a_month_is_refused_by_the_database(self):
        rent = self._rent()
        self._generate()
        line = self._figurative_lines()
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.env.cr.execute(
                "INSERT INTO account_analytic_line (name, date, company_id, amount, cmc_figurative_setting_id)"
                " VALUES ('E8', %s, %s, 0, %s)", (line.date, line.company_id.id, rent.id))

    # ---- RN-130: what is taken off = the real cost the month shows ------------------------------------------------------

    def _paid(self, amount, day, accrual=None, move_type="entry"):
        """Compensation of Martini on 64.20, distributed on AMM; `accrual`: (from, to); a negative amount is a credit note."""
        line = {
            "name": "E8 compenso", "account_id": self.acc_admin_comp.id, "partner_id": self.martini.id,
            "debit": max(amount, 0.0), "credit": max(-amount, 0.0), "analytic_distribution": {str(self.amm.id): 100.0},
        }
        if accrual:
            line.update(cmc_accrual_date_from=accrual[0], cmc_accrual_date_to=accrual[1])
        move = self.env["account.move"].create({
            "move_type": move_type, "date": day, "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [
                Command.create(line),
                Command.create({"name": "E8 contropartita", "account_id": self.acc_liability.id, "debit": line["credit"], "credit": line["debit"]}),
            ],
        })
        move.action_post()
        return move

    def _november(self, october=None, november=True, after=None):
        """October (2,000.00 unless `october`) booked and closed, November's own 2,000.00 if asked, then `after`:
        (real cost of November on 64.20, figurative compensation of November)."""
        self._map(self.acc_admin_comp, self.n_per)
        self._compensation()
        move = october() if october else self._paid(2000.0, OCT_DAY)
        self._close_october()
        if november:
            self._paid(2000.0, NOV_DAY)
        if after:
            after(move)
        self._generate(NOV)
        real = self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("general_account_id", "=", self.acc_admin_comp.id),
            ("date", ">=", NOV), ("date", "<=", date(2026, 11, 30)),
        ])
        return self._cost(real), self._cost(self._figurative_lines(NOV))

    @staticmethod
    def _repost(move, amount=None):
        move.button_draft()
        if amount:
            debit, credit = move.line_ids.sorted("debit", reverse=True)
            move.write({"line_ids": [Command.update(debit.id, {"debit": amount}), Command.update(credit.id, {"credit": amount})]})
        move.action_post()

    def test_rn130_reposted_the_same(self):
        self.assertEqual(self._november(after=self._repost), (2000.0, 4000.0))

    def test_rn130_reposted_for_another_amount(self):
        self.assertEqual(self._november(after=lambda move: self._repost(move, 3000.0)), (3000.0, 3000.0))

    def test_rn130_reset_and_left_in_draft(self):
        self.assertEqual(self._november(after=lambda move: move.button_draft()), (0.0, 6000.0))

    def test_rn130_posted_late(self):
        self.assertEqual(self._november(after=lambda move: self._paid(2000.0, OCT_DAY)), (4000.0, 2000.0))

    def test_rn130_accrued_and_reposted(self):
        quarter = (OCT, date(2026, 12, 31))
        self.assertEqual(
            self._november(october=lambda: self._paid(6000.0, OCT_DAY, accrual=quarter), november=False, after=self._repost),
            (2000.0, 4000.0),
        )

    def test_rn130_credit_note_of_october_dated_november(self):
        self.assertEqual(self._november(after=lambda move: self._paid(-2000.0, NOV_DAY)), (0.0, 6000.0))

    def test_credit_note_making_the_month_negative(self):
        """The month shows a negative real cost: the figurative brings the total back to the market value."""
        self._compensation()
        self._paid(-2000.0, OCT_DAY)
        self._generate()
        self.assertEqual(self._cost(self._figurative_lines()), 8000.0)

    def test_fiscal_year_starting_in_july(self):
        self.company.sudo().write({"fiscalyear_last_month": "6", "fiscalyear_last_day": 30})
        self._equity_entry(500000.0)
        revenue = self.company_data["default_account_revenue"]
        self._entry([(revenue, -100000.0, None)], day=date(2026, 3, 31))  # the year before: equity
        self._entry([(revenue, -300000.0, None)], day=date(2026, 8, 31))  # the current year: not yet
        self._interest(equity_source="balance", equity_amount=0.0)
        self.assertEqual(self._cost(self._generate()["lines"]), 2000.0)

    def test_rn133_compensation_accounts_are_cost_accounts(self):
        message = "The accounts of the registered compensation must be cost accounts"
        with self.assertRaisesRegex(ValidationError, message), self.env.cr.savepoint():
            self._compensation(compensation_account_ids=[Command.set(self.acc_liability.ids)])

    def test_rn138_figurative_center_is_a_cost_center(self):
        generic = self.env["account.analytic.account"].create({"name": "E8 generic", "plan_id": self.plan.id, "company_id": self.company.id})
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must be a cost center"):
            self._interest(center_id=generic.id)
        self._interest()
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must stay a cost center"):
            self.amm.write({"cmc_center_type": False, "cmc_is_period": False})

    def test_rn139_archived_figurative_setting_keeps_its_center(self):
        setting = self._interest()
        setting.active = False
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must stay a cost center"):
            self.amm.write({"cmc_center_type": False, "cmc_is_period": False})
