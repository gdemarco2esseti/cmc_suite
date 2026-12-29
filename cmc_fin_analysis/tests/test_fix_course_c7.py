"""C7 fix (pre-course anomalies) - cmc_fin_analysis: F27, F28, F29, M45-M51, K1.

Source: video-guide/cmc/corso/ADR_fix.md (F27-F29, M45-M51), DISPATCH_fix.md section 3 "C7" and section 1 (K1).

CONTRACT (new or changed, binding for the developer)
====================================================
F27 ``_fin_check_codes``: the input codes are counted ONCE whatever the number of years they are typed for (the same
    ``tax_rate`` on 2025 and 2026 is legal); an input code equal to a line or ratio code is still "defined twice".
F28 ``yoy_pct`` = (value_t - value_t-1) / abs(value_t-1) x 100 (from -100 to -50 is +50 %). The PDF prints the ratio
    figures with ``value_display`` / ``benchmark_display`` (percent ratios as "42.34 %", never the raw fraction).
F29 - ACL ``account.journal`` READ ONLY for ``cmc_base.group_cmc_user`` (``access_account_journal_cmc_user``).
    - ``cmc.fin.analysis.excluded_journal_ids`` without ``groups``: a CMC user reads and sets it.
    - NEW ``account.journal.cmc_year_end_closing`` Boolean ("Year-end closing", set by accountants): the default of
      ``excluded_journal_ids`` = the journals of the run company with the flag (name proposed by the test-writer).
    - NEW run output ``cmc.fin.analysis.compute_warning`` Text (readonly, copy=False, in ``_cmc_output_fields``, emptied
      by the reset): one line per finding, written by Compute. A ``gl`` year whose income-statement accounts are all
      zero while the balance sheet is not ("P&L at zero": closing entry not excluded) names the year.
    - ``cmc.fin.scheme.rule_ids`` copy=True: the copy of a scheme carries its rules, re-targeted on the copied lines.
M45 ``compute_warning`` names the account (code) of a choice (override) that is ignored: account without balance in
    the year, or account outside the scheme type (e.g. a P&L account on a balance-sheet scheme).
M46 ``compute_warning`` names the year and the account codes with a GL balance in a ``history`` year that the history
    does not cover (partial import). The check is aggregated: its query count does not grow with the journal items.
M47 NEW ``cmc.fin.analysis.value.common_size_computable`` Boolean: False when the scheme has no ``base_code`` or the
    base is 0 / absent that year (``common_size_pct`` stays 0). ``_fin_report_data`` omits those years from the line
    ``common_size`` dict (the PDF prints "n.c.").
M48 ``cmc.fin.ratio.value.value`` aggregator ``avg``; the action ``action_cmc_fin_ratio_value`` opens with a default
    filter (``search_default_<name>``) whose domain excludes ``status = not_computable``.
M49 shipped ``wacc``: the debt weight uses max(PFN, 0) (net cash = debt 0, WACC = Ke); WACC <= 0 -> not computable
    (and with it ``mva_cov``). Shipped data is noupdate: a migration updates the installed databases.
M50 shipped ``liq_residual_pct`` = liq_residual / liq_generated (a fraction like the percent ratios; migration).
M51 the contribution-margin rules by CMC behavior only place COST accounts: a revenue account with a behavior
    classification stays in ``cm_revenue``.
K1 card ``fin_analysis.analysis`` through ``_cmc_dashboard_period_run`` (span = 1 Jan year_from .. 31 Dec year_to):
    the analysis whose span intersects the period wins over a later one; otherwise the latest with
    ``scope = "out_of_period"`` and NO ratio alert (alerts only for ``scope == "period"``).
"""

import gc
from datetime import date

from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_base.models.cmc_utils import format_figure

from .common import MOVES_2026, FinAnalysisCommon
from .test_dashboard import ALERT, CARD, DashboardCase

REPORT_XMLID = "cmc_fin_analysis.action_report_cmc_fin_analysis"


class FixC7Common(FinAnalysisCommon):
    @classmethod
    def _closing_journal(cls, **vals):
        """A year-end closing journal with the 2026 closing entry (P&L closed to equity on 31 Dec 2026)."""
        journal = cls.env["account.journal"].with_company(cls.company).create({
            "name": "C7 year-end closing", "code": "C7CL", "type": "general", "company_id": cls.company.id, **vals,
        })
        pl_codes = [code for code in MOVES_2026 if not cls.acc[code].include_initial_balance]
        closing = {code: -MOVES_2026[code] for code in pl_codes}
        closing["FXCAP"] = sum(MOVES_2026[code] for code in pl_codes)
        move = cls.env["account.move"].with_company(cls.company).create({
            "move_type": "entry", "date": date(2026, 12, 31), "journal_id": journal.id,
            "line_ids": [
                Command.create({
                    "name": code, "account_id": cls.acc[code].id,
                    "debit": amount if amount > 0 else 0.0, "credit": -amount if amount < 0 else 0.0,
                })
                for code, amount in closing.items() if amount
            ],
        })
        move.action_post()
        return journal


# ---- F27 / F28 ------------------------------------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7Engine(FixC7Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.analysis = cls._run(2024, 2026, ateco_code="25.62")
        cls.analysis.action_compute()

    def test_f27_same_input_on_two_years_computes(self):
        # F27: tax_rate typed for 2025 AND 2026 is a multi-year WACC/EVA input, not a code defined twice
        self.env["cmc.fin.input"].create({"company_id": self.company.id, "year": 2025, "code": "tax_rate", "value": 0.24})
        run = self._run(2024, 2026)
        run.action_compute()
        self.assertEqual(run.state, "done")
        # NOPAT = MON x (1 - t): 2025 126,000 x 0.76 = 95,760; 2026 162,000 x 0.76 = 123,120
        self.assertRatios(run, 2025, {"nopat": 95760.0}, places=2)
        self.assertRatios(run, 2026, {"nopat": 123120.0}, places=2)

    def test_f27_input_equal_to_a_line_code_still_rejected(self):
        # F27 regression: an input named like a scheme line is still a code defined twice
        self.env["cmc.fin.input"].create({"company_id": self.company.id, "year": 2026, "code": "revenue", "value": 1.0})
        run = self._run(2026, 2026)
        with self.assertRaisesRegex(UserError, "revenue"):
            run.action_compute()

    def test_f28_yoy_divides_by_the_absolute_previous_value(self):
        # F28: raw-material change -6,000 (2025) -> +3,000 (2026) = +150 % (current code says -150 %)
        row = self._row(self.analysis, "raw_inv_change", 2026)
        self.assertTrue(row.yoy_computable)
        self.assertAlmostEqual(row.yoy_pct, 150.0, places=4)

    def test_f28_negative_line_growing_in_size_is_a_negative_change(self):
        # F28: cm_other -38,000 (2025) -> -46,000 (2026): (-46,000 + 38,000) / 38,000 = -21.05 %
        self.assertAlmostEqual(self._row(self.analysis, "cm_other", 2026).yoy_pct, -8000 / 38000 * 100, places=4)

    def test_f28_positive_yoy_unchanged(self):
        # F28 regression: revenue 1,100,000 -> 1,200,000 stays +9.09 %
        self.assertAlmostEqual(self._row(self.analysis, "revenue", 2026).yoy_pct, 100000 / 1100000 * 100, places=4)

    def test_f28_pdf_prints_percent_ratios_as_percentages(self):
        # F28 / A3: ROE 2026 = 116,000 / 274,000 printed "42.34 %" and its benchmark "15.00 %", as on screen (CMC user)
        self.env["res.lang"]._activate_lang("en_US")
        roe = self._ratio(self.analysis, "roe", 2026)
        env = self.env(user=self.cmc_user, context=dict(self.env.context, lang="en_US"))
        content, _report_type = env["ir.actions.report"]._render_qweb_pdf(REPORT_XMLID, self.analysis.ids)
        html = content.decode() if isinstance(content, bytes) else str(content)
        self.assertIn(format_figure(env, roe.value, True), html)
        self.assertIn(format_figure(env, 0.15, True), html)


# ---- F29 -------------------------------------------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7ExcludedJournals(FixC7Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.closing_journal = cls._closing_journal()

    def test_f29_cmc_user_reads_journals_read_only(self):
        # F29: the CMC user sees the company journals to pick the excluded one, and cannot change them
        journals = self.env["account.journal"].with_user(self.cmc_user).search([("company_id", "=", self.company.id)])
        self.assertIn(self.closing_journal, journals)
        self.assertTrue(self.closing_journal.with_user(self.cmc_user).name)
        with self.assertRaises(AccessError):
            self.closing_journal.with_user(self.cmc_user).write({"name": "renamed by CMC"})
        with self.assertRaises(AccessError):
            self.env["account.journal"].with_user(self.cmc_user).create(
                {"name": "C7 forbidden", "code": "C7X", "type": "general", "company_id": self.company.id}
            )

    def test_f29_acl_is_the_declared_read_only_line(self):
        # F29: exactly one read-only ACL of the CMC user on account.journal
        acl = self.env["ir.model.access"].search([
            ("model_id.model", "=", "account.journal"), ("group_id", "=", self.env.ref("cmc_base.group_cmc_user").id),
        ])
        self.assertRecordValues(acl, [{"perm_read": True, "perm_write": False, "perm_create": False, "perm_unlink": False}])

    def test_f29_excluded_journals_not_accounting_gated(self):
        # F29 / A4: the field is shown to the CMC user (no accounting group on the field)
        self.assertFalse(self.env["cmc.fin.analysis"]._fields["excluded_journal_ids"].groups)

    def test_f29_cmc_user_sets_excluded_journal_and_computes(self):
        # F29: the CMC user himself excludes the closing journal and gets the pre-closing 2026 figures
        run = self._run(2025, 2026, user=self.cmc_user, excluded_journal_ids=[Command.clear()])
        run.with_user(self.cmc_user).write({"excluded_journal_ids": [Command.set(self.closing_journal.ids)]})
        self.assertEqual(run.with_user(self.cmc_user).excluded_journal_ids, self.closing_journal)
        run.with_user(self.cmc_user).action_compute()
        self.assertValues(run, 2026, {"revenue": 1200000, "net_income": 116000, "equity": 274000})

    def test_f29_default_excludes_flagged_closing_journals(self):
        # F29: a journal flagged as year-end closing is excluded by default in a new analysis of the CMC user
        self.closing_journal.cmc_year_end_closing = True
        run = self._run(2025, 2026, user=self.cmc_user)
        self.assertEqual(run.with_user(self.cmc_user).excluded_journal_ids, self.closing_journal)
        run.with_user(self.cmc_user).action_compute()
        self.assertValues(run, 2026, {"revenue": 1200000, "net_income": 116000})

    def test_f29_default_ignores_other_companies_and_unflagged_journals(self):
        # F29: only the flagged journals of the run company are defaulted
        self.company_data_b["default_journal_misc"].cmc_year_end_closing = True
        run = self._run(2025, 2026, user=self.cmc_user)
        self.assertFalse(run.with_user(self.cmc_user).excluded_journal_ids)

    def test_f29_zero_income_statement_warns(self):
        # F29: closing entry not excluded -> 2026 P&L at zero: the run computes but warns naming the year
        run = self._run(2025, 2026, user=self.cmc_user, excluded_journal_ids=[Command.clear()])
        run.with_user(self.cmc_user).action_compute()
        self.assertEqual(run.state, "done")
        self.assertIn("2026", run.compute_warning or "")
        self.assertNotIn("2025", run.compute_warning or "")

    def test_f29_warning_is_a_declared_output_reset_with_the_run(self):
        # F29 / K2: the warning is an engine output, emptied by the reset
        self.assertIn("compute_warning", self.env["cmc.fin.analysis"]._cmc_output_fields)
        run = self._run(2025, 2026, excluded_journal_ids=[Command.clear()])
        run.action_compute()
        self.assertTrue(run.compute_warning)
        run.action_reset_to_draft()
        self.assertFalse(run.compute_warning)

    def test_f29_scheme_copy_keeps_rules_on_copied_lines(self):
        # F29 / A7: a duplicated scheme carries its mapping rules, pointing at its own lines (manager configures)
        scheme = self.schemes["scheme_pl_value_added"]
        copy = scheme.copy({"code": "c7_pl_copy"})
        self.assertTrue(scheme.rule_ids)
        self.assertEqual(len(copy.rule_ids), len(scheme.rule_ids))
        self.assertEqual(copy.rule_ids.line_id.scheme_id, copy)
        self.assertEqual(sorted(copy.rule_ids.line_id.mapped("code")), sorted(scheme.rule_ids.line_id.mapped("code")))


# ---- M45 / M46 / M47 -------------------------------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7Warnings(FixC7Common):
    def test_m45_override_on_account_outside_the_scheme_warns(self):
        # M45: a P&L account chosen on the balance-sheet scheme is ignored, and now said so
        bs = self.schemes["scheme_bs_functional"]
        self.env["cmc.fin.override"].create({
            "company_id": self.company.id, "scheme_id": bs.id, "year": 2026, "account_id": self.acc["FXRIC"].id,
            "line_id": self._line(bs, "equity").id, "reason": "C7 wrong scheme",
        })
        run = self._run(2025, 2026)
        run.action_compute()
        self.assertIn("FXRIC", run.compute_warning or "")

    def test_m45_override_on_account_without_balance_warns(self):
        # M45: FXVPF has no 2024 balance (history): the choice of 2024 moves nothing
        pl = self.schemes["scheme_pl_value_added"]
        self.env["cmc.fin.override"].create({
            "company_id": self.company.id, "scheme_id": pl.id, "year": 2024, "account_id": self.acc["FXVPF"].id,
            "line_id": self._line(pl, "other_revenue").id, "reason": "C7 empty account",
        })
        run = self._run(2024, 2024)
        run.action_compute()
        self.assertIn("FXVPF", run.compute_warning or "")

    def test_m45_m46_clean_fixture_has_no_warning(self):
        # M45 / M46 precision: the reference fixture (history 2024 fully covering its GL noise) raises no warning
        run = self._run(2024, 2026)
        run.action_compute()
        self.assertFalse(run.compute_warning)

    def test_m46_partial_history_warns_with_uncovered_accounts(self):
        # M46: a GL balance in 2024 on accounts missing from the 2024 history is ignored: warn with year and codes
        self._entry(date(2024, 9, 30), {"FXVPF": -500, "FXVMP": 500})
        run = self._run(2024, 2024)
        run.action_compute()
        warning = run.compute_warning or ""
        self.assertIn("2024", warning)
        self.assertIn("FXVPF", warning)
        self.assertIn("FXVMP", warning)
        self.assertNotIn("FXSER", warning)  # covered by the history

    def test_m46_partial_history_check_is_aggregated(self):
        # M46 cost of access: the coverage check reads the GL grouped, 200 more journal items add no query
        self._entry(date(2024, 9, 30), {"FXVPF": -500, "FXVMP": 500})
        self._run(2024, 2024).action_compute()  # warm-up

        def queries(run):
            self.env.flush_all()
            self.env.invalidate_all()
            # why: a sudo env is weakly referenced; collecting here makes both runs rebuild it, not only the one after a GC
            gc.collect()
            before = self.env.cr.sql_log_count
            run.action_compute()
            return self.env.cr.sql_log_count - before

        small = queries(self._run(2024, 2024))
        move = self.env["account.move"].create({
            "move_type": "entry", "date": date(2024, 10, 31), "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [Command.create({"name": "vol", "account_id": self.acc["FXVMP"].id, "debit": 10.0}) for _i in range(100)]
            + [Command.create({"name": "vol", "account_id": self.acc["FXVPF"].id, "credit": 10.0}) for _i in range(100)],
        })
        move.action_post()
        self.assertEqual(queries(self._run(2024, 2024)), small)

    def test_m47_common_size_not_computable_without_base(self):
        # M47: base line at 0 in 2024 (FXVPF not in the history) -> common size not computable, not a real 0
        scheme = self.env["cmc.fin.scheme"].create({
            "name": "C7 common size", "code": "c7_cs", "scheme_type": "income_statement", "base_code": "c7_base",
            "company_id": self.company.id,
            "line_ids": [
                Command.create({"code": "c7_base", "name": "C7 base", "line_type": "account", "sign": -1, "sequence": 1}),
                Command.create({"code": "c7_rest", "name": "C7 rest", "line_type": "account", "sign": 1, "sequence": 2}),
            ],
        })
        self.env["cmc.fin.mapping.rule"].create([
            {"scheme_id": scheme.id, "company_id": self.company.id, "sequence": 1, "account_code_prefix": "FXVPF",
             "line_id": self._line(scheme, "c7_base").id},
            {"scheme_id": scheme.id, "company_id": self.company.id, "sequence": 2, "account_code_prefix": "FX",
             "line_id": self._line(scheme, "c7_rest").id},
        ])
        run = self._run(2024, 2025, scheme_ids=[Command.set(scheme.ids)])
        run.action_compute()
        self.assertRecordValues(self._row(run, "c7_rest", 2024), [{"common_size_computable": False, "common_size_pct": 0.0}])
        self.assertRecordValues(self._row(run, "c7_rest", 2025), [{"common_size_computable": True}])
        line = next(line for block in run._fin_report_data()["schemes"] for line in block["lines"] if line["code"] == "c7_rest")
        self.assertNotIn(2024, line["common_size"])
        self.assertIn(2025, line["common_size"])

    def test_m47_cash_flow_rows_have_no_common_size(self):
        # M47: a scheme without base code (cash flow) never has a computable common size
        run = self._run(2025, 2026)
        run.action_compute()
        self.assertFalse(self._row(run, "cf_fco", 2026).common_size_computable)
        self.assertTrue(self._row(run, "revenue", 2026).common_size_computable)


# ---- M48 / M49 / M50 / M51 -------------------------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7Ratios(FixC7Common):
    def test_m48_ratio_value_averaged_in_pivot(self):
        # M48 / A9: the ratio value is a pivot measure (average), not "count" only
        self.assertEqual(self.env["cmc.fin.ratio.value"]._fields["value"].aggregator, "avg")

    def test_m48_ratio_action_hides_not_computable_by_default(self):
        # M48: the not computable ratios (stored as 0) are filtered out by default
        action = self.env["ir.actions.actions"]._for_xml_id("cmc_fin_analysis.action_cmc_fin_ratio_value")
        context = action.get("context") or {}
        if isinstance(context, str):
            context = safe_eval(context, {"uid": self.env.uid})
        defaults = {key.removeprefix("search_default_") for key, value in context.items() if key.startswith("search_default_") and value}
        arch = etree.fromstring(self.env["cmc.fin.ratio.value"].get_view(view_type="search")["arch"])
        excluding = {
            node.get("name") for node in arch.iter("filter")
            if "not_computable" in (node.get("domain") or "") and "!=" in (node.get("domain") or "")
        }
        self.assertTrue(defaults & excluding, "no default filter excluding the not computable ratios: %s / %s" % (defaults, excluding))

    def test_m49_net_cash_weighs_no_debt(self):
        # M49: capital increase of 50,000 in cash -> PFN 2026 = 3,000 - 50,000 < 0: WACC = Ke = 0.03 + 1.2 x 0.05 = 9 %
        self._entry(date(2026, 6, 30), {"FXBNK": 50000, "FXCAP": -50000})
        run = self._run(2026, 2026)
        run.action_compute()
        self.assertLess(self._val(run, "pfn", 2026), 0)
        self.assertRatios(run, 2026, {"wacc": 0.09})

    def test_m49_non_positive_wacc_not_computable(self):
        # M49: beta -2 -> Ke = 0.03 - 2 x 0.05 = -7 % -> WACC <= 0 is not computable, and so is EVA / WACC
        self.env["cmc.fin.input"].search([("company_id", "=", self.company.id), ("year", "=", 2026), ("code", "=", "beta")]).value = -2.0
        run = self._run(2026, 2026)
        run.action_compute()
        self.assertEqual(self._ratio(run, "wacc", 2026).status, "not_computable")
        self.assertEqual(self._ratio(run, "mva_cov", 2026).status, "not_computable")

    def test_m49_wacc_with_net_debt_unchanged(self):
        # M49 regression: positive PFN keeps the textbook weights (2026: 8.96 %)
        run = self._run(2026, 2026)
        run.action_compute()
        rod = 8000 / 110000
        self.assertRatios(run, 2026, {"wacc": 0.09 * 274000 / 277000 + rod * 0.76 * 3000 / 277000})

    def test_m50_residual_liquidity_share_is_a_fraction(self):
        # M50: 36,000 / 211,000 = 0.1706 (a fraction like the percent ratios), not 17.06
        run = self._run(2025, 2026)
        run.action_compute()
        self.assertAlmostEqual(self._val(run, "liq_residual_pct", 2026), 36000 / 211000, places=6)

    def test_m50_shipped_formula_updated_on_installed_database(self):
        # M50: the noupdate data is migrated: no x100 left in the installed formula
        line = self.env.ref("cmc_fin_analysis.line_liq_residual_pct")
        self.assertNotIn("100", line.formula.replace(" ", ""))

    def test_m51_revenue_account_with_behavior_stays_revenue(self):
        # M51 / A12: a "variable" classification on the sales account must not move revenue into variable costs
        self.env["cmc.classification.rule"].create(
            {"name": "C7 sales variable", "account_code_prefix": "FXRIC", "cmc_behavior": "variable", "company_id": self.company.id}
        )
        run = self._run(2026, 2026)
        run.action_compute()
        self.assertValues(run, 2026, {"cm_revenue": 1206000, "cm_variable": 483000, "cm_margin": 723000, "cm_net_income": 116000})


# ---- K1: card of the period ------------------------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7FinDashboard(DashboardCase):
    _login = "dash_fin_c7_user"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ratios = cls.env["cmc.fin.ratio"].search([], limit=2)

    @classmethod
    def _analysis(cls, year_to, values=()):
        analysis = cls.env["cmc.fin.analysis"].create({
            "name": "C7 analysis %s" % year_to, "company_id": cls.company.id, "year_from": year_to - 2, "year_to": year_to,
        })
        engine = cls.env(context=dict(cls.env.context, cmc_run_state=CMC_RUN_STATE))
        engine["cmc.fin.ratio.value"].create([{
            "run_id": analysis.id, "ratio_id": cls.ratios[index].id, "code": cls.ratios[index].code, "year": year,
            "status": status, "value": 1.0,
        } for index, year, status in values])
        return cls._done(analysis)

    def test_k1_analysis_of_the_period_wins_over_a_later_one(self):
        # K1 / AD-123: 2024-2026 intersects the 2026 period, 2027-2029 does not: the card shows 2026
        self._analysis(2026, values=[(0, 2026, "alert")])
        self._analysis(2029, values=[(0, 2029, "ok")])
        card = self._item(self._data(), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertEqual(card["run_date_to"], "2026-12-31")

    def test_k1_span_covering_the_period_is_in_period(self):
        # K1: an analysis 2025-2027 covers 2026 (the card used to look at 31 Dec 2027 only)
        self._analysis(2027, values=[(0, 2027, "ok")])
        self.assertEqual(self._item(self._data(), "cards", CARD)["scope"], "period")

    def test_k1_out_of_period_analysis_shows_but_raises_no_alert(self):
        # K1: only 2023-2025 computed: card shown "out of period", ratio alerts not raised for 2026
        self._analysis(2025, values=[(0, 2025, "alert"), (1, 2025, "alert")])
        data = self._data(user=self.user)
        card = self._item(data, "cards", CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertIsNone(self._item(data, "alerts", ALERT))

    def test_k1_alert_of_the_period_analysis_keeps_invariant(self):
        # K1 regression: the period analysis still raises its alert, the link selects the counted ratios
        self._analysis(2026, values=[(0, 2026, "alert"), (1, 2026, "alert")])
        self._analysis(2029, values=[(0, 2029, "alert")])
        alert = self._item(self._data(), "alerts", ALERT)
        self.assertEqual(alert["count"], 2)
        self._assert_records_invariant(alert)

