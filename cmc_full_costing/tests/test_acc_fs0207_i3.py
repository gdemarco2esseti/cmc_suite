"""Fase 1 / L2 - one CF/CV pool per center x period for the capacity analysis AND full costing (AD-130, AD-129).

Source: FS-0207 §7.1 / §8.2 (TAG CF 64.953,57, CV 10.424,90, unused 8.119,20; MON 3.203,87), FS-0208 AC-01/02
(P1 52,9664 €/u, P2 111,0241 €/u), FS-0203 §8.2 (reciprocal). Fixture: cmc_base/tests/meccanica_common.py plus the
FS-0208 direct cost stamped on the final centers (materials on TAG, MOD on MON).

CONTRACT (AD-130; names in cmc_base/tests/test_acc_fs0207_fv.py)
- Full costing reads the same helper ``account.analytic.account._cmc_fixed_variable_pools`` with the run's
  closing: invariant I3 - same center x period x closing => same CF / CV and the same unused cost in
  ``cmc.capacity.analysis`` and in ``cmc.costing.capacity``.
- Blocking (UserError, run stays draft, message naming the center and the values), practical basis:
  the analysis used has ``closing_run_id`` = the run's closing; the driver used by the run on the center ==
  ``capacity_actual`` of the analysis. Always: run period == closing period (see test_wp04_ronin_regressions,
  test_costing_period).
- Legacy closing (``fv_split_computed`` False): the run computes, received all fixed, and
  ``cmc.costing.run.fv_split_warning`` (Char, computed) names the closing; empty on a closing with the split.
"""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.tests.meccanica_common import DAY27, JAN27, MeccanicaMixin

from .wp04_common import Wp04Case


@tagged("post_install", "-at_install")
class TestAccFs0207SharedPool(MeccanicaMixin, Wp04Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company, _plan, centers = cls._meccanica_setup("I3")
        env = cls._company_env(company)
        cls.mec_company, cls.mec_env = company, env
        cls.tag, cls.mon = centers["TAG"], centers["MON"]
        Product = cls.env["product.product"]
        cls.mec_p1 = Product.create({"name": "I3 P1"})
        cls.mec_p2 = Product.create({"name": "I3 P2"})
        cls.mec_p1.with_company(company).standard_price = 24.50
        cls.mec_p2.with_company(company).standard_price = 60.00
        cls.machine = env["cmc.cost.driver"].create({"name": "I3 ore macchina", "code": "I3HM", "company_id": company.id})
        cls.labour = env["cmc.cost.driver"].create({"name": "I3 ore MOD", "code": "I3MOD", "company_id": company.id})
        cls.mec_produced = cls._measure(env, company, "I3PQ")
        obj_p1, obj_p2 = env["cmc.cost.object"]._cmc_ensure_objects(cls.mec_p1 | cls.mec_p2, company=company)
        # FS-0208: direct cost booked ON the final centers, stamped with the finished product
        cls._direct(env, cls.tag, obj_p1, 24000.00, cls.mp, day=DAY27)
        cls._direct(env, cls.tag, obj_p2, 30000.00, cls.mp, day=DAY27)
        cls._direct(env, cls.mon, obj_p1, 25000.00, cls.mod, day=DAY27)
        cls._direct(env, cls.mon, obj_p2, 30000.00, cls.mod, day=DAY27)
        cls.mec_closing = cls._mec_closing(company, "reciprocal")
        cls._fact(env, cls.mec_produced, obj_p1, 2000, center=cls.tag, day=DAY27)
        cls._fact(env, cls.mec_produced, obj_p2, 1000, center=cls.tag, day=DAY27)
        CA = env["cmc.capacity.analysis"]
        cls.ca_tag = CA.create({**JAN27, "company_id": company.id, "center_id": cls.tag.id, "driver_id": cls.machine.id,
                                "closing_run_id": cls.mec_closing.id, "capacity_theoretical": 2000.0,
                                "capacity_practical": 1600.0, "capacity_normal": 1500.0, "capacity_actual": 1400.0})
        cls.ca_mon = CA.create({**JAN27, "company_id": company.id, "center_id": cls.mon.id, "driver_id": cls.labour.id,
                                "closing_run_id": cls.mec_closing.id, "capacity_practical": 2400.0, "capacity_actual": 2200.0})

    def _run_meccanica(self):
        lines = [
            (self.tag, self.mec_p1, self.machine, 800), (self.tag, self.mec_p2, self.machine, 600),
            (self.mon, self.mec_p1, self.labour, 1000), (self.mon, self.mec_p2, self.labour, 1200),
        ]
        run = self.mec_env["cmc.costing.run"].create({
            "name": "I3 Meccanica", "company_id": self.mec_company.id, "closing_run_id": self.mec_closing.id, **JAN27,
            "base": "multiple", "product_ids": [(6, 0, (self.mec_p1 | self.mec_p2).ids)],
            "line_ids": [(0, 0, {"center_id": c.id, "product_id": p.id, "driver_id": d.id, "driver_qty": q}) for c, p, d, q in lines],
            "prime_cost_source": "standard", "produced_measure_id": self.mec_produced.id, "capacity_basis": "practical",
        })
        run.action_compute()
        return run

    # ---- I3 on the guide case ---------------------------------------------------

    def test_i3_capacity_rows_equal_capacity_analysis(self):
        # AD-130 I3 / FS-0207 §8.2: TAG F 64.953,57 V 10.424,90 idle 8.119,20, MON 38.446,43 / 5.455,10 / 3.203,87 -
        # the same figures in both engines (today full costing puts the received 30.178,47 all in F: 68.178,47)
        run = self._run_meccanica()
        self.assertRecordValues(
            run.capacity_ids.filtered(lambda c: c.center_id == self.tag) | run.capacity_ids.filtered(lambda c: c.center_id == self.mon),
            [
                {"fixed_cost": 64953.57, "variable_cost": 10424.90, "unabsorbed_cost": 8119.20},
                {"fixed_cost": 38446.43, "variable_cost": 5455.10, "unabsorbed_cost": 3203.87},
            ],
        )
        self.assertAlmostEqual(self.ca_tag.unused_capacity_cost, 8119.20, places=2)
        self.assertAlmostEqual(self.ca_mon.unused_capacity_cost, 3203.87, places=2)
        for center, ca in ((self.tag, self.ca_tag), (self.mon, self.ca_mon)):
            row = run.capacity_ids.filtered(lambda c, center=center: c.center_id == center)
            with self.subTest(center=center.name):
                self.assertAlmostEqual(row.fixed_cost, ca.fixed_cost, places=2)
                self.assertAlmostEqual(row.fixed_cost + row.variable_cost, ca.total_cost, places=2)
                self.assertAlmostEqual(row.unabsorbed_cost, ca.unused_capacity_cost, places=2)
        self.assertAlmostEqual(run.unabsorbed_cost, 11323.07, places=2)
        self.assertFalse(run.fv_split_warning)

    def test_i3_meccanica_sheet_from_the_closing(self):
        # FS-0208 AC-01/02 end to end from the reciprocal closing: P1 52,9664 €/u, P2 111,0241 €/u; absorbed +
        # idle = the two pools 119.280,00 (FS-0207 §8.3)
        run = self._run_meccanica()
        r1, r2 = self._res(run, self.mec_p1), self._res(run, self.mec_p2)
        self.assertAlmostEqual(r1.cost_industriale / 2000, 52.9664, places=4)
        self.assertAlmostEqual(r2.cost_industriale / 1000, 111.0241, places=4)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")) + run.unabsorbed_cost, 119280.00, places=2)

    # ---- AD-130 blocking checks (WP04 fixture, practical basis) ------------------

    def test_ad130_practical_analysis_of_other_closing_raises(self):
        # AD-130: the analysis of Z reads another closing (same period): its CF is not the run's -> blocked
        other = self._closing(self.env_a, self.company_a)
        self.cap_z.closing_run_id = other
        run = self._run_a(compute=False, capacity_basis="practical")
        with self.assertRaisesRegex(UserError, "WP04 Z"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_ad130_practical_analysis_without_closing_raises(self):
        # AD-130: an analysis with no closing has no cost received: it cannot stand for the run's pool
        self.cap_z.closing_run_id = False
        run = self._run_a(compute=False, capacity_basis="practical")
        with self.assertRaisesRegex(UserError, "WP04 Z"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_ad130_practical_used_differs_from_actual_raises(self):
        # AD-130: Z's run uses 100 h, its analysis says 90 h actual -> two different idle costs: blocked, naming Z
        self.cap_z.capacity_actual = 90.0
        run = self._run_a(compute=False, capacity_basis="practical")
        with self.assertRaisesRegex(UserError, "WP04 Z"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_ad130_wp04_analysis_linked_to_run_closing(self):
        # AD-130 precondition of the WP04 fixture: the analyses created after the closing are proposed it
        self.assertEqual(self.cap_z.closing_run_id, self.closing)
        self.assertEqual(self.cap_w.closing_run_id, self.closing)

    # ---- AD-129 legacy closing ----------------------------------------------------

    def test_ad129_legacy_closing_warns_without_blocking(self):
        # AD-129: a closing computed before the upgrade (flag False) still feeds a run, with a warning naming it
        self.assertIn("fv_split_warning", self.env["cmc.costing.run"]._fields,
                      "AD-129 contract: cmc.costing.run.fv_split_warning is missing")
        self.env.flush_all()
        self.env.cr.execute("UPDATE cmc_closing_run SET fv_split_computed = false WHERE id = %s", (self.closing.id,))
        self.env.invalidate_all()
        run = self._run_a()
        self.assertEqual(run.state, "done")
        self.assertIn(self.closing.name, run.fv_split_warning or "")

    # ---- RN-003 regression across the two engines ----------------------------------

    def test_rn003_semi_variable_and_unclassified_same_cf_in_both_engines(self):
        # RN-003 / AD-129: F 1.000 + semi-variable 400 + unclassified 500 + V 300 on F, plus 200 semi-variable
        # received from an auxiliary -> CF 2.100, CV 300 in the analysis AND in the capacity row
        company = self.env["res.company"].create({"name": "CMC I3 RN003"})
        env = self._company_env(company)
        hours = env["cmc.cost.driver"].create({"name": "I3 RN003 h", "code": "I3RNH", "company_id": company.id})
        final = self._center(env, "I3 RN003 F", company)
        aux = env["account.analytic.account"].create(
            {"name": "I3 RN003 A", "plan_id": self.plan.id, "cmc_center_type": "auxiliary", "company_id": company.id}
        )
        self._indirect(env, final, 1000.0, "fixed")
        self._indirect(env, final, 400.0, "semi_variable")
        self._indirect(env, final, 500.0, False)
        self._indirect(env, final, 300.0, "variable")
        self._indirect(env, aux, 200.0, "semi_variable")
        env["cmc.center.service"].create(
            {"provider_id": aux.id, "receiver_id": final.id, "driver_id": hours.id, "quantity": 1.0, "company_id": company.id}
        )
        closing = self._closing(env, company)
        product = self.env["product.product"].create({"name": "I3 RN003 P"})
        product.with_company(company).standard_price = 0.0  # M53: no produced measure needed with a zero price
        ca = env["cmc.capacity.analysis"].create(
            {"center_id": final.id, "company_id": company.id, "date_from": closing.date_from, "date_to": closing.date_to,
             "driver_id": hours.id, "closing_run_id": closing.id, "capacity_practical": 50.0, "capacity_actual": 40.0}
        )
        run = env["cmc.costing.run"].create({
            "name": "I3 RN003", "company_id": company.id, "closing_run_id": closing.id,
            "date_from": closing.date_from, "date_to": closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, product.ids)], "capacity_basis": "practical",
            "line_ids": [(0, 0, {"center_id": final.id, "product_id": product.id, "driver_id": hours.id, "driver_qty": 40})],
        })
        run.action_compute()
        self.assertAlmostEqual(ca.fixed_cost, 2100.0, places=2)
        self.assertAlmostEqual(ca.total_cost - ca.fixed_cost, 300.0, places=2)
        self.assertRecordValues(run.capacity_ids, [{"fixed_cost": 2100.0, "variable_cost": 300.0, "unabsorbed_cost": 420.0}])
        self.assertAlmostEqual(run.capacity_ids.unabsorbed_cost, ca.unused_capacity_cost, places=2)
