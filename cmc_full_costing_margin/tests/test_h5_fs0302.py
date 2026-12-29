"""Acceptance FS-0302 - reconciliation between direct and full costing, effect of the inventories.

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0302 §3, §7, §8, §10, §11. Case, contract and choices: ``h5_common.py``.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .h5_common import APRIL, FEBRUARY, MARCH, BetaMixin, span

QUERY_TOLERANCE = 10
MISSING_FULL = "The computed full costing run of March 2026 (Actual) is missing"
MISSING_DIRECT = "The computed direct costing run of March 2026 (Actual) is missing"
NOT_THE_SAME = "The runs must refer to the same period and the same version"


class BetaCase(BetaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._beta_setup()

    def _budget(self):
        version = self.env["cmc.plan.version"].create({"name": "H5 budget", "company_id": self.beta.company.id, "version_type": "budget", **span(MARCH)})
        version.with_user(self.beta.users["controller"]).action_approve()
        return version


@tagged("post_install", "-at_install")
class TestFs0302Acceptance(BetaCase):
    def test_ac01_march_suspends_fixed_costs(self):
        # FS-0302 AC-01 / RF-DC-013: 2,000 units in stock hold 20,000 of fixed costs, the whole difference between the results
        run = self._beta_march()
        self.assertEqual(run.state, "done")
        self._assert_figures(run, direct_result=10000, full_result=30000, suspended_fixed=20000, released_fixed=0, unexplained_difference=0)
        self._assert_totals(self._beta_rows(run), direct_result=10000, suspended_fixed=20000, released_fixed=0, full_result=30000, unexplained_difference=0)

    def test_ac02_april_releases_them(self):
        # FS-0302 AC-02 / RF-DC-013: the opening 2,000 units at 40 take their 20,000 to the full result of April
        self._beta_march()
        run = self._beta_april()
        self._assert_figures(run, direct_result=50000, full_result=30000, suspended_fixed=0, released_fixed=20000, unexplained_difference=0)
        self.assertRecordValues(run.line_ids, [{
            "opening_quantity": 2000, "produced_quantity": 8000, "sold_quantity": 10000, "closing_quantity": 0, "opening_industrial": 80000}])

    def test_ac03_two_months_cumulated(self):
        # FS-0302 AC-03 / §8.3: the stock is back to zero, the two methods earn the same
        march, april = self._beta_march(), self._beta_april()
        statement = self._beta_statement(april | march)
        payload = statement.cmc_reclass_json
        self.assertEqual([column["key"] for column in payload["columns"]], [str(march.id), str(april.id)])
        rows = {row["key"]: row for row in payload["rows"]}
        for key, first, second, total in (("direct_result", 10000, 50000, 60000), ("full_result", 30000, 30000, 60000), ("suspended_fixed", 20000, 0, 20000),
                                          ("released_fixed", 0, 20000, 20000), ("unexplained_difference", 0, 0, 0)):
            values = rows[key]["values"] or {}
            self.assertAlmostEqual(values.get(str(march.id)) or 0.0, first, places=2, msg=key)
            self.assertAlmostEqual(values.get(str(april.id)) or 0.0, second, places=2, msg=key)
            self.assertAlmostEqual(rows[key]["total"], total, places=2, msg=key)
        # a stock is not a flow: the opening of the first month, the closing of the last
        self._assert_totals(rows, opening_industrial=0, closing_industrial=0, opening_variable=0, closing_variable=0)

    def test_ac04_closing_inventories_at_both_costs(self):
        # FS-0302 AC-04 / RF-DC-014: 60,000 at variable cost, 80,000 at industrial cost
        run = self._beta_march().with_user(self.beta.users["direction"])
        self.assertRecordValues(run.line_ids, [{
            "product_id": self.beta.products["BETA-01"].id, "closing_quantity": 2000, "closing_variable": 60000, "closing_industrial": 80000,
            "suspended_fixed": 20000, "released_fixed": 0, "difference": 0}])
        self._assert_totals(self._beta_rows(run), closing_variable=60000, closing_industrial=80000, opening_variable=0, opening_industrial=0)

    def test_ac05_full_costing_in_draft(self):
        # FS-0302 AC-05 / US-03: no reconciliation without a computed full costing run
        self._beta_book(MARCH, (10000, 8000))
        self._beta_margin(MARCH)
        costing = self._beta_costing(MARCH, compute=False)
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertFalse(run.valuation_id)
        self._assert_refused(run.action_compute, MISSING_FULL)
        # the costing run is computed, the inventories chosen by hand are not
        costing.action_compute()
        run.valuation_id = self._beta_valuation(costing, compute=False)
        self._assert_refused(run.action_compute, MISSING_FULL)
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.line_ids)

    def test_ac06_different_versions(self):
        # FS-0302 AC-06 / US-03: direct costing Actual, full costing Budget
        self._beta_sources(MARCH, (10000, 8000))
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertTrue(run.margin_run_id and run.valuation_id)
        budget = self._budget()
        # why a patch: a costing run refuses a planned closing today, no engine produces a full cost of a budget
        self.patch(self.env.registry["cmc.inventory.valuation"], "_cmc_run_version", lambda valuation: budget)
        self._assert_refused(run.action_compute, NOT_THE_SAME)
        self.assertEqual(run.state, "draft")

    def test_ac07_contribution_statement_with_the_change_of_inventories(self):
        # FS-0302 AC-07 / RF-DC-015: production 300,000, change -60,000, sold 240,000
        rows = self._beta_rows(self._beta_march(), "contribution")
        self._assert_totals(
            rows, revenue=400000, variable_production=300000, inventory_change=-60000, variable_sold=240000, contribution=160000, fixed=150000, result=10000)

    def test_ac08_nothing_left_in_stock(self):
        # FS-0302 AC-08 / RF-DC-013: production = sales, one result
        self._beta_sources(MARCH, (10000, 10000))
        run = self._beta_reconciliation(MARCH)
        self._assert_figures(run, direct_result=50000, full_result=50000, suspended_fixed=0, released_fixed=0, unexplained_difference=0)


@tagged("post_install", "-at_install")
class TestFs0302Sources(BetaCase):
    def test_sources_are_proposed(self):
        # FS-0302 §7.1 step 1: the computed runs of the same perimeter, already filled in
        march = self._beta_sources(MARCH, (10000, 8000))
        april = self._beta_sources(APRIL, (8000, 10000))
        self._beta_margin(MARCH, compute=False)
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertEqual((run.margin_run_id, run.valuation_id, run.costing_run_id), (march.margin, march.valuation, march.costing))
        run.write(span(APRIL))
        self.assertEqual((run.margin_run_id, run.valuation_id), (april.margin, april.valuation))

    def test_sources_computed_later_are_found_by_compute(self):
        # FS-0302 §7.1: the Analyst may open the reconciliation before the two runs
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertFalse(run.margin_run_id or run.valuation_id)
        self._beta_sources(MARCH, (10000, 8000))
        run.action_compute()
        self._assert_figures(run, direct_result=10000, full_result=30000)

    def test_direct_costing_missing_or_in_draft(self):
        # FS-0302 §11: the rule on the computed sources holds for direct costing as well
        self._beta_book(MARCH, (10000, 8000))
        self._beta_valuation(self._beta_costing(MARCH))
        run = self._beta_reconciliation(MARCH, compute=False)
        self._assert_refused(run.action_compute, MISSING_DIRECT)
        run.margin_run_id = self._beta_margin(MARCH, compute=False)
        self._assert_refused(run.action_compute, MISSING_DIRECT)

    def test_sources_of_another_period(self):
        # FS-0302 §11: same period, for each of the two sources
        self._beta_sources(MARCH, (10000, 8000))
        april = self._beta_sources(APRIL, (8000, 10000))
        for vals in ({"margin_run_id": april.margin.id}, {"valuation_id": april.valuation.id}, {"margin_run_id": april.margin.id, "valuation_id": april.valuation.id}):
            with self.subTest(vals=vals):
                self._assert_refused(self._beta_reconciliation(MARCH, compute=False, **vals).action_compute, NOT_THE_SAME)

    def test_budget_against_actual(self):
        # FS-0302 §11: same version; the perimeter is checked before the state, the budget run is not computed here
        self._beta_sources(MARCH, (10000, 8000))
        budget = self._budget()
        margin = self._beta_margin(MARCH, compute=False, version_id=budget.id)
        self._assert_refused(self._beta_reconciliation(MARCH, compute=False, margin_run_id=margin.id).action_compute, NOT_THE_SAME)
        # a reconciliation of the budget finds no source of its own
        run = self._beta_reconciliation(MARCH, compute=False, version_id=budget.id)
        self.assertFalse(run.margin_run_id or run.valuation_id)
        self._assert_refused(run.action_compute, "of March 2026 (H5 budget) is missing")

    def test_inventories_not_at_the_industrial_cost(self):
        # FS-0302 §2: without the fixed costs in the inventories there is no full result to compare
        self._beta_book(MARCH, (10000, 8000))
        self._beta_margin(MARCH)
        valuation = self._beta_valuation(self._beta_costing(MARCH), valuation_level="variable")
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertFalse(run.valuation_id)
        run.valuation_id = valuation
        self._assert_refused(run.action_compute, MISSING_FULL)

    def test_messages_in_italian(self):
        # FS-0302 §7.2 / §11: the texts of the spec
        self.env["res.lang"]._activate_lang("it_IT")
        self._beta_book(MARCH, (10000, 8000))
        costing = self._beta_costing(MARCH)
        run = self._beta_reconciliation(MARCH, compute=False).with_context(lang="it_IT")
        self._assert_refused(run.action_compute, "Manca l'elaborazione direct costing calcolata di marzo 2026 (Consuntivo)")
        self._beta_revenue(MARCH, 150.0)
        self._beta_margin(MARCH)
        self._assert_refused(run.action_compute, "Manca l'elaborazione full costing calcolata di marzo 2026 (Consuntivo)")
        self._beta_valuation(costing)
        self._assert_refused(run.action_compute, "Differenza non spiegata di", "verifica i prodotti elencati")
        run.version_id = self._budget()
        run.margin_run_id = self._beta_margin(MARCH)
        self._assert_refused(run.action_compute, "Le elaborazioni devono riferirsi allo stesso periodo e alla stessa versione")


@tagged("post_install", "-at_install")
class TestFs0302Difference(BetaCase):
    def _late(self, book):
        """March with two products; `book` runs after the full costing and before the direct one, so only the second sees it."""
        self._beta_product("GAMMA-01", 20.0, 12.0)
        self._beta_book(MARCH, {"BETA-01": (10000, 8000), "GAMMA-01": (10000, 9000)})
        self._beta_valuation(self._beta_costing(MARCH))
        book()
        self._beta_margin(MARCH)
        return self._beta_reconciliation(MARCH, compute=False)

    def test_two_products(self):
        # FS-0302 §5.1: coefficient 100,000 / 20,000 = 5; suspended 2,000 x 5 and 1,000 x 5
        run = self._late(lambda: None)
        run.action_compute()
        self._assert_figures(run, direct_result=82000, full_result=97000, suspended_fixed=15000, released_fixed=0, unexplained_difference=0)
        lines = {line.product_id.name: line for line in run.line_ids}
        self._assert_figures(lines["BETA-01"], closing_variable=60000, closing_industrial=70000, suspended_fixed=10000, difference=0)
        self._assert_figures(lines["GAMMA-01"], closing_variable=12000, closing_industrial=17000, suspended_fixed=5000, difference=0)

    def test_difference_above_the_tolerance(self):
        # FS-0302 §7.2 / §11: the run stays in draft, the message has the amount and the products that differ, only those
        run = self._late(lambda: self._beta_revenue(MARCH, 150.0, "GAMMA-01"))
        self.assertEqual(self.beta.company.cmc_margin_tolerance, 1.0)
        self._assert_refused(run.action_compute, "Unexplained difference of", "150.00", "GAMMA-01", absent=("BETA-01",))
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.line_ids)
        # the tolerance is a parameter of the company
        self.beta.company.cmc_margin_tolerance = 150.0
        run.action_compute()
        self.assertEqual(run.state, "done")
        self._assert_figures(run, direct_result=82150, full_result=97000, unexplained_difference=-150)
        self.assertEqual({line.product_id.name: round(line.difference, 2) for line in run.line_ids}, {"BETA-01": 0.0, "GAMMA-01": -150.0})

    def test_difference_within_the_tolerance_is_shown(self):
        # FS-0302 §5.1: accepted, not hidden
        run = self._late(lambda: self._beta_revenue(MARCH, 0.8, "GAMMA-01"))
        run.action_compute()
        self._assert_figures(run, unexplained_difference=-0.8)
        self._assert_totals(self._beta_rows(run), unexplained_difference=-0.8)

    def test_opposite_differences_do_not_hide_each_other(self):
        # FS-0302 §7.2: +150 and -150 make a header of zero with two wrong products: the header rule is met, the lines still tell it
        def book():
            self._beta_revenue(MARCH, 150.0, "GAMMA-01")
            self._beta_line(MARCH, -150.0, self.beta.plant, "BETA-01", cmc_behavior="variable", cmc_directness="direct",
                            cmc_cost_element_id=self.beta.natures["materials"].id)

        run = self._late(book)
        run.action_compute()
        self._assert_figures(run, unexplained_difference=0)
        self.assertEqual({line.product_id.name: round(line.difference, 2) for line in run.line_ids}, {"BETA-01": 150.0, "GAMMA-01": -150.0})

    def test_cost_the_full_costing_never_reads(self):
        # FS-0302 §11: a cost on no center lowers the direct result only, and belongs to no product
        self._beta_sources(MARCH, (10000, 8000))
        # why an account: an analytic line needs one; this one is no center, so no closing reads it
        other = self.env["account.analytic.account"].create({"name": "H5 other", "plan_id": self.plan.id, "company_id": self.beta.company.id})
        self._beta_line(MARCH, -150.0, other, cmc_behavior="fixed", cmc_cost_element_id=self.beta.natures["administration"].id)
        margin = self._beta_margin(MARCH)
        run = self._beta_reconciliation(MARCH, compute=False, margin_run_id=margin.id)
        self._assert_refused(run.action_compute, "150.00", "Not on a product", absent=("BETA-01",))

    def test_full_result_is_the_one_of_the_income_statement(self):
        # FS-0302 §2: two independent sources. If the full result were the direct one plus the inventories, 500 more in the
        # income statement would go unseen
        self._beta_sources(MARCH, (10000, 8000))
        statement = self.env.registry["cmc.income.statement"]
        original = statement._cmc_statement

        def shifted(records, valuation, scheme):
            rows = original(records, valuation, scheme)
            return [{**row, "total": row["total"] + 500.0} if scheme == "full" and row["key"] == "result" else row for row in rows]

        self.patch(statement, "_cmc_statement", shifted)
        self._assert_refused(self._beta_reconciliation(MARCH, compute=False).action_compute, "Unexplained difference of", "500.00")

    def test_commercial_variable_cost_stays_out_of_the_inventories(self):
        # FS-0302 §7.1 step 4 / RF-DC-015: 8,000 of commissions lower both results, not the inventories nor the two sources of a product
        self._beta_book(MARCH, (10000, 8000))
        self._beta_line(MARCH, -8000.0, self.beta.office, "BETA-01", cmc_behavior="variable", cmc_cost_element_id=self.beta.natures["commissions"].id)
        self._beta_valuation(self._beta_costing(MARCH))
        self._beta_margin(MARCH)
        run = self._beta_reconciliation(MARCH)
        self._assert_figures(run, direct_result=2000, full_result=22000, suspended_fixed=20000, unexplained_difference=0)
        self._assert_figures(run.line_ids, closing_variable=60000, difference=0)
        self._assert_totals(self._beta_rows(run, "contribution"), variable_production=300000, inventory_change=-60000, variable_sold=240000,
                            variable_commercial=8000, contribution=152000, fixed=150000, result=2000)

    def test_cents_of_a_periodic_coefficient(self):
        # FS-0302 §2 «riconciliati al centesimo»: 100,000 / 7,000 = 14.285714..., 1,000 units in stock; both results are losses
        self._beta_sources(MARCH, (7000, 6000))
        run = self._beta_reconciliation(MARCH)
        for fname, figure in (("direct_result", -30000), ("full_result", -15714.29), ("suspended_fixed", 14285.71), ("unexplained_difference", 0)):
            self.assertAlmostEqual(run[fname], figure, delta=0.02, msg=fname)


@tagged("post_install", "-at_install")
class TestFs0302Criteria(BetaCase):
    def test_header_declares_the_criteria(self):
        # FS-0302 §11: always, before Compute too
        self._beta_sources(MARCH, (10000, 8000))
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertEqual((run.header_text, run.flow_criterion), ("FIFO · coefficient on actual production", "fifo"))
        run.action_compute()
        self.assertIn("FIFO · coefficient on actual production", self._beta_statement(run).cmc_reclass_json["subtitle"])

    def test_practical_capacity(self):
        # FS-0302 §7.2 / §11: coefficient 100,000 / 12,500 = 8. The idle 20,000 of March is a cost of the period in BOTH results:
        # 10,000 + 2,000 x 8 = 26,000 = 400,000 - 8,000 x 38 - 20,000 - 50,000. Its row informs, it is not added
        march = self._beta_march(capacity="practical")
        self.assertEqual(march.header_text, "FIFO · coefficient on practical capacity")
        self._assert_figures(march, direct_result=10000, full_result=26000, suspended_fixed=16000, unused_capacity=20000, unexplained_difference=0)
        april = self._beta_april(capacity="practical")
        self._assert_figures(april, direct_result=50000, full_result=34000, released_fixed=16000, unused_capacity=36000, unexplained_difference=0)
        rows = self._beta_rows(march | april)
        self._assert_totals(rows, direct_result=60000, full_result=60000, unused_capacity=56000, unexplained_difference=0)
        self.assertEqual(rows["unused_capacity"]["kind"], "info")

    def test_actual_production_leaves_no_unused_capacity(self):
        # FS-0302 §8.2: zero on the actual production
        run = self._beta_march()
        self._assert_figures(run, unused_capacity=0)
        self.assertFalse(self._beta_rows(run).get("unused_capacity", {}).get("total"))

    def test_production_above_the_practical_capacity(self):
        # FS-0302 §11: 15,000 units on 12,500: the 20,000 charged in excess is taken back in the full result, nothing is unexplained
        self._beta_sources(MARCH, (15000, 10000), capacity="practical")
        run = self._beta_reconciliation(MARCH)
        self._assert_figures(run, direct_result=50000, full_result=90000, suspended_fixed=40000, unused_capacity=0, unexplained_difference=0)

    def test_flow_criterion_of_the_valuation(self):
        # FS-0302 §3 / §5.1: inherited from full costing. April sells 9,000, 1,000 units are left at 42.50 (FIFO) or 42.00 (average)
        self._beta_sources(MARCH, (10000, 8000))
        fifo = self._beta_sources(APRIL, (8000, 9000))
        average = self._beta_valuation(fifo.costing, flow_criterion="average")
        for valuation, full, suspended, header in ((fifo.valuation, 22500, 12500, "FIFO"), (average, 22000, 12000, "Weighted average cost")):
            with self.subTest(flow=valuation.flow_criterion):
                run = self._beta_reconciliation(APRIL, valuation_id=valuation.id)
                self._assert_figures(run, direct_result=30000, full_result=full, suspended_fixed=suspended, released_fixed=20000, unexplained_difference=0)
                self.assertEqual(run.header_text, "%s · coefficient on actual production" % header)

    def test_typed_opening_inventory(self):
        # FS-0302 AC-02 in the first period of use: the opening 2,000 units at 40 are typed on the valuation, there is no March
        self._beta_sources(APRIL, (8000, 10000), opening_ids=[(0, 0, {
            "product_id": self.beta.products["BETA-01"].id, "quantity": 2000, "value": 80000, "prime_value": 60000, "variable_value": 60000})])
        run = self._beta_reconciliation(APRIL)
        self._assert_figures(run, direct_result=50000, full_result=30000, released_fixed=20000, suspended_fixed=0, unexplained_difference=0)

    def test_product_sold_from_stock_only(self):
        # FS-0302 §2: a product not made in the month still releases what its opening stock held
        self._beta_product("GAMMA-01", 20.0, 12.0)
        self._beta_sources(MARCH, {"BETA-01": (10000, 10000), "GAMMA-01": (10000, 9000)})
        self._beta_reconciliation(MARCH)
        self._beta_sources(APRIL, {"BETA-01": (10000, 10000), "GAMMA-01": (0, 1000)})
        run = self._beta_reconciliation(APRIL)
        # 50 x 10,000 + 20 x 1,000 - 312,000 - 150,000 = 58,000; the 1,000 units take 5,000 of fixed costs of March
        self._assert_figures(run, direct_result=58000, full_result=53000, released_fixed=5000, suspended_fixed=0, unexplained_difference=0)


@tagged("post_install", "-at_install")
class TestFs0302Statement(BetaCase):
    def test_contribution_statement_cumulated(self):
        # FS-0302 AC-03 + AC-07: over the two months the change of the inventories is zero
        rows = self._beta_rows(self._beta_march() | self._beta_april(), "contribution")
        self._assert_totals(
            rows, revenue=900000, variable_production=540000, inventory_change=0, variable_sold=540000, contribution=360000, fixed=300000, result=60000)

    def test_statement_needs_computed_and_distinct_periods(self):
        # FS-0302 §7.2: a draft has no figures, the same month twice would count its result twice
        march = self._beta_march()
        draft, again = self._beta_reconciliation(APRIL, compute=False), self._beta_reconciliation(MARCH)
        for wrong in (march | draft, march | again):
            with self.assertRaises(UserError):
                self._beta_rows(wrong)

    def test_comparison_with_the_stock_of_odoo(self):
        # FS-0302 §8.3: an informative row, only where the stock bridge gives the value; no effect on the reconciliation
        source = self._beta_sources(MARCH, (10000, 8000))
        if "odoo_value" not in self.env["cmc.inventory.valuation"]._fields:
            self.assertFalse({"odoo_value", "odoo_difference"} & self._beta_rows(self._beta_reconciliation(MARCH)).keys())
            return
        # why written as the engine: the reading of the stock at a date is tested in cmc_full_costing_stock, here only its use
        source.valuation.line_ids.sudo().with_context(cmc_run_state=CMC_RUN_STATE).odoo_value = 70000
        run = self._beta_reconciliation(MARCH)
        rows = self._beta_rows(run)
        self._assert_totals(rows, odoo_value=70000, odoo_difference=10000, full_result=30000, unexplained_difference=0)
        self.assertEqual({rows["odoo_value"]["kind"], rows["odoo_difference"]["kind"]}, {"info"})

    def test_menu(self):
        # FS-0302 §5.1: Controlling > Analysis, for the Direction too
        actions = self.env["ir.actions.act_window"].search([("res_model", "=", "cmc.costing.reconciliation")])
        section = self.env.ref("cmc_base.menu_cmc_sec_analysis")
        menus = self.env["ir.ui.menu"].search([("parent_id", "child_of", section.id)])
        entry = menus.filtered(lambda menu: menu.action and menu.action._name == actions._name and menu.action.id in actions.ids)
        self.assertTrue(entry)
        self.assertLessEqual(set(entry.ids), set(self.env["ir.ui.menu"].with_user(self.beta.users["direction"])._visible_menu_ids()))


@tagged("post_install", "-at_install")
class TestFs0302Security(BetaCase):
    def test_analyst_computes_controller_confirms(self):
        # FS-0302 §3: the origins are confirmed first, by the Controller only
        run = self._beta_march()
        with self.assertRaises(AccessError):
            run.action_cmc_confirm()
        controller = self._beta_as("controller")
        self._assert_refused(run.with_env(controller).action_cmc_confirm, "first: this run depends on it")
        for origin in (run.costing_run_id.closing_run_id, run.costing_run_id, run.valuation_id, run.margin_run_id, run):
            origin.with_env(controller).action_cmc_confirm()
        self.assertEqual(run.cmc_confirmed_by_id, self.beta.users["controller"])

    def test_sources_are_locked_by_the_reconciliation(self):
        # FS-0302 §7.1 / AD-002: a computed reconciliation is reproducible
        run = self._beta_march()
        margin, valuation = run.margin_run_id, run.valuation_id
        for source in (margin, valuation):
            self._assert_refused(source.action_reset_to_draft, run.display_name)
        with self.assertRaises(UserError):
            run.margin_run_id = False
        run.action_reset_to_draft()
        self.assertFalse(run.line_ids)
        self._assert_figures(run, direct_result=0, full_result=0, suspended_fixed=0)
        margin.action_reset_to_draft()
        self.assertEqual(margin.state, "draft")

    def test_nobody_writes_a_result(self):
        # FS-0302 §5.1: the figures are filled in by the system
        run = self._beta_march()
        for role in ("analyst", "controller"):
            record = run.with_user(self.beta.users[role])
            with self.subTest(role=role):
                with self.assertRaises(UserError):
                    record.write({"unexplained_difference": 0.0})
                with self.assertRaises(UserError):
                    record.line_ids.write({"closing_industrial": 1.0})

    def test_direction_reads_only(self):
        # FS-0302 §3: reads the reconciliation, its lines and both statements, changes nothing
        run = self._beta_march().with_user(self.beta.users["direction"])
        self._assert_figures(run, direct_result=10000, full_result=30000)
        self._assert_totals(self._beta_rows(run, "contribution"), result=10000)
        for call in (run.action_reset_to_draft, run.action_cmc_confirm, lambda: run.write({"name": "Mine"}),
                     lambda: self._beta_reconciliation(MARCH, compute=False, user="direction")):
            with self.assertRaises(AccessError):
                call()

    def test_responsible_and_plain_user_have_no_access(self):
        # FS-0302 §3: the results of the company are not in the perimeter of a center
        run = self._beta_march()
        for role in ("responsible", "outsider"):
            user = self.beta.users[role]
            for record in (run, run.line_ids):
                with self.subTest(role=role, model=record._name), self.assertRaises(AccessError):
                    record.with_user(user).read(["company_id"])
            with self.subTest(role=role), self.assertRaises(AccessError):
                self._beta_statement(run, user=role)

    def test_second_company_is_separate(self):
        # FS-0302 §11: same company for the three documents, for the engine and for the reader
        other = self._beta_company("Delta Srl H5", "h5_delta")
        sources = self._beta_sources(MARCH, (10000, 10000), case=other)
        foreign = self._beta_reconciliation(MARCH, case=other)
        self._assert_figures(foreign, direct_result=50000, full_result=50000)
        # Beta has booked nothing: the runs of Delta are not proposed, nor accepted by hand
        run = self._beta_reconciliation(MARCH, compute=False)
        self.assertFalse(run.margin_run_id or run.valuation_id)
        for vals in ({"margin_run_id": sources.margin.id}, {"valuation_id": sources.valuation.id}):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                run.sudo().write(vals)
        for model, record in (("cmc.costing.reconciliation", foreign), ("cmc.costing.reconciliation.line", foreign.line_ids)):
            with self.subTest(model=model):
                self.assertFalse(self._beta_as("controller")[model].search([("id", "in", record.ids)]))
        # and the figures of Beta do not hold those of Delta
        self._assert_figures(self._beta_march(), direct_result=10000, full_result=30000, suspended_fixed=20000)


@tagged("post_install", "-at_install")
class TestFs0302Volume(BetaCase):
    """AD-114: products and inventories are read in groups, never one by one."""

    def _month(self, month, count, produced):
        codes = ["VOL-%s-%02d" % (month, index) for index in range(count)]
        for code in codes:
            self._beta_product(code, 50.0, 30.0)
        self._beta_sources(month, {code: (produced, produced - 10) for code in codes})
        return self._beta_reconciliation(month, compute=False)

    def _queries(self, call):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        call()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def test_queries_do_not_grow_with_the_products(self):
        # RF-DC-013: 40 products cost the queries of 4, to compute and to read; the stock of March adds its 4 products to April
        warm = self._month(FEBRUARY, 2, 2000)
        warm.action_compute()
        self._beta_statement(warm).mapped("cmc_reclass_json")
        small = self._month(MARCH, 4, 1000)
        budget = self._queries(small.action_compute) + QUERY_TOLERANCE
        big = self._month(APRIL, 40, 100)
        self.env.flush_all()
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        self._assert_figures(big, unexplained_difference=0)
        self.assertGreaterEqual(len(big.line_ids), 40)
        small_statement, big_statement = self._beta_statement(small), self._beta_statement(big)
        budget = self._queries(lambda: small_statement.cmc_reclass_json) + QUERY_TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big_statement.cmc_reclass_json
