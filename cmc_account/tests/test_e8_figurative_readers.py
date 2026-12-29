"""Lot E8: who reads the figurative lines (FS-0109 AC-07, AC-08, AC-09, §8.3, §11; FS-0110 rows J/K, QC-14; AD-207).

Contract: docs/plans/2026-12-21-lotto-E8-contract.md §4-§6.
- AD-207: the figurative natures leave the shared cost base (``_cmc_cost_base_domain``): no ``_cmc_cost_groups`` caller sees
  them (centre pools, closing, inventory valuation), and they are never revenue either (``_cmc_revenue_excluded_domain``).
- Readers opt in: row J of the statement, ``account.analytic.line._cmc_configuration_totals`` (full / figurative / economic),
  the responsibility report when ``res.company.cmc_figurative_in_responsibility`` is on (default off).
- QC-14 «Figurative costs active but not computed»: warning, not locked, sequence 140; not applicable without active settings.
All the figurative lines come from the real generator.
"""

from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .e8_common import FIGURATIVE, NO_LIMIT, OCT_LAST, RENT, E8Common
from .f2_01b_common import JAN, OCT

FULL = 282000.00  # FS-0109 §8.1


@tagged("post_install", "-at_install")
class TestE8FigurativeReaders(E8Common):
    def _open(self, record):
        action = record.action_open_lines()
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain)
        context = action.get("context") if isinstance(action.get("context"), dict) else {}
        # why sudo: what the domain selects is checked, whoever reads it
        return self.env[action["res_model"]].sudo().with_context(**context).search(Domain(domain))

    def _october(self):
        """FS-0109 §8.1 + §8.2: 282,000.00 of classified cost, then the three figuratives computed (10,166.67)."""
        self._october_costs()
        self._october_settings()
        self._generate_as_analyst()

    # ---- 1. AD-207: out of the shared cost base ------------------------------------------------------------------------

    def test_figurative_lines_out_of_the_cost_base(self):
        """FS-0109 §11 «mai nelle rimanenze» / AD-207: the cost base domain does not hold a single generated line."""
        self._october()
        Line = self.env["account.analytic.line"].sudo()
        in_base = Line.search(Domain(Line._cmc_cost_base_domain()) & Domain("id", "in", self._figurative_lines().ids))
        self.assertFalse(in_base)

    def test_cost_groups_ignore_figuratives(self):
        """AD-207 (one fix for the 21 callers): ``_cmc_cost_groups`` of AMM and MAG reads 22,000.00 and 10,000.00, not
        29,666.67 and 12,500.00."""
        self._october()
        costs = (self.amm | self.mag)._cmc_cost_groups(OCT, OCT_LAST, company=self.company)
        self.assertEqual({key: round(value, 2) for key, value in costs.items()}, {self.amm.id: 22000.00, self.mag.id: 10000.00})

    def test_centre_pools_never_value_inventory_with_figuratives(self):
        """FS-0109 §8.3 «La valorizzazione delle rimanenze esclude sempre le nature figurative»: the fixed/variable pool of
        MAG (read by capacity, closing and full costing) stays 10,000.00."""
        self._october()
        pools = self.mag._cmc_fixed_variable_pools(OCT, OCT_LAST, self.company)
        self.assertEqual(pools[self.mag.id], (10000.00, 0.00))

    def test_figuratives_never_read_as_revenue(self):
        """AD-207: out of the cost base does not mean income: a negative figurative line is not a negative revenue."""
        self._october()
        Line = self.env["account.analytic.line"].sudo()
        excluded = Line.search(Domain(Line._cmc_revenue_excluded_domain()) & Domain("id", "in", self._figurative_lines().ids))
        self.assertEqual(excluded, self._figurative_lines())

    # ---- 2. AC-07: the summary by configuration --------------------------------------------------------------------------

    def test_ac07_full_and_economic_technical_totals(self):
        """FS-0109 AC-07: non-figurative 282,000.00 and figuratives 10,166.67 -> full 282,000.00, economic-technical
        292,166.67 (read by the Analyst)."""
        self._october()
        totals = self.env["account.analytic.line"].with_user(self.analyst)._cmc_configuration_totals(self.company, OCT, OCT_LAST)
        self.assertEqual(
            {key: round(totals[key], 2) for key in ("full", "figurative", "economic")},
            {"full": FULL, "figurative": FIGURATIVE, "economic": 292166.67},
        )

    def test_ac07_totals_refused_outside_the_cdg(self):
        """FS-0109 §3: the summary is a CdG reader: a user without CdG groups is refused."""
        with self.assertRaises(AccessError):
            self.env["account.analytic.line"].with_user(self.outsider)._cmc_configuration_totals(self.company, OCT, OCT_LAST)

    # ---- 3. AC-08: statement rows J and K --------------------------------------------------------------------------------

    def test_ac08_row_j_and_ledger_unchanged(self):
        """FS-0109 AC-08 / FS-0110 §5.1: J = 10,166.67 and opens the generated lines; A (the general ledger) is the same before
        and after the computation; the figuratives are neither in G nor in OTHER; K = G + H + J + OTHER; control row 0.00."""
        self._bill(self.acc_consulting, 2000.00, distribution=[(self.amm, 100.0)])
        self._october_settings()
        before = self._statement()
        self._generate_as_analyst()
        after = self._statement()
        self.assertEqual(self._row(after, "J"), FIGURATIVE)
        self.assertEqual(self._open(after.line_ids.filtered(lambda line: line.code == "J")), self._figurative_lines())
        self.assertEqual((self._row(after, "A"), self._row(after, "G")), (self._row(before, "A"), self._row(before, "G")))
        self.assertEqual((self._row(after, "A"), self._row(after, "G"), self._row(after, "OTHER")), (2000.00, 2000.00, 0.00))
        self.assertEqual(
            self._row(after, "K"),
            round(self._row(after, "G") + self._row(after, "H") + FIGURATIVE + self._row(after, "OTHER"), 2),
        )
        self.assertEqual(self._row(after, "CTRL"), 0.00)

    def test_row_j_queries_do_not_grow_with_figurative_lines(self):
        """Cost of access: the statement reads J in aggregate (3 vs 30 figurative lines)."""
        self._october_settings()
        self._generate()
        self._statement()
        self._count_queries(self._statement)  # warm-up: empty record cache, as the measured ones
        small = self._count_queries(self._statement)
        for _index in range(9):
            self._october_settings(self.env["res.partner"].create({"name": "E8 altra persona"}))
        self._generate()
        self._count_queries(self._statement)  # the same warm-up: the new partners drop the registry caches, one user read
        large = self._count_queries(self._statement)
        self.assertEqual(len(self._figurative_lines()), 30)
        self.assertEqual(large, small)

    # ---- 4. AC-09: responsibility report ----------------------------------------------------------------------------------

    def _warehouse_responsibility(self):
        responsible = new_test_user(
            self.env, login="e8_resp_mag", name="E8 Responsabile magazzino", groups="base.group_user,cmc_base.group_cmc_responsible",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        resp = self.env["cmc.responsibility.center"].with_user(self.controller).create({
            "name": "RESP-MAG", "company_id": self.company.id, "owner_id": responsible.id,
        })
        self.env["cmc.responsibility.assignment"].with_user(self.controller).create({
            "responsibility_id": resp.id, "center_id": self.mag.id, "date_from": JAN,
        })
        return resp, responsible

    def test_ac09_responsibility_report_without_figuratives_by_default(self):
        """FS-0109 AC-09: parameter «show the figuratives in the responsibility reports» = no (default) -> the warehouse
        manager reads MAG at 10,000.00, not 12,500.00, and no negative revenue."""
        self._october()
        resp, responsible = self._warehouse_responsibility()
        self.assertFalse(self.company.cmc_figurative_in_responsibility, "default off (FS-0109 §6)")
        figures = resp.with_user(responsible)._cmc_responsibility_summary(OCT, OCT_LAST)[resp.id]
        self.assertEqual(round(figures["controllable_cost"] + figures["non_controllable_cost"], 2), 10000.00)
        self.assertEqual(round(figures["revenue"], 2), 0.00)

    def test_ac09_parameter_on_shows_the_figuratives(self):
        """FS-0109 §6 / AD-207 (opt-in): with the parameter on, MAG reads 12,500.00 (10,000.00 + 2,500.00 of rent)."""
        self._october()
        resp, responsible = self._warehouse_responsibility()
        # why sudo: company configuration of the Controller (Settings), not the subject of the test
        self.company.sudo().cmc_figurative_in_responsibility = True
        figures = resp.with_user(responsible)._cmc_responsibility_summary(OCT, OCT_LAST)[resp.id]
        self.assertEqual(round(figures["controllable_cost"] + figures["non_controllable_cost"], 2), 10000.00 + RENT)
        self.assertEqual(round(figures["revenue"], 2), 0.00)

    # ---- 5. QC-14 -------------------------------------------------------------------------------------------------------

    def test_qc14_in_the_catalog_warning_not_locked(self):
        """FS-0110 §5.2: QC-14 «Figurative costs active but not computed», warning by default, the Controller may change it."""
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)
        check = Check.search([("company_id", "=", self.company.id), ("code", "=", "QC-14")])
        self.assertRecordValues(check, [{"severity": "warning", "locked": False, "sequence": 140}])

    def test_qc14_not_applicable_without_active_settings(self):
        """FS-0110 QC-14 + E7 state: no figurative cost active in October -> «not applicable»; an archived or expired setting
        does not count."""
        self._rent().with_user(self.controller).active = False
        self._interest(date_to=OCT.replace(month=9, day=30))
        result = self._qc14(self._checks())
        self.assertEqual(result.state, "not_applicable")
        self.assertEqual(result.message, "No figurative cost is active in October 2026")

    def test_qc14_warns_when_not_computed(self):
        """FS-0110 QC-14: three settings active, October not computed -> warning, count 3, the link opens the three settings."""
        settings = self._october_settings()
        result = self._qc14(self._checks())
        self.assertEqual((result.state, result.count), ("warning", 3))
        self.assertEqual(result.message, "3 active figurative cost(s) not computed for October 2026")
        self.assertEqual(self._open(result), settings)

    def test_qc14_counts_only_the_settings_missing_their_line(self):
        """FS-0110 QC-14: October computed, then a fourth setting is added -> one setting not computed."""
        self._october_settings()
        self._generate()
        late = self._rent(monthly_rent=500.0)
        result = self._qc14(self._checks())
        self.assertEqual((result.state, result.count), ("warning", 1))
        self.assertEqual(self._open(result), late)

    def test_qc14_passed_after_the_computation(self):
        """FS-0110 QC-14: every active setting has its line of the month (a 0.00 line counts as computed) -> passed."""
        self._october_settings()
        self._compensation_entry(7000.00, self.martini)
        self._generate_as_analyst()
        self.assertEqual(self._qc14(self._checks()).state, "passed")

    def test_qc14_warning_does_not_block_the_close(self):
        """FS-0110 §5.2: QC-14 is a warning; and the close computes the figuratives before the checks (AD-207)."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        self._rent()
        period = self._period_of(OCT)
        period.with_user(self.controller).action_close()
        self.assertEqual((period.state, self._qc14(period).state), ("closed", "passed"))

    def test_qc14_queries_do_not_grow_with_the_settings(self):
        """Cost of access: QC-14 reads settings and lines in batch (3 vs 30 settings)."""
        self._october_settings()
        self._checks()
        self._count_queries(self._checks)  # warm-up: empty record cache, as the measured ones
        small = self._count_queries(self._checks)
        for _index in range(9):
            self._october_settings(self.env["res.partner"].create({"name": "E8 altra persona"}))
        large = self._count_queries(self._checks)
        self.assertEqual(self._qc14(self._period_of(OCT)).count, 30)
        self.assertEqual(large, small)
