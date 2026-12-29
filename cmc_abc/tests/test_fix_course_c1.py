"""C1 fix delivery (pre-course anomalies) - cmc_abc engine, ABM and UI contract.

Sources: video-guide/cmc/corso/ADR_fix.md (AD-124, AD-126, AD-127, F09, F11, M21-M28, M129) and
DISPATCH_fix.md §1 (K3, K4, K5, K7, K11) / §3 C1.

CONTRACT (names fixed here for the C1 model-dev, the shared ones come from §1)
- ``cmc.abc.run.compute_warning`` Text, readonly, in ``_cmc_output_fields`` (reset -> False): the warnings of the
  last Compute, one per line. It carries:
  - M21 / K4: the ``warning`` of ``_cmc_split_semi_variable`` (semi-variable costs without a cost function,
    treated as fixed: names the centers);
  - M25: the volume driver of the traditional comparison has no facts in the period (names the driver);
  - M28: an edge whose ``driver_id`` differs from the ``driver_id`` of its sending activity (names the activity).
- M21 / K4: the resource pools split semi-variable rows with ``_cmc_split_semi_variable``: variable = v x Q of the
  driver facts of the center in the month, fixed = the rest (flows ``resource`` carry the split).
- M22 / K5: a dated ABC run covers whole months (``is_whole_months``): ValidationError otherwise; undated stays legal.
- M129: Compute publishes the rates for EVERY month of the run (date = first of each month), same value.
- AD-124 / K3: ``_cmc_ledger_domains`` applies ``_cmc_cost_base_domain()``: a revenue line on a resource center
  never enters the pools.
- K7 (adopted from B2): ``cmc.rate._cmc_rate_holder_models()`` lists ``cmc.abc.activity`` and ``cmc.abc.resource``.
- F11: ``cmc.abm.initiative.manual_saving`` Boolean ("Manual amount"). Off: ``expected_annual_saving`` always
  follows baseline x reduction %. On: the typed amount is kept.
- M23 / K11: ``simple_payback`` -> None with saving <= 0; ``benefit_status`` gains ``not_assessable``
  (expected saving <= 0 with a review run).
- F09: the cmc_base analytic line form and list expose ``cmc_activity_id``.
- M24: a menu opens ``action_cmc_abm_benchmark_line``.
- M25: in the run form ``output_measure_id`` is required when ``traditional_basis == 'rate'``.
"""

from datetime import date

from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models import cmc_utils

from .abc2_common import D_FROM, D_MID, D_TO, Abc2Case
from .abm_common import AbmCase

TOLERANCE = 5


@tagged("post_install", "-at_install")
class TestFixCourseC1AbcEngine(Abc2Case):
    # ---- M21 / K4: semi-variable pools ------------------------------------

    def _semi_variable_run(self, suffix, with_function):
        """Center W (only a semi-variable 1000 line), resource 100 % to SETUP, SETUP -> P1."""
        env = self.env_a
        semi = env["cmc.cost.element"].create(
            {"name": "C1 energy %s" % suffix, "code": "C1SEMI%s" % suffix, "company_id": self.company_a.id}
        )
        center = self._center(env, "C1 W %s" % suffix, self.company_a)
        resource = env["cmc.abc.resource"].create({
            "name": "C1 energy %s" % suffix, "code": "C1R%s" % suffix, "center_id": center.id,
            "cost_element_ids": [(6, 0, semi.ids)], "driver_basis": "percent",
        })
        self._cost(env, center, 1000, semi, "semi_variable")
        if with_function:
            env["cmc.cost.function"].create({
                "name": "C1 energy fn %s" % suffix, "company_id": self.company_a.id, "center_id": center.id,
                "element_id": semi.id, "driver_id": self.mhours.id, "behavior": "semi_variable",
                "fixed_amount": 0.0, "variable_rate": 2.0,
            }).action_approve()  # FS-0102 (lotto E3)
            # actual fact of the center driver in the month (AD-105: monthly bucket on the 1st)
            env["cmc.measure.quantity"].create({
                "driver_id": self.mhours.id, "date": D_FROM, "company_id": self.company_a.id,
                "center_id": center.id, "quantity": 100.0,
            })
        run = self._main_run(
            name="C1 semi %s" % suffix, trace_direct=False, output_measure_id=False,
            resource_lines=[{"resource_id": resource.id, "activity_id": self.setup.id, "percent": 100}],
            edges=[{"activity_id": self.setup.id, "cost_object_id": self.obj_p1.id, "driver_id": self.setups.id, "driver_qty": 1}],
            capacity=[],
        )
        return run, resource, center

    def test_m21_semi_variable_pool_split_with_cost_function(self):
        # M21 / AD-126 / K4: semi-variable 1000, function v = 2 x Q 100 -> variable 200, fixed 800 (no longer all fixed)
        run, resource, _center = self._semi_variable_run("F", with_function=True)
        flow = run.flow_ids.filtered(lambda f: f.stage == "resource" and f.source_resource_id == resource)
        self.assertAlmostEqual(sum(flow.mapped("variable_amount")), 200.0, places=2)
        self.assertAlmostEqual(sum(flow.mapped("fixed_amount")), 800.0, places=2)
        self.assertRecordValues(self._act(run, self.setup), [{"fixed_cost": 800.0, "variable_cost": 200.0}])
        self.assertFalse(run.compute_warning)

    def test_m21_semi_variable_without_function_warns(self):
        # M21 / AD-126 / K4: no cost function -> whole cost fixed AND an explicit warning naming the center
        run, resource, center = self._semi_variable_run("N", with_function=False)
        flow = run.flow_ids.filtered(lambda f: f.stage == "resource" and f.source_resource_id == resource)
        self.assertAlmostEqual(sum(flow.mapped("fixed_amount")), 1000.0, places=2)
        self.assertAlmostEqual(sum(flow.mapped("variable_amount")), 0.0, places=2)
        self.assertTrue(run.compute_warning, "a semi-variable cost treated as fixed must be told to the user")
        self.assertIn(center.name, run.compute_warning)

    def test_m21_warning_reset_with_the_run(self):
        # M21 / AD-125: the warning is an output of the run, cleared by Reset to draft
        run, _resource, _center = self._semi_variable_run("R", with_function=False)
        self.assertTrue(run.compute_warning)
        run.action_reset_to_draft()
        self.assertFalse(run.compute_warning)

    # ---- M22 / K5: whole months --------------------------------------------

    def test_m22_run_from_mid_month_refused(self):
        # M22 / AD-127: costs at the exact date and monthly facts would cover different spans
        with self.assertRaises(ValidationError):
            self._main_run(compute=False, name="C1 mid month", date_from=D_MID, date_to=D_TO)

    def test_m22_run_to_mid_month_refused(self):
        # M22 / AD-127: the end of the run must be the end of a month too
        with self.assertRaises(ValidationError):
            self._main_run(compute=False, name="C1 mid month end", date_from=D_FROM, date_to=date(2027, 3, 20))

    def test_m22_whole_months_and_undated_runs_accepted(self):
        # M22 / AD-127: whole months (one or more) and undated runs stay legal
        quarter = self._main_run(compute=False, name="C1 quarter", date_from=D_FROM, date_to=date(2027, 5, 31))
        undated = self._main_run(compute=False, name="C1 undated", date_from=False, date_to=False)
        self.assertEqual((quarter.state, undated.state), ("draft", "draft"))

    # ---- M25 / M28: warnings of the Compute ---------------------------------

    def test_m25_volume_driver_without_facts_warns(self):
        # M25: the traditional comparison on a volume driver with no facts used to fail in silence
        empty = self._driver(self.env_a, "C1NOFACT", "transaction", kind="statistical")
        run = self._main_run(name="C1 no facts", traditional_basis="volume", traditional_driver_id=empty.id)
        self.assertEqual(run.state, "done")
        self.assertFalse(any(run.result_ids.mapped("traditional_cost")))
        self.assertTrue(run.compute_warning)
        self.assertIn(empty.name, run.compute_warning)

    def test_m28_edge_driver_differs_from_activity_driver_warns(self):
        # M28: SETUP is measured in setups; an edge counted in machine hours is incoherent and must be flagged
        edges = self._edges()
        for edge in edges:
            if edge.get("activity_id") == self.setup.id and edge.get("cost_object_id") == self.obj_p1.id:
                edge["driver_id"] = self.mhours.id
        run = self._main_run(name="C1 wrong driver", edges=edges)
        self.assertTrue(run.compute_warning)
        self.assertIn(self.setup.name, run.compute_warning)

    def test_m28_coherent_network_has_no_warning(self):
        # M28: the main fixture is coherent (edge driver = activity driver): no false alarm
        run = self._main_run(name="C1 coherent")
        self.assertFalse(run.compute_warning)

    # ---- M129: rates for every month ---------------------------------------

    def test_m129_quarter_run_publishes_every_month(self):
        # M129: a quarterly ABC run gives a rate for each of its 3 months (target costing dated in May found nothing)
        run = self._main_run(name="C1 quarter", date_from=D_FROM, date_to=date(2027, 5, 31))
        rates = self.env["cmc.rate"].search([
            ("origin_model", "=", "cmc.abc.run"), ("origin_id", "=", run.id), ("holder_model", "=", "cmc.abc.activity"),
            ("holder_id", "=", self.mach.id), ("component", "=", "total"),
        ])
        self.assertEqual(sorted(rates.mapped("date")), [date(2027, 3, 1), date(2027, 4, 1), date(2027, 5, 1)])
        self.assertEqual(len(set(rates.mapped("value"))), 1, "the run rate is the same in every month")
        self.assertAlmostEqual(rates[0].value, self._act(run, self.mach).rate, places=4)
        unit = self.env["cmc.rate"].search([
            ("origin_model", "=", "cmc.abc.run"), ("origin_id", "=", run.id), ("holder_model", "=", "cmc.cost.object"),
            ("holder_id", "=", self.obj_p1.id), ("component", "=", "total"),
        ])
        self.assertEqual(len(unit), 3)

    # ---- AD-124 / K3: cost base --------------------------------------------

    def test_ad124_revenue_on_resource_center_not_in_pool(self):
        # AD-124 / K3: a revenue line (+5000, unclassified) on center Z must not net the R1 salaries pool
        self._cost(self.env_a, self.z, -5000, self.sal, False)
        run = self._main_run(name="C1 revenue")
        self.assertAlmostEqual(run.total_resource_cost, 16500.0, places=2)
        self.assertAlmostEqual(self._res(run, self.obj_p1).amount, 7758.0, places=2)

    # ---- K7: holder registry -----------------------------------------------

    def test_k7_abc_holders_registered(self):
        # K7 / AD-120: ABC activities and resources are rate holders, or the B2 constraint rejects ABC/ABB rates
        registry = getattr(self.env["cmc.rate"], "_cmc_rate_holder_models", None)
        self.assertTrue(registry, "K7 registry _cmc_rate_holder_models missing on cmc.rate")
        models_ = dict(registry())
        self.assertIn("cmc.abc.activity", models_)
        self.assertIn("cmc.abc.resource", models_)

    # ---- access cost: semi-variable split does not grow with the pools -------

    def _semi_volume_run(self, n):
        company = self.env["res.company"].create({"name": "CMC C1 semi volume %s" % n})
        env = self._company_env(company)
        semi = env["cmc.cost.element"].create({"name": "C1 vol semi", "code": "C1VSEMI", "company_id": company.id})
        hours = self._driver(env, "C1VH", "duration", level="unit", company=company)
        process = env["cmc.abc.activity"].create({"name": "C1 vol process", "code": "C1VP", "node_type": "process"})
        mach = self._activity("C1 vol machines", "C1VM", process, "unit", hours, env=env)
        centers = env["account.analytic.account"].create([
            {"name": "C1 vol W %s-%s" % (n, i), "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": company.id}
            for i in range(n)
        ])
        resources = env["cmc.abc.resource"].create([
            {"name": "C1 vol R %s" % i, "code": "C1VR%s" % i, "center_id": c.id, "cost_element_ids": [(6, 0, semi.ids)]}
            for i, c in enumerate(centers)
        ])
        env["account.analytic.line"].create([
            {"name": "semi", "account_id": c.id, "amount": -100.0, "company_id": company.id, "date": D_MID,
             "cmc_cost_element_id": semi.id, "cmc_behavior": "semi_variable"}
            for c in centers
        ])
        env["cmc.cost.function"].create([
            {"name": "C1 vol fn %s" % i, "company_id": company.id, "center_id": c.id, "element_id": semi.id,
             "driver_id": hours.id, "behavior": "semi_variable", "variable_rate": 1.0}
            for i, c in enumerate(centers)
        ]).action_approve()  # FS-0102 (lotto E3)
        env["cmc.measure.quantity"].create([
            {"driver_id": hours.id, "date": D_FROM, "company_id": company.id, "center_id": c.id, "quantity": 10.0}
            for c in centers
        ])
        product = self.env["product.product"].create({"name": "C1 vol P %s" % n})
        obj = env["cmc.cost.object"]._cmc_ensure_objects(product, company=company)
        return env["cmc.abc.run"].create({
            "name": "C1 semi volume %s" % n, "company_id": company.id, "date_from": D_FROM, "date_to": D_TO,
            "resource_line_ids": [(0, 0, {"resource_id": r.id, "activity_id": mach.id, "percent": 100}) for r in resources],
            "line_ids": [(0, 0, {"activity_id": mach.id, "cost_object_id": obj.id, "driver_id": hours.id, "driver_qty": 1})],
        }), mach

    def test_m21_split_query_count_independent_of_pools(self):
        # M21 / K4 / AD-114: 30 semi-variable pools cost the same queries as 3 (one function search + one fact group)
        small, _mach = self._semi_volume_run(3)
        big, mach = self._semi_volume_run(30)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.action_compute()
        self.env.flush_all()
        budget = self.cr.sql_log_count - start + TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
            self.env.flush_all()
        # each pool 100 = variable 1 x 10 + fixed 90
        self.assertRecordValues(self._act(big, mach), [{"variable_cost": 300.0, "fixed_cost": 2700.0}])


@tagged("post_install", "-at_install")
class TestFixCourseC1Abm(AbmCase):
    def setUp(self):
        super().setUp()
        self.baseline = self._main_run()

    def _initiative(self, **vals):
        return self.env_a["cmc.abm.initiative"].create({
            "name": "C1 automate inspection", "activity_id": self.qc.id, "project_type": "reduce",
            "baseline_run_id": self.baseline.id, "expected_driver_reduction": 40.0, "one_time_cost": 6000.0, **vals,
        })

    def _review(self):
        return self._main_run(name="C1 review", resource_lines=self._lines_with(mach=58, qc=12), edges=self._edges_qc(2, 1))

    def test_f11_saving_follows_the_reduction(self):
        # F11: without "manual amount" the saving is baseline x reduction, recomputed when the reduction changes
        initiative = self._initiative()
        self.assertAlmostEqual(initiative.expected_annual_saving, 12000.0, places=2)
        initiative.expected_driver_reduction = 50.0
        self.assertAlmostEqual(initiative.expected_annual_saving, 15000.0, places=2)
        self.assertAlmostEqual(initiative.payback_years, 0.4, places=4)

    def test_f11_saving_follows_a_baseline_change(self):
        # F11: a new baseline run recomputes the saving too (April QC 9999 x 12 x 40 %)
        initiative = self._initiative()
        initiative.baseline_run_id = self._april_run()
        self.assertAlmostEqual(initiative.expected_annual_saving, 9999.0 * 12 * 0.4, places=2)

    def test_f11_manual_amount_is_kept(self):
        # F11: with the "manual amount" flag the typed saving survives reduction and baseline changes
        initiative = self._initiative(one_time_cost=583300.0, manual_saving=True, expected_annual_saving=808291.0)
        initiative.expected_driver_reduction = 50.0
        self.assertEqual(initiative.expected_annual_saving, 808291.0)
        self.assertAlmostEqual(initiative.payback_years, 0.72165, places=4)

    def test_f11_unticking_manual_amount_recomputes(self):
        # F11: back to automatic, the saving follows the reduction again
        initiative = self._initiative(manual_saving=True, expected_annual_saving=5000.0)
        initiative.manual_saving = False
        self.assertAlmostEqual(initiative.expected_annual_saving, 12000.0, places=2)

    def test_m23_payback_not_computable_without_saving(self):
        # M23 / K11: no saving -> payback None (n.c.), never 0 that reads as an immediate return
        self.assertIsNone(cmc_utils.simple_payback(6000.0, 0.0))
        self.assertIsNone(cmc_utils.simple_payback(6000.0, -10.0))

    def test_m23_benefit_not_assessable_without_expected_saving(self):
        # M23: expected saving 0 and a review that saves 9600 -> "not assessable", not "partially realized" at 0 %
        initiative = self._initiative(expected_driver_reduction=0.0, review_run_id=self._review().id)
        self.assertAlmostEqual(initiative.realized_annual_saving, 9600.0, places=2)
        self.assertEqual(initiative.benefit_status, "not_assessable")

    def test_m23_status_selection_has_not_assessable(self):
        # M23: the new state is a value of the selection (filters and badges in the views)
        values = dict(self.env["cmc.abm.initiative"]._fields["benefit_status"]._description_selection(self.env))
        self.assertIn("not_assessable", values)


@tagged("post_install", "-at_install")
class TestFixCourseC1AbcUi(TransactionCase):
    def _field_node(self, model, view_type, fname, view=None):
        arch = self.env[model].get_view(view.id if view else None, view_type)["arch"]
        nodes = etree.fromstring(arch).xpath("//field[@name='%s']" % fname)
        return nodes[0] if nodes else None

    def test_f09_activity_tag_in_analytic_line_form(self):
        # F09: the README tells to tag cost lines with the ABC activity: the form must show the field
        view = self.env.ref("analytic.view_account_analytic_line_form")
        self.assertIsNotNone(self._field_node("account.analytic.line", "form", "cmc_activity_id", view))

    def test_f09_activity_tag_in_analytic_line_list(self):
        # F09: optional column in the cost lines list
        view = self.env.ref("analytic.view_account_analytic_line_tree")
        node = self._field_node("account.analytic.line", "list", "cmc_activity_id", view)
        self.assertIsNotNone(node)
        self.assertIn(node.get("optional"), ("show", "hide"))

    def test_m24_benchmark_lines_reachable_from_a_menu(self):
        # M24: the benchmark line action had no menu
        action = self.env.ref("cmc_abc.action_cmc_abm_benchmark_line")
        menus = self.env["ir.ui.menu"].search([("action", "=", "ir.actions.act_window,%d" % action.id)])
        self.assertTrue(menus)

    def test_m25_output_measure_required_with_approved_rates(self):
        # M25: with "Approved rates" the output measure is required in the form, not only at Compute
        node = self._field_node("cmc.abc.run", "form", "output_measure_id")
        self.assertIsNotNone(node)
        self.assertIn("rate", node.get("required") or "")
