"""Lot E8: the figurative cost generator (FS-0109 AC-01…AC-06, AC-10, AC-11, §5.1, §7.2, §11; AD-207).

Contract: docs/plans/2026-12-21-lotto-E8-contract.md §1-§3.
- ``cmc.figurative.setting`` (cmc_account): one figurative cost of a company (interest / rent / owner compensation), its
  nature (figurative), centre, validity, parameters. Controller writes, Analyst reads, outsider refused.
- ``cmc.figurative.setting._cmc_generate(company, month)`` -> ``{"lines", "warnings"}``: one analytic line per setting valid
  in the month, dated on the last day of the month, ``amount`` = -cost, no general account, linked by
  ``cmc_figurative_setting_id``. A rerun replaces the lines of the month; closed months are refused.
- ``cmc.control.period.action_cmc_generate_figurative()``: the Analyst's button, returns a notification with the warnings.
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .e8_common import (
    COMPENSATION,
    FIGURATIVE,
    INTEREST,
    NO_LIMIT,
    OCT_LAST,
    RATE_NOTE,
    RELOCATION_LOCK,
    RENT,
    E8Common,
)
from .f2_01b_common import CLOSED_OCT, NOV, OCT, OCT_DAY

RATE_MISSING = r"Indicate the annual rate of the figurative interest"
NOTE_MISSING = r"Indicate where the annual rate of the figurative interest comes from"
NOT_FIGURATIVE = r"The nature of a figurative cost must be a figurative nature"
OVER_MARKET = "The registered compensation (7,000.00) exceeds the market value (6,000.00): no figurative compensation"
NEGATIVE_EQUITY = "The reference equity is negative: no figurative interest"
OWNED_WARNING = (
    "The property belongs to the company: its depreciation and costs are already in the general ledger. Indicate the "
    "natures/assets to neutralize in the economic-technical configuration, or the figurative rent will count them twice"
)


@tagged("post_install", "-at_install")
class TestE8FigurativeGenerator(E8Common):
    # ---- 1. the October story (FS-0109 §7.1, §8.2) ----------------------------------------------------------------------

    def test_ac01_interest_on_own_capital(self):
        """FS-0109 AC-01: equity 500,000.00, rate 4.00 %, centre AMM -> AMM receives 1,666.67 of «interest on own capital»."""
        setting = self._interest()
        self._generate_as_analyst()
        self.assertRecordValues(self._figurative_lines(), [{
            "account_id": self.amm.id, "cmc_cost_element_id": self.n_fig_int.id, "amount": -INTEREST, "date": OCT_LAST,
            "general_account_id": False, "cmc_figurative_setting_id": setting.id, "company_id": self.company.id,
            "cmc_is_relocation": False,
        }])

    def test_ac02_figurative_rent(self):
        """FS-0109 AC-02: the owner's warehouse at 2,500.00 a month -> MAG receives 2,500.00 of «figurative rent»."""
        self._rent()
        self._generate_as_analyst()
        self.assertRecordValues(self._figurative_lines(), [{
            "account_id": self.mag.id, "cmc_cost_element_id": self.n_fig_rent.id, "amount": -RENT,
        }])

    def test_ac03_owner_compensation_nothing_registered(self):
        """FS-0109 AC-03: market 6,000.00, nothing on 64.20 in October -> AMM receives 6,000.00 of owner compensation."""
        self._compensation()
        self._generate_as_analyst()
        self.assertRecordValues(self._figurative_lines(), [{
            "account_id": self.amm.id, "cmc_cost_element_id": self.n_fig_comp.id, "amount": -COMPENSATION,
        }])

    def test_ac04_owner_compensation_net_of_registered(self):
        """FS-0109 AC-04: 2,000.00 registered on 64.20 for the owner -> 4,000.00; another director's 1,000.00 does not count."""
        self._compensation()
        self._compensation_entry(2000.00, self.martini)
        self._compensation_entry(1000.00, self.neri)
        self._generate_as_analyst()
        self.assertEqual(self._cost(self._figurative_lines()), 4000.00)

    def test_ac04_registered_outside_the_month_ignored(self):
        """FS-0109 §11 «compenso registrato … nel mese»: a September compensation does not reduce October's figurative one."""
        self._compensation()
        self._compensation_entry(2000.00, self.martini, day=OCT_DAY.replace(month=9))
        self._generate_as_analyst()
        self.assertEqual(self._cost(self._figurative_lines()), COMPENSATION)

    def test_ac05_registered_above_market_gives_zero_and_warns(self):
        """FS-0109 AC-05: 7,000.00 registered > 6,000.00 market -> figurative compensation 0.00 and the warning of the spec."""
        self._compensation()
        self._compensation_entry(7000.00, self.martini)
        action = self._generate_as_analyst()
        lines = self._figurative_lines()
        self.assertEqual(len(lines), 1, "the computation leaves its trace, a line of 0.00 (QC-14 sees it computed)")
        self.assertEqual(self._cost(lines), 0.00)
        self.assertIn(OVER_MARKET, action["params"]["message"], "the Analyst reads the warning")
        self.assertIn(OVER_MARKET, self._generate()["warnings"])

    def test_ac06_missing_rate_blocks_the_computation(self):
        """FS-0109 AC-06: interest active without rate -> «Indicate the annual rate of the figurative interest», nothing written."""
        self._interest(rate=0.0, rate_note=False)
        self._rent()
        with self.assertRaisesRegex(UserError, RATE_MISSING), self.env.cr.savepoint():
            self._generate_as_analyst()
        self.assertFalse(self._figurative_lines(), "a blocked computation writes no line, not even the valid ones")

    def test_section_8_2_october_total(self):
        """FS-0109 §7.1 step 4 / §8.2: AMM 1,666.67 + MAG 2,500.00 + AMM 6,000.00 = 10,166.67."""
        self._october_settings()
        self._generate_as_analyst()
        lines = self._figurative_lines()
        self.assertEqual(self._cost(lines), FIGURATIVE)
        # by id: recordsets order as sets (subset), so sorting on them leaves the list as it came
        self.assertEqual(
            sorted((line.account_id.id, round(-line.amount, 2)) for line in lines),
            sorted([(self.amm.id, INTEREST), (self.mag.id, RENT), (self.amm.id, COMPENSATION)]),
        )

    # ---- 2. equity: manual or from the balances -----------------------------------------------------------------------

    def test_equity_from_the_balance_at_fiscal_year_start(self):
        """FS-0109 §5.1 «Saldo dei conti di patrimonio netto a inizio esercizio»: 400,000 + 100,000 at 31/12/2025 -> 1,666.67;
        a capital increase of March 2026 is not at the start of the year."""
        self._equity_entry(400000.00, reserves=100000.00)
        self._equity_entry(100000.00, day=OCT_DAY.replace(month=3))
        self._interest(equity_source="balance", equity_amount=0.0)
        self._generate_as_analyst()
        self.assertEqual(self._cost(self._figurative_lines()), INTEREST)

    def test_manual_equity_ignores_the_balances(self):
        """FS-0109 §5.1 «Inserito a mano»: with the manual source the ledger balances are not read."""
        self._equity_entry(900000.00)
        self._interest()
        self._generate_as_analyst()
        self.assertEqual(self._cost(self._figurative_lines()), INTEREST)

    def test_negative_equity_gives_zero_and_warns(self):
        """FS-0109 §7.2 / §11: equity from accounts with a negative balance -> interest 0.00 and the warning of the spec."""
        self._equity_entry(-50000.00)
        self._interest(equity_source="balance", equity_amount=0.0)
        result = self._generate()
        self.assertEqual(self._cost(result["lines"]), 0.00)
        self.assertIn(NEGATIVE_EQUITY, result["warnings"])

    def test_interest_rounded_to_the_cent(self):
        """FS-0109 §11 «Interessi = PN × tasso / 12, arrotondati al centesimo»: 100,000.00 x 3.5 % / 12 = 291.67."""
        self._interest(equity_amount=100000.00, rate=3.5)
        self._generate()
        self.assertEqual(self._figurative_lines().amount, -291.67)

    # ---- 3. configuration rules (§5.1, AC-11) ----------------------------------------------------------------------------

    def test_rate_without_note_refused(self):
        """FS-0109 §5.1 «Nota sul tasso: se Interessi»: a rate without its source is refused at save."""
        with self.assertRaisesRegex(ValidationError, NOTE_MISSING), self.env.cr.savepoint():
            self._interest(rate_note=False)
        self.assertTrue(self._interest(rate_note=RATE_NOTE), "with the note it saves")

    def test_nature_must_be_figurative(self):
        """FS-0109 §5.1 «Natura figurativa»: a real nature is refused."""
        with self.assertRaisesRegex(ValidationError, NOT_FIGURATIVE), self.env.cr.savepoint():
            self._rent(element_id=self.n_god.id)

    def test_ac11_owned_property_warns_without_blocking(self):
        """FS-0109 AC-11: rent on a property of the company, nothing to neutralize -> saved, with the warning of the spec."""
        setting = self._rent(property_owned=True)
        self.assertTrue(setting.exists(), "a warning, not a block")
        self.assertEqual(setting.owned_property_warning, OWNED_WARNING)

    def test_ac11_no_warning_once_neutralized_or_not_owned(self):
        """FS-0109 AC-11: the warning goes away when the natures to neutralize are given; a third-party property has none."""
        owned = self._rent(property_owned=True, neutralized_element_ids=[Command.set(self.n_amm.ids)])
        self.assertFalse(owned.owned_property_warning)
        self.assertFalse(self._rent().owned_property_warning)

    def test_validity_dates_respected(self):
        """FS-0109 §5.1 «Valido dal / al»: a setting from November is not computed in October, one ended in September neither."""
        self._rent(date_from=NOV)
        self._interest(date_to=OCT_DAY.replace(month=9, day=30))
        self._compensation()
        self._generate()
        self.assertEqual(self._figurative_lines().cmc_cost_element_id, self.n_fig_comp)

    def test_starter_plan_has_the_three_figurative_natures(self):
        """FS-0109 §6 «Dati precaricati»: interest, rent and owner compensation, figurative, economic-technical, period cost."""
        company = self.env["res.company"].create({"name": "E8 piano iniziale"})
        Element = self.env["cmc.cost.element"].with_company(company)
        Element.action_load_starter_plan()
        natures = Element.search([("company_id", "=", company.id), ("code", "in", ["N.FIG.01", "N.FIG.02", "N.FIG.03"])], order="code")
        self.assertRecordValues(natures, [
            {"code": code, "cmc_kind": "figurative", "cmc_in_economic_cost": True, "cmc_in_full_cost": False, "cmc_cost_timing": "period"}
            for code in ("N.FIG.01", "N.FIG.02", "N.FIG.03")
        ])
        self.assertEqual(natures[2].name, "Figurative owner compensation")

    # ---- 4. rerun replaces (AC-10) ------------------------------------------------------------------------------------

    def test_ac10_rerun_replaces_not_duplicates(self):
        """FS-0109 AC-10: October computed (10,166.67), open; the Analyst reruns -> still 10,166.67 on three lines."""
        self._october_settings()
        self._generate_as_analyst()
        self._generate_as_analyst()
        lines = self._figurative_lines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(self._cost(lines), FIGURATIVE)

    def test_rerun_follows_the_changed_parameters(self):
        """FS-0109 §11 «Ricalcolo sostituisce le righe del periodo»: rate 4 % -> 5 %, a rerun gives 2,083.33; an archived
        setting loses its line."""
        interest, rent = self._interest(), self._rent()
        self._generate()
        interest.with_user(self.controller).rate = 5.0
        rent.with_user(self.controller).active = False
        self._generate()
        self.assertRecordValues(self._figurative_lines(), [{"cmc_figurative_setting_id": interest.id, "amount": -2083.33}])

    # ---- 5. generated lines are the generator's (relocation-style lock) --------------------------------------------------

    def test_generated_line_refuses_manual_write_and_delete(self):
        """AD-207: a figurative line changes only by computing again: a write or a delete of the Controller is refused."""
        self._rent()
        self._generate()
        line = self._figurative_lines().with_user(self.controller)
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK), self.env.cr.savepoint():
            line.write({"amount": -1.0})
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK), self.env.cr.savepoint():
            line.unlink()
        self.assertEqual(self._cost(self._figurative_lines()), RENT, "the line is untouched")

    def test_generated_line_refused_even_in_sudo(self):
        """AD-207 (as the relocation lock, no env.su bypass): only the generator writes its lines."""
        self._rent()
        self._generate()
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK), self.env.cr.savepoint():
            self._figurative_lines().sudo().write({"amount": -1.0})

    def test_link_field_cannot_be_forged(self):
        """AD-207: a user cannot create a line that pretends to come from a setting."""
        setting = self._rent()
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK), self.env.cr.savepoint():
            self.env["account.analytic.line"].with_user(self.controller).create({
                "name": "E8 falsa", "account_id": self.mag.id, "amount": -10.0, "date": OCT_DAY,
                "company_id": self.company.id, "cmc_figurative_setting_id": setting.id,
            })

    # ---- 6. periods: closed months untouched, generation at close ------------------------------------------------------

    def test_closed_month_refused_and_untouched(self):
        """FS-0109 §7.2 «Periodo chiuso» / I1: October closed -> «The period of October 2026 is closed for version Actual»;
        its lines stay as they were, even after the setting changed."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        rent = self._rent()
        self._generate()
        self._period_of(OCT).with_user(self.controller).action_close()
        rent.with_user(self.controller).monthly_rent = 3000.00
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            self._generate_as_analyst()
        with self.assertRaisesRegex(UserError, CLOSED_OCT), self.env.cr.savepoint():
            self._generate()
        self.assertEqual(self._cost(self._figurative_lines()), RENT)

    def test_other_month_does_not_touch_october(self):
        """FS-0109 §11: November's computation replaces November's lines only."""
        self._rent()
        self._generate()
        october = self._figurative_lines()
        self._generate(NOV)
        self.assertEqual(self._figurative_lines(), october)
        self.assertEqual(self._cost(self._figurative_lines(NOV)), RENT)

    def test_close_generates_before_the_checks(self):
        """FS-0109 §6 «anche automatico … chiusura del periodo» / AD-207: closing October computes the figuratives first."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        self._october_settings()
        period = self._period_of(OCT)
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed")
        self.assertEqual(self._cost(self._figurative_lines()), FIGURATIVE)
        self.assertEqual(self._qc14(period).state, "passed", "the checks saw the lines already computed")

    def test_close_blocked_by_missing_rate(self):
        """FS-0109 AC-06 at close: the generation runs inside the close, so a missing rate refuses the close."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        self._interest(rate=0.0, rate_note=False)
        period = self._period_of(OCT)
        with self.assertRaisesRegex(UserError, RATE_MISSING), self.env.cr.savepoint():
            period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "open")

    # ---- 7. rights (FS-0109 §3) ---------------------------------------------------------------------------------------

    def test_rights_controller_configures_analyst_reads(self):
        """FS-0109 §3: the Controller configures; the Analyst reads the settings and may not create or change them."""
        setting = self._rent()
        Setting = self.env["cmc.figurative.setting"].with_user(self.analyst)
        self.assertEqual(Setting.search([("id", "=", setting.id)]), setting)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self._rent(user=self.analyst)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            setting.with_user(self.analyst).write({"monthly_rent": 1.0})

    def test_rights_outsider_refused(self):
        """FS-0109 §3: a user outside the CdG neither reads the settings nor computes the figuratives."""
        self._rent()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env["cmc.figurative.setting"].with_user(self.outsider).search([])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self._period_of(OCT).with_user(self.outsider).action_cmc_generate_figurative()
        self.assertFalse(self._figurative_lines())

    # ---- 8. multi-company --------------------------------------------------------------------------------------------

    def _other(self):
        other = self.setup_other_company(name="E8 other")["company"]
        center = self.env["account.analytic.account"].create({
            "name": "E8 AMM altra", "code": "AMMB", "plan_id": self.plan.id, "company_id": other.id, "cmc_center_type": "auxiliary",
        })
        nature = self.env["cmc.cost.element"].create({
            "name": "E8 affitto figurativo B", "code": "E8.FIG.B", "company_id": other.id, "cmc_kind": "figurative",
        })
        return other, center, nature

    def test_multi_company_generation_is_per_company(self):
        """FS-0111: Alfa's computation ignores the other company's settings, and the other one gets its own lines."""
        other, center, nature = self._other()
        self._rent()
        self._setting("rent", user=self.env.user, company=other, element_id=nature.id, center_id=center.id, monthly_rent=900.0)
        self._generate()
        self.assertEqual(self._cost(self._figurative_lines()), RENT)
        self.assertFalse(self._figurative_lines(company=other))
        self._generate(company=other)
        self.assertEqual(self._cost(self._figurative_lines(company=other)), 900.0)

    def test_multi_company_isolation_of_the_settings(self):
        """FS-0111 (global rule): the Analyst of Alfa does not see the other company's settings; the Controller of Alfa
        cannot create one there, nor point an Alfa setting to a centre of the other company."""
        other, center, nature = self._other()
        theirs = self._setting("rent", user=self.env.user, company=other, element_id=nature.id, center_id=center.id, monthly_rent=900.0)
        self.assertFalse(self.env["cmc.figurative.setting"].with_user(self.analyst).search([("id", "=", theirs.id)]))
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self._setting("rent", company=other, element_id=nature.id, center_id=center.id, monthly_rent=1.0)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._rent(center_id=center.id)

    # ---- 9. cost of access (unbounded: ledger history, settings) --------------------------------------------------------

    def test_generator_queries_do_not_grow_with_the_ledger(self):
        """Cost of access: equity history and compensation postings grow with use; the generator reads them in aggregate
        (1 vs 40 equity lines, 1 vs 40 compensation lines)."""
        self._interest(equity_source="balance", equity_amount=0.0)
        self._compensation()
        self._equity_entry(500000.00)
        self._compensation_entry(100.0, self.martini)
        self._generate()
        # a rerun with an empty record cache, as the measured ones: it primes the registry caches of that very path
        self._count_queries(self._generate)  # warm-up
        small = self._count_queries(self._generate)
        for _index in range(39):
            self._equity_entry(1000.00)
        self._compensation_entry(10.0, self.martini, lines=39)
        large = self._count_queries(self._generate)
        # 78 rows more: a handful of queries depends on the caches left by the tests before, a query per row would add 78
        self.assertLessEqual(large, small + 5, "the generator must not read the ledger line by line")

    def test_generator_queries_do_not_grow_with_the_settings(self):
        """Cost of access: 3 vs 15 settings (all three kinds), same number of queries: one batch per step, no per-setting read."""
        self._october_settings()
        self._generate()
        # a rerun with an empty record cache, as the measured ones: it primes the registry caches of that very path
        self._count_queries(self._generate)  # warm-up
        small = self._count_queries(self._generate)
        for _index in range(4):
            self._october_settings(self.env["res.partner"].create({"name": "E8 altra persona"}))
        large = self._count_queries(self._generate)
        self.assertEqual(len(self._figurative_lines()), 15)
        self.assertEqual(large, small, "the generator must work in batch")
