"""Fase 1 / L2 / E1 - FS-0208 acceptance: in «standard price» mode the actual direct cost leaves the pool.

Source: docs/specifiche-2026-12/02_centri_di_costo_full_costing.md FS-0208 §8.2, AC-01, AC-02, AC-03
[cinquini r.6329-6399]; gap_02 RF-FC-008 (b); 21_audit_tecnico_trasversale.md §2.2 and R2; plan
docs/plans/2026-12-17-fase1-numeri-giusti.md §2 row E1.

DEFECT (cmc_costing.py:48-59, 312-370): with ``prime_cost_source = 'standard'`` (the default) the prime cost
is ``standard_price x produced_qty`` while the stamped actual direct lines (MP, MOD) booked on the final
centers stay in the center pool and are spread AGAIN as overhead: the direct cost is counted twice.

CONTRACT (E1, decided by AD-131)
- In ``standard`` mode the engine reads the stamped direct lines of the period exactly as in ``actual`` mode
  (``_direct_costs``, one grouped read per plan) and takes them OUT of the center pools: fixed pool =
  residual - direct - own variable, variable pool = own variable - direct variable (``_center_pools``).
  Σ ``cost_indiretto`` = Σ final-center residual - Σ stamped direct lines, in both modes.
- The prime cost stays ``standard_price x produced_qty`` (origin ``standard``, config source
  ``standard_price``); the standard / actual difference is NOT inside any cost level: the indirect cost of a
  product is the same whatever its standard price (it is a variance, reported apart - out of this lot).
- Capacity rows (practical basis) show the pool WITHOUT the direct lines (``variable_cost``).

Case Meccanica (FS-0208 §8.1/8.2, FS-0207 §7.1; period of the spec «gennaio 2027» -> March 2026 of the WP04
fixture). Practical capacity: TAG variable 10.424,90 fixed 64.953,57, practical 1.600 h, used 1.400 machine h
(P1 0,4 x 2.000 = 800, P2 0,6 x 1.000 = 600); MON variable 5.455,10 fixed 38.446,43, practical 2.400 h, used
2.200 MOD h (P1 1.000, P2 1.200). Direct: P1 materials 12,00 + MOD 12,50 = 24,50 /u, P2 30,00 + 30,00 = 60,00
/u. The spec says the direct cost «does not transit the centers»: here it IS booked on the final centers
(materials on TAG, MOD on MON, stamped with the product cost object, as cmc_mrp books a work-order) - that is
exactly the E1 trigger, and the oracle must not move. standard_price = the standard prime (P1 24,50, P2 60,00):
the Odoo stock cost of §A.5 (50,00 / 115,00) is the FS-0209 reference, not the prime of this engine.
Oracles: P1 prime 24,5000, conversion (MOD + centers) 40,9664, industrial 52,9664 €/u (105.932,81);
P2 prime 60,0000, industrial 111,0241 €/u.

Case alfa [cinquini r.6329-6399] (FS-0208 AC-03): materials 8,00 + transport 0,50 + accessories 0,60 + MOD
3 h x 28 = 93,10 /u; industrial overhead 1.500.000 over 150.000 h (10 €/h); commissions 10 % of 200 = 20,00;
administrative and advertising 700.000 over 250.000 € of materials = 280 % x 8,00 = 22,40. Device, declared:
alfa (1.000 units, 3.000 h) is the only product of the run, the other products of the plant are represented by
the practical capacity of the department (150.000 h) so the coefficient is the manual's 10 €/h (the rest is the
unabsorbed cost); the commercial and administrative cost in the period pool is alfa's share (20.000 + 22.400).
Oracles: prime 93,10, industrial 123,10, complete 165,50 €/u.

NOT asserted, outside lot L2 (see the report): «industriale + commerciale» 143,10 (alfa) and 58,0440 /
123,1323 (Meccanica) - the level does not exist, commercial and administrative are fused in
``cost_comm_admin``; P2 complete 134,6843 (AC-02) - it needs COM on revenues and AMM on the industrial cost of
goods sold (FS-0208 AC-04), not a period pool spread on units.
"""

from odoo.tests.common import new_test_user, tagged

from .wp04_common import D_MID, Wp04Case


@tagged("post_install", "-at_install")
class TestAccFs0208(Wp04Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_meccanica()
        cls._setup_alfa()

    # ---- fixtures -----------------------------------------------------------

    @classmethod
    def _setup_meccanica(cls):
        company = cls.env["res.company"].create({"name": "CMC ACC FS0208 Meccanica"})
        env = cls._company_env(company)
        cls.mec_company, cls.mec_env = company, env
        Product = cls.env["product.product"]
        cls.mec_p1 = Product.create({"name": "ACC0208 P1"})
        cls.mec_p2 = Product.create({"name": "ACC0208 P2"})
        cls.mec_p1.with_company(company).standard_price = 24.50
        cls.mec_p2.with_company(company).standard_price = 60.00
        cls.mec_machine = env["cmc.cost.driver"].create({"name": "ACC0208 ore macchina", "code": "A08HM", "company_id": company.id})
        cls.mec_labour = env["cmc.cost.driver"].create({"name": "ACC0208 ore MOD", "code": "A08HMOD", "company_id": company.id})
        cls.mec_produced = cls._measure(env, company, "A08PQ")
        cls.tag = cls._center(env, "ACC0208 TAG Taglio", company)
        cls.mon = cls._center(env, "ACC0208 MON Montaggio", company)
        obj_p1, obj_p2 = env["cmc.cost.object"]._cmc_ensure_objects(cls.mec_p1 | cls.mec_p2, company=company)
        # second total of the centers after the reciprocal closing (FS-0203 / FS-0207), split F/V
        cls._indirect(env, cls.tag, 64953.57, "fixed")
        cls._indirect(env, cls.tag, 10424.90, "variable")
        cls._indirect(env, cls.mon, 38446.43, "fixed")
        cls._indirect(env, cls.mon, 5455.10, "variable")
        # direct cost booked ON the final centers, stamped with the finished product (the E1 trigger)
        cls._direct(env, cls.tag, obj_p1, 24000.00, cls.mp)  # 12,00 x 2.000
        cls._direct(env, cls.tag, obj_p2, 30000.00, cls.mp)  # 30,00 x 1.000
        cls._direct(env, cls.mon, obj_p1, 25000.00, cls.mod)  # 0,5 h x 25 x 2.000
        cls._direct(env, cls.mon, obj_p2, 30000.00, cls.mod)  # 1,2 h x 25 x 1.000
        cls.mec_closing = cls._closing(env, company)
        cls._fact(env, cls.mec_produced, obj_p1, 2000, center=cls.tag)
        cls._fact(env, cls.mec_produced, obj_p2, 1000, center=cls.tag)
        cls._capacity(env, cls.tag, company, theoretical=2000, practical=1600, actual=1400, driver=cls.mec_machine)
        cls._capacity(env, cls.mon, company, theoretical=2400, practical=2400, actual=2200, driver=cls.mec_labour)

    @classmethod
    def _setup_alfa(cls):
        company = cls.env["res.company"].create({"name": "CMC ACC FS0208 Cinquini alfa"})
        env = cls._company_env(company)
        cls.alfa_company, cls.alfa_env = company, env
        cls.alfa = cls.env["product.product"].create({"name": "ACC0208 alfa"})
        cls.alfa.with_company(company).standard_price = 93.10
        cls.alfa_hours = env["cmc.cost.driver"].create({"name": "ACC0208 ore", "code": "A08H", "company_id": company.id})
        cls.alfa_produced = cls._measure(env, company, "A08PQA")
        cls.dept = cls._center(env, "ACC0208 reparto industriale", company)
        obj = env["cmc.cost.object"]._cmc_ensure_objects(cls.alfa, company=company)
        cls._indirect(env, cls.dept, 1500000.00, "fixed")
        # 1.000 units: materials + transport + accessories 9,10 /u, MOD 3 h x 28 = 84,00 /u, on the department
        cls._direct(env, cls.dept, obj, 9100.00, cls.mp)
        cls._direct(env, cls.dept, obj, 84000.00, cls.mod)
        # commercial (commissions 10 % x 200 x 1.000) and administrative (280 % x 8,00 x 1.000): period centers
        for name, cost in (("ACC0208 commerciale", 20000.00), ("ACC0208 amministrazione", 22400.00)):
            period = env["account.analytic.account"].create(
                {"name": name, "plan_id": cls.plan.id, "cmc_is_period": True, "company_id": company.id}
            )
            env["account.analytic.line"].create({
                "name": name, "account_id": period.id, "amount": -cost, "company_id": company.id,
                "cmc_behavior": "fixed", "cmc_directness": "indirect", "date": D_MID,
            })
        cls.alfa_closing = cls._closing(env, company)
        cls._fact(env, cls.alfa_produced, obj, 1000, center=cls.dept)
        # AD-130: the analysis actual = the hours the run uses (3.000); the practical 150.000 h stands for the plant
        cls._capacity(env, cls.dept, company, theoretical=150000, practical=150000, actual=3000, driver=cls.alfa_hours)

    # ---- runs ---------------------------------------------------------------

    def _run_meccanica(self, source="standard"):
        lines = [
            (self.tag, self.mec_p1, self.mec_machine, 800), (self.tag, self.mec_p2, self.mec_machine, 600),
            (self.mon, self.mec_p1, self.mec_labour, 1000), (self.mon, self.mec_p2, self.mec_labour, 1200),
        ]
        run = self.mec_env["cmc.costing.run"].create({
            "name": "ACC FS-0208 Meccanica %s" % source, "company_id": self.mec_company.id,
            "closing_run_id": self.mec_closing.id, "date_from": self.mec_closing.date_from,
            "date_to": self.mec_closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, (self.mec_p1 | self.mec_p2).ids)],
            "line_ids": [(0, 0, {"center_id": c.id, "product_id": p.id, "driver_id": d.id, "driver_qty": q})
                         for c, p, d, q in lines],
            "prime_cost_source": source, "produced_measure_id": self.mec_produced.id, "capacity_basis": "practical",
        })
        run.action_compute()
        return run

    def _run_alfa(self):
        run = self.alfa_env["cmc.costing.run"].create({
            "name": "ACC FS-0208 alfa", "company_id": self.alfa_company.id,
            "closing_run_id": self.alfa_closing.id, "date_from": self.alfa_closing.date_from,
            "date_to": self.alfa_closing.date_to, "base": "multiple", "product_ids": [(6, 0, self.alfa.ids)],
            "line_ids": [(0, 0, {"center_id": self.dept.id, "product_id": self.alfa.id,
                                 "driver_id": self.alfa_hours.id, "driver_qty": 3000})],
            "prime_cost_source": "standard", "produced_measure_id": self.alfa_produced.id, "capacity_basis": "practical",
        })
        run.action_compute()
        return run

    @staticmethod
    def _unit(result, field):
        # FS-0208 §11: unit costs at 4 decimals computed on the unrounded totals (the stored unit_* fields
        # follow the «Product Price» precision, 2 decimals on a fresh db)
        return result[field] / result.produced_qty

    # ---- E1: AC-01 / AC-02 ----------------------------------------------------

    def test_fs0208_ac01_p1_sheet_standard_mode(self):
        # FS-0208 AC-01: P1 prime 24,5000, conversion 40,9664, industrial 52,9664 €/u - directs counted once
        r1 = self._res(self._run_meccanica(), self.mec_p1)
        self.assertRecordValues(r1, [{"prime_cost_origin": "standard", "produced_qty": 2000.0, "cost_primo": 49000.0}])
        self.assertAlmostEqual(self._unit(r1, "cost_primo"), 24.5000, places=4)
        self.assertAlmostEqual(r1.cost_industriale, 105932.81, places=2)
        self.assertAlmostEqual(self._unit(r1, "cost_industriale"), 52.9664, places=4)
        # conversion cost = MOD 12,50 + the centers (TAG 19,2169 + MON 9,2495): no level of its own yet
        self.assertAlmostEqual(12.50 + self._unit(r1, "cost_indiretto"), 40.9664, places=4)

    def test_fs0208_ac02_p2_sheet_standard_mode(self):
        # FS-0208 AC-02: P2 prime 60,0000, industrial 111,0241 €/u (TAG 28,8254 + MON 22,1987)
        r2 = self._res(self._run_meccanica(), self.mec_p2)
        self.assertAlmostEqual(self._unit(r2, "cost_primo"), 60.0000, places=4)
        self.assertAlmostEqual(self._unit(r2, "cost_indiretto"), 51.0241, places=4)
        self.assertAlmostEqual(self._unit(r2, "cost_industriale"), 111.0241, places=4)

    def test_fs0208_center_quotas_without_direct_cost(self):
        # FS-0208 §8.2 / FS-0207 §7.1: Taglio 0,4 h x 48,0423 = 19,2169, Montaggio 0,5 h x 18,4989 = 9,2495
        r1 = self._res(self._run_meccanica(), self.mec_p1)
        by_center = {q.center_id: q.amount / 2000 for q in r1.quota_ids}
        self.assertAlmostEqual(by_center[self.tag], 19.2169, places=4)
        self.assertAlmostEqual(by_center[self.mon], 9.2495, places=4)

    def test_fs0208_capacity_rows_exclude_direct_cost(self):
        # FS-0207 AC-01/02: the pool of the capacity row is the center cost, not center cost + materials/MOD
        run = self._run_meccanica()
        self.assertRecordValues(
            run.capacity_ids.sorted(lambda c: c.center_id.name),
            [
                {"center_id": self.mon.id, "fixed_cost": 38446.43, "variable_cost": 5455.10, "unabsorbed_cost": 3203.87},
                {"center_id": self.tag.id, "fixed_cost": 64953.57, "variable_cost": 10424.90, "unabsorbed_cost": 8119.20},
            ],
        )

    def test_fs0208_conservation_standard_mode(self):
        # FS-0208 §8.3: production at industrial cost = materials 54.000 + MOD 55.000 + absorbed 107.956,93
        run = self._run_meccanica()
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")), 107956.93, places=2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")) + run.unabsorbed_cost, 119280.00, places=2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_industriale")), 216956.93, places=2)

    def test_fs0208_standard_equals_actual_when_standard_is_actual(self):
        # E1: with standard = actual the two modes give the same sheet (one definition of the pool)
        std, act = self._run_meccanica("standard"), self._run_meccanica("actual")
        for product in self.mec_p1 | self.mec_p2:
            with self.subTest(product=product.name):
                self.assertAlmostEqual(self._res(std, product).cost_indiretto, self._res(act, product).cost_indiretto, places=2)
                self.assertAlmostEqual(self._res(std, product).cost_industriale, self._res(act, product).cost_industriale, places=2)

    def test_fs0208_standard_actual_difference_not_in_full_cost(self):
        # E1: P1 standard 26,00 vs actual 24,50 -> the 3.000 difference is a variance: prime 52.000 at standard,
        # overhead untouched (56.932,81), industrial 108.932,81 - never the actual directs spread again
        self.mec_p1.with_company(self.mec_company).standard_price = 26.00
        r1 = self._res(self._run_meccanica(), self.mec_p1)
        self.assertAlmostEqual(r1.cost_primo, 52000.0, places=2)
        self.assertAlmostEqual(r1.cost_indiretto, 56932.81, places=2)
        self.assertAlmostEqual(r1.cost_industriale, 108932.81, places=2)

    # ---- E1: AC-03 (manual) ---------------------------------------------------

    def test_fs0208_ac03_cinquini_alfa(self):
        # FS-0208 AC-03 [cinquini r.6329-6399]: prime 93,10, full industrial 123,10, complete 165,50
        r = self._res(self._run_alfa(), self.alfa)
        self.assertAlmostEqual(self._unit(r, "cost_primo"), 93.10, places=2)
        self.assertAlmostEqual(self._unit(r, "cost_indiretto"), 30.00, places=2)  # 3 h x 10 €/h
        self.assertAlmostEqual(self._unit(r, "cost_industriale"), 123.10, places=2)
        self.assertAlmostEqual(self._unit(r, "cost_complessivo"), 165.50, places=2)
        quota = r.quota_ids.filtered(lambda q: q.center_id == self.dept)
        self.assertAlmostEqual(quota.amount / quota.driver_qty, 10.0, places=4)

    # ---- role -------------------------------------------------------------------

    def test_fs0208_cmc_user_gets_the_same_sheet(self):
        # E1 as the role that presses Compute: the direct lines are read in sudo inside the run company
        user = new_test_user(
            self.env, login="acc0208_cmc", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=self.mec_company.id, company_ids=[(6, 0, self.mec_company.ids)],
        )
        self.mec_env = self.env(user=user, context=dict(self.env.context, allowed_company_ids=self.mec_company.ids))
        run = self._run_meccanica()
        self.assertEqual(run.env.uid, user.id)
        self.assertAlmostEqual(self._unit(self._res(run, self.mec_p1), "cost_industriale"), 52.9664, places=4)

    # ---- access cost (volume) -------------------------------------------------

    def _volume_run(self, n):
        company = self.env["res.company"].create({"name": "CMC ACC FS0208 volume %s" % n})
        env = self._company_env(company)
        hours = env["cmc.cost.driver"].create({"name": "A08 vol H", "code": "A08VH", "company_id": company.id})
        produced = self._measure(env, company, "A08VPQ")
        z = self._center(env, "ACC0208 vol Z %s" % n, company)
        products = self.env["product.product"].create([{"name": "ACC0208 vol %s-%s" % (n, i)} for i in range(n)])
        for product in products:
            product.with_company(company).standard_price = 20.0
        objects = env["cmc.cost.object"]._cmc_ensure_objects(products, company=company)
        AL = env["account.analytic.line"]
        common = {"account_id": z.id, "company_id": company.id, "date": D_MID, "cmc_directness": "direct",
                  "cmc_behavior": "variable"}
        AL.create(
            [{"name": "mp", "amount": -10.0, "cmc_cost_element_id": self.mp.id, "cmc_cost_object_id": o.id, **common}
             for o in objects]
            + [{"name": "mod", "amount": -5.0, "cmc_cost_element_id": self.mod.id, "cmc_cost_object_id": o.id, **common}
               for o in objects]
        )
        self._indirect(env, z, 100.0 * n, "fixed")
        closing = self._closing(env, company)
        env["cmc.measure.quantity"].create([
            {"driver_id": produced.id, "date": D_MID, "company_id": company.id, "center_id": z.id,
             "cost_object_id": o.id, "quantity": 1.0}
            for o in objects
        ])
        return env["cmc.costing.run"].create({
            "name": "ACC FS-0208 volume %s" % n, "company_id": company.id, "closing_run_id": closing.id,
            "date_from": closing.date_from, "date_to": closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, products.ids)],
            "line_ids": [(0, 0, {"center_id": z.id, "product_id": p.id, "driver_id": hours.id, "driver_qty": 1}) for p in products],
            "prime_cost_source": "standard", "produced_measure_id": produced.id,
        })

    def test_fs0208_standard_mode_query_count_independent_of_products(self):
        # E1 / AD-114: standard mode now reads the direct lines too - grouped, never per product (40 vs 3)
        small, big = self._volume_run(3), self._volume_run(40)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.action_compute()
        self.env.flush_all()
        budget = self.cr.sql_log_count - start + 4
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.action_compute()
        # and right on the volume: prime 20 at standard, overhead 100 per product (the 15 of directs left the pool)
        self.assertEqual(len(big.result_ids), 40)
        self.assertAlmostEqual(sum(big.result_ids.mapped("cost_indiretto")), 4000.0, places=2)
        self.assertRecordValues(big.result_ids[:1], [{"cost_primo": 20.0, "cost_indiretto": 100.0, "cost_industriale": 120.0}])
