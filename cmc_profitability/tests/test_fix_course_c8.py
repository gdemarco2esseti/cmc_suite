"""Fix pre-course, lane C8 (cmc_profitability): F22, F23, F24, M16, M99, M100, M101, M103, M104, M105.

Sources: video-guide/cmc/corso/ADR_fix.md (AD-123, AD-124, M-rows), DISPATCH_fix.md section 1 (K1, K3) and section 3 "C8",
schede/cmc_profitability.md anomalies A1..A12. Main fixture: common.py (March 2027, GL revenue 3500, ledger 2105,
ABC assigned 1945, unassigned 160, off-invoice freight C1 -60 / rebate C3 -40).

CONTRACT pinned here (names fixed for the model-dev / view-dev of C8)
- F22: the engine keeps ``unassigned_cost`` with the natural sign (ledger - assigned, negative = cost left
  unassigned, -160 here); the cockpit alert ``profitability.unassigned`` fires when it is < 0 and shows |amount|.
- F23 (AD-123 dedup): every window action on profit results (facts, customers, whale, quadrants, waterfall, products,
  channels, suppliers, SBU) opens grouped by run (context ``group_by`` starting with ``run_id``) or with a default
  search filter that groups by ``run_id`` / restricts the ``run_id``: results of two runs are never summed.
  ``cmc.profit.run.action_cmc_open_whale()`` -> act_window on ``cmc.profit.customer`` limited to the ranked
  customers (rank > 0) of THAT run.
- F24: ``action_cmc_generate_direct_costing(dimension)`` names the statement with the translated label of the
  dimension (product / customer / segment), never the technical key; a second call for the same run and dimension
  returns the statement already generated (no duplicate). ``cmc.transfer.charge`` market / negotiated price <= 0:
  the UserError carries the translated selection label as is (no ``.lower()`` of the English source).
- M16: a draft unit cost version -> UserError saying the version is "not approved" (never "not computed").
- M99 (K3 / AD-124): ``ledger_cost`` reads the analytic cost base ``_cmc_cost_base_domain()``: the analytic line of
  a customer invoice (revenue) never lowers it.
- M100: without ``unit_cost_driver_id`` every sold product is in ``missing_cost_product_ids``.
- M101: run inputs ``whatif_surcharge`` / ``whatif_min_order_amount`` (Float, editable on a computed run:
  ``_cmc_editable_when_done``), customer ``whatif_profit`` (non-stored compute = customer_profit + surcharge x posted
  out_invoice of the span with untaxed amount < min (0 = all), same figures as ``_cmc_whatif_surcharge``; one grouped
  read per run, never per row); run ``reconciliation_gl_revenue`` / ``reconciliation_difference`` (non-stored, =
  ``_cmc_reconciliation()`` "gl_revenue" / "difference").
- M103 (approved, Marn-Rosiello pocket price): customer M1 = ``pocket_amount`` + ``variable_cost``; M2..M4,
  economic profit, whale, quadrants, channels and the run ``contribution_total`` / ``operating_profit`` follow;
  ``revenue`` stays the invoice revenue (GL reconciliation).
- M104: with ``fin_analysis_id`` the SBU ``capital_key`` must sum to 100 (+-0.01) -> else UserError at Compute,
  nothing written. Without a financial analysis the keys are not used.
- M105: run output ``abc_coverage_pct`` (Float, stored, readonly, declared output) = months of the ABC run span /
  months of the run span x 100 (0 without ABC run): below 100 the form warns that the ABC covers part of the span.
"""

from datetime import date

from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .common import D_FROM, D_MID, D_TO, ProfitCase

RESULT_ACTIONS = (
    "cmc_profitability.action_cmc_profit_fact",
    "cmc_profitability.action_cmc_profit_customer",
    "cmc_profitability.action_cmc_profit_whale",
    "cmc_profitability.action_cmc_profit_quadrant",
    "cmc_profitability.action_cmc_profit_waterfall_customer",
    "cmc_profitability.action_cmc_profit_product",
    "cmc_profitability.action_cmc_profit_channel",
    "cmc_profitability.action_cmc_profit_supplier",
    "cmc_profitability.action_cmc_profit_sbu",
)


def _first_group_by(value):
    if isinstance(value, str):
        value = [value]
    return (value or [""])[0].split(":")[0]


@tagged("post_install", "-at_install")
class TestFixCourseC8(ProfitCase):
    # ---- F22 -----------------------------------------------------------------

    def test_f22_engine_and_dashboard_agree_on_sign(self):
        # F22: a real run leaves 160 unassigned (stored -160): the cockpit must warn about it, amount 160
        run = self._run()
        self.assertAlmostEqual(run.unassigned_cost, -160.0)
        data = self.env["cmc.cockpit"].with_user(self.cmc_user).get_dashboard_data({"kind": "month", "ref": D_MID.isoformat()})
        alert = next((a for a in data["alerts"] if a["key"] == "profitability.unassigned"), None)
        self.assertTrue(alert, "the unassigned cost of a real run must raise the cockpit alert")
        self.assertAlmostEqual(alert["amount"], 160.0, places=2)
        self.assertEqual([list(term) for term in alert["domain"]], [["id", "=", run.id]])

    # ---- F23 -----------------------------------------------------------------

    def _groups_by_run(self, xmlid):
        action = self.env["ir.actions.actions"]._for_xml_id(xmlid)
        ctx = action.get("context") or {}
        if isinstance(ctx, str):
            ctx = safe_eval(ctx, {"uid": self.env.uid, "context": {}, "active_id": False, "active_ids": []})
        if _first_group_by(ctx.get("group_by")) == "run_id":
            return True
        search_view = action.get("search_view_id")
        if isinstance(search_view, (list, tuple)):
            search_view = search_view[0]
        arch = self.env[action["res_model"]].get_view(search_view or None, "search")["arch"]
        filters = {node.get("name"): node for node in etree.fromstring(arch).iter("filter")}
        for key, value in ctx.items():
            node = filters.get(key[len("search_default_"):]) if key.startswith("search_default_") and value else None
            if node is None:
                continue
            fctx = safe_eval(node.get("context") or "{}", {"uid": self.env.uid, "context": {}})
            if _first_group_by(fctx.get("group_by")) == "run_id" or "run_id" in (node.get("domain") or ""):
                return True
        return False

    def test_f23_result_actions_never_sum_across_runs(self):
        # F23 / AD-123: lists and graphs of results open grouped by run (or on one run), never summed over runs
        not_grouped = [xmlid for xmlid in RESULT_ACTIONS if not self._groups_by_run(xmlid)]
        self.assertEqual(not_grouped, [])

    def test_f23_whale_opened_from_the_run(self):
        # F23: the whale curve opened from a run shows that run's ranked customers only (as the CMC user)
        run = self._run()
        self._run(name="WP09 March bis")
        action = run.with_user(self.cmc_user).action_cmc_open_whale()
        self.assertEqual(action["res_model"], "cmc.profit.customer")
        shown = self.env["cmc.profit.customer"].with_user(self.cmc_user).search(action["domain"])
        self.assertEqual(shown, run.customer_ids.filtered(lambda r: r.rank > 0))
        self.assertEqual(len(shown), 3)

    # ---- F24 -----------------------------------------------------------------

    def test_f24_direct_costing_name_uses_translated_dimension(self):
        # F24: the statement name carries the translated label of the dimension, not the technical key
        fields_it = self.env["ir.model.fields"].with_context(lang="it_IT")
        self.assertEqual(fields_it._get("cmc.profit.customer", "segment_value_id").field_description, "Segmento",
                         "guard: it_IT must be loaded with the cmc_profitability translations")
        run = self._run()
        expected = {"product": "prodotto", "customer": "cliente", "segment": "segmento"}
        for dimension, label in expected.items():
            with self.subTest(dimension=dimension):
                name = run.with_context(lang="it_IT").action_cmc_generate_direct_costing(dimension=dimension).name.lower()
                self.assertIn(label, name)
                self.assertNotIn("by %s" % dimension, name)
                self.assertNotIn("per %s" % dimension, name)

    def test_f24_direct_costing_reused_on_second_click(self):
        # F24: a second click on the same run and dimension reopens the statement, never a duplicate
        run = self._run().with_user(self.cmc_user)
        first = run.action_cmc_direct_costing_product()
        second = run.action_cmc_direct_costing_product()
        self.assertEqual(first["res_id"], second["res_id"])
        other = run.action_cmc_direct_costing_customer()
        self.assertNotEqual(other["res_id"], first["res_id"], "another dimension is another statement")
        statements = self.env["cmc.direct.costing"].search_count([
            ("company_id", "=", self.company.id), ("date_from", "=", D_FROM), ("date_to", "=", D_TO),
        ])
        self.assertEqual(statements, 2, "one statement per run and dimension")

    def test_f24_statement_linked_to_run_and_refreshed_after_recompute(self):
        # F24 / punto 13: the statement is tied to its run (profit_run_id) and a recompute never leaves stale figures
        run = self._run()
        dc = run.action_cmc_generate_direct_costing(dimension="product")
        self.assertEqual(dc.profit_run_id, run)
        revenue = sum(dc.line_ids.mapped("revenue"))
        run.action_reset_to_draft()
        self._invoice(self.c2, [(self.p1, 1, 500.0, 0.0)], date(2027, 3, 20), user=self.salesperson_2)
        run.action_compute()
        again = run.action_cmc_generate_direct_costing(dimension="product")
        self.assertEqual(again, dc)
        self.assertAlmostEqual(sum(dc.line_ids.mapped("revenue")), revenue + 500.0)
        self.assertAlmostEqual(dc.operating_result, run.operating_profit)
        self.assertEqual(self.env["cmc.direct.costing"].search_count([("profit_run_id", "=", run.id)]), 1)

    # ---- M16 -----------------------------------------------------------------

    def test_m16_draft_cost_version_message(self):
        # M16: a version is approved, not computed: the user reads "not approved"
        self.version.action_reset_to_draft()
        run = self._run(compute=False, env=self.env(user=self.cmc_user))
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        message = str(caught.exception)
        self.assertIn("not approved", message)
        self.assertNotIn("not computed", message)
        self.assertEqual(run.state, "draft")

    # ---- M99 -----------------------------------------------------------------

    def test_m99_invoice_with_analytic_does_not_lower_ledger_cost(self):
        # M99 / AD-124: revenue with an analytic distribution is not cost: the ledger cost base stays 2105
        move = self.env["account.move"].with_company(self.company).create({
            "move_type": "out_invoice", "partner_id": self.c2.id, "invoice_date": D_MID, "date": D_MID,
            "invoice_user_id": self.salesperson_2.id, "journal_id": self.company_data["default_journal_sale"].id,
            "invoice_line_ids": [Command.create({
                "product_id": self.p1.id, "quantity": 5.0, "price_unit": 100.0, "account_id": self.revenue_account.id,
                "tax_ids": [Command.clear()], "analytic_distribution": {str(self.z.id): 100},
            })],
        })
        move.action_post()
        self.assertTrue(self.env["account.analytic.line"].search_count([("move_line_id.move_id", "=", move.id)]),
                        "guard: the invoice produced an analytic line")
        run = self._run(compute=False, env=self.env(user=self.cmc_user))
        run.action_compute()
        self.assertRecordValues(run, [{"state": "done", "ledger_cost": -2105.0, "assigned_cost": -1945.0, "unassigned_cost": -160.0}])

    # ---- M100 ----------------------------------------------------------------

    def test_m100_missing_cost_reported_without_driver(self):
        # M100: without a unit cost driver no product is costed: every sold product is reported, M1 = revenue
        run = self._run(unit_cost_driver_id=False)
        self.assertEqual(run.missing_cost_product_ids, self.p1 | self.p2)
        self.assertAlmostEqual(run.variable_cost_total, 0.0)

    # ---- M101 ----------------------------------------------------------------

    def test_m101_whatif_surcharge_fields(self):
        # M101: the surcharge what-if is usable from the run (computed run, CMC user), same figures as the engine
        run = self._run()
        as_user = run.with_user(self.cmc_user)
        as_user.write({"whatif_surcharge": 50.0})
        profit = {row.partner_id: row.whatif_profit for row in as_user.customer_ids}
        self.assertEqual({p.id: v for p, v in profit.items() if p}, run._cmc_whatif_surcharge(50.0))
        self.assertEqual((profit[self.c1], profit[self.c2], profit[self.c3]), (540.0, 350.0, -240.0))
        as_user.write({"whatif_min_order_amount": 600.0})
        as_user.customer_ids.invalidate_recordset(["whatif_profit"])
        profit = {row.partner_id: row.whatif_profit for row in as_user.customer_ids}
        self.assertEqual((profit[self.c1], profit[self.c2], profit[self.c3]), (490.0, 300.0, -240.0))
        self.assertAlmostEqual(self._customer(run, self.c3).customer_profit, -290.0, msg="a what-if never writes the results")

    def _whatif_rows(self, run, count):
        partners = self.env["res.partner"].create([{"name": "WP09 whatif %s" % i, "is_company": True} for i in range(count)])
        # why sentinel + sudo: results are written by Compute only; this is a volume fixture for the reader
        Customer = self.env["cmc.profit.customer"].with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        Customer.create([{"run_id": run.id, "partner_id": p.id, "revenue": 100.0, "customer_profit": 10.0} for p in partners])
        return run.customer_ids

    def test_m101_whatif_profit_cost_independent_of_rows(self):
        # M101 / AD-114: whatif_profit is read by the customer list: 60 rows cost the queries of 3, not one per row
        small = self._run(name="WP09 whatif small")
        big = self._run(name="WP09 whatif big")
        small.write({"whatif_surcharge": 10.0})
        big.write({"whatif_surcharge": 10.0})
        small_rows = self._whatif_rows(small, 0)
        big_rows = self._whatif_rows(big, 60)
        self.assertGreater(len(big_rows), 60)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small_rows.mapped("whatif_profit")
        budget = self.cr.sql_log_count - start + 2
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big_rows.mapped("whatif_profit")

    def test_m101_reconciliation_fields(self):
        # M101 / AD-111: the revenue reconciliation is visible on the run: a back-dated posting is a difference
        run = self._run()
        self._invoice(self.c2, [(self.p1, 1, 50.0, 0.0)], date(2027, 3, 20), user=self.salesperson_2)
        run.invalidate_recordset()
        as_user = run.with_user(self.cmc_user)
        self.assertAlmostEqual(as_user.reconciliation_gl_revenue, 3550.0)
        self.assertAlmostEqual(as_user.reconciliation_difference, 50.0)
        self.assertAlmostEqual(as_user.revenue_total, 3500.0)

    # ---- M103 ----------------------------------------------------------------

    def test_m103_m1_starts_from_pocket_revenue(self):
        # M103 (Marn-Rosiello): off-invoice elements reduce the net revenue; M1 = pocket + variable cost
        run = self._run()
        for row in run.customer_ids:
            self.assertAlmostEqual(row.contribution_margin, row.pocket_amount + row.variable_cost, msg=row.partner_id.display_name)
        off_invoice = sum(run.customer_ids.mapped("off_invoice_amount"))
        self.assertAlmostEqual(off_invoice, -100.0)
        self.assertAlmostEqual(run.contribution_total, run.revenue_total + off_invoice + run.variable_cost_total)
        self.assertAlmostEqual(run.contribution_total, sum(run.customer_ids.mapped("contribution_margin")))
        self.assertAlmostEqual(run.revenue_total, run.gl_revenue, msg="the invoice revenue still reconciles to the GL")

    def test_m103_without_price_elements_unchanged(self):
        # M103: no off-invoice element -> pocket = invoice revenue, the historical figures hold
        run = self._run(elements=False)
        self.assertRecordValues(run, [{"contribution_total": 2140.0, "operating_profit": 395.0}])

    # ---- M104 ----------------------------------------------------------------

    def _fin_analysis(self):
        fin = self.env["cmc.fin.analysis"].create({"name": "WP09 fin", "company_id": self.company.id, "year_from": 2026, "year_to": 2027})
        fin.action_compute()
        return fin

    def test_m104_capital_keys_must_sum_to_100(self):
        # M104: the capital keys split the financial analysis capital: 60 + 30 leaves 10% of it nowhere
        run = self._run(compute=False, fin_analysis_id=self._fin_analysis().id, sbu_line_ids=[
            Command.create({"sbu_value_id": self.sbu_a.id, "capital_key": 60.0}),
            Command.create({"sbu_value_id": self.sbu_b.id, "capital_key": 30.0}),
        ])
        with self.assertRaises(UserError):
            run.with_user(self.cmc_user).action_compute()
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.sbu_ids)

    def test_m104_capital_keys_at_100_compute(self):
        # M104: 33.33 + 66.67 = 100 within the tolerance
        run = self._run(fin_analysis_id=self._fin_analysis().id, sbu_line_ids=[
            Command.create({"sbu_value_id": self.sbu_a.id, "capital_key": 33.33}),
            Command.create({"sbu_value_id": self.sbu_b.id, "capital_key": 66.67}),
        ])
        self.assertEqual(run.state, "done")

    # ---- M105 ----------------------------------------------------------------

    def test_m105_abc_coverage_of_the_span(self):
        # M105: a March ABC run inside a Q1 profitability run covers 1 month of 3 -> warned via the coverage
        quarter = self._run(name="WP09 Q1", date_from=date(2027, 1, 1), date_to=D_TO)
        self.assertAlmostEqual(quarter.abc_coverage_pct, 100.0 / 3, places=2)
        month = self._run(name="WP09 March full")
        self.assertAlmostEqual(month.abc_coverage_pct, 100.0, places=2)
        self.assertAlmostEqual(self._run(name="WP09 no ABC", abc_run_id=False, without_service_costs=True).abc_coverage_pct, 0.0)

    def test_m105_coverage_reset_with_the_run(self):
        # M105 / AD-125: the coverage is an output of Compute, cleared by Reset
        run = self._run(name="WP09 Q1", date_from=date(2027, 1, 1), date_to=D_TO)
        run.action_reset_to_draft()
        self.assertAlmostEqual(run.abc_coverage_pct, 0.0)
        self.assertIn("abc_coverage_pct", run._cmc_output_fields)


@tagged("post_install", "-at_install")
class TestFixCourseC8TransferMessage(TransactionCase):
    """F24: the transfer price message keeps the translated selection label (it_IT loaded in the DB)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "C8 TP"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        plan = (
            cls.env["account.analytic.plan"]
            .search([("parent_id", "=", False)])
            .filtered(lambda p: p._column_name() == "account_id")[:1]
        )
        element = cls.env["cmc.cost.element"].create({"name": "C8 sal", "code": "C8TPS", "company_id": cls.company.id})
        Account = cls.env["account.analytic.account"]
        cls.it = Account.create({"name": "C8 IT", "plan_id": plan.id, "cmc_center_type": "auxiliary", "company_id": cls.company.id})
        cls.z = Account.create({"name": "C8 Z", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.hours = cls.env["cmc.cost.driver"].create({"name": "C8 hours", "code": "C8H", "measure_type": "duration",
                                                       "company_id": cls.company.id})
        cls.env["account.analytic.line"].create({
            "name": "c8 tp", "account_id": cls.it.id, "amount": -1000.0, "company_id": cls.company.id,
            "cmc_cost_element_id": element.id, "cmc_behavior": "fixed", "date": D_MID,
        })
        cls.cmc_user = new_test_user(cls.env, login="c8_tp_user", groups="base.group_user,cmc_base.group_cmc_user",
                                     company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)], lang="it_IT")

    def test_f24_price_message_keeps_translated_label(self):
        # F24: "Il prezzo market price deve essere positivo." -> the Italian label of the criterion, as it is
        label = dict(self.env["cmc.transfer.charge"].with_context(lang="it_IT")._fields["criterion"]._description_selection(
            self.env(context=dict(self.env.context, lang="it_IT"))))["market"]
        self.assertEqual(label, "Prezzo di mercato", "guard: it_IT must be loaded with the cmc_profitability translations")
        env = self.env(user=self.cmc_user, context=dict(self.env.context, lang="it_IT"))
        run = env["cmc.transfer.charge"].create({
            "name": "C8 chargeback", "company_id": self.company.id, "date_from": D_FROM, "date_to": D_TO,
            "provider_id": self.it.id, "driver_id": self.hours.id, "criterion": "market", "market_price": 0.0,
            "line_ids": [Command.create({"receiver_id": self.z.id, "quantity": 10.0})],
        })
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        message = str(caught.exception).lower()
        self.assertNotIn("market price", message)
        self.assertIn("prezzo di mercato", message)
