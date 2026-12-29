"""Fase 1 / L2 / E2 - FS-0206 acceptance: one homogeneous pool per allocation base (multiple base).

Source: docs/specifiche-2026-12/02_centri_di_costo_full_costing.md FS-0206 §8.2 («più pool nello stesso
centro»), AC-06 [cinquini r.4351-4463, r.4516-4627], AC-08; gap_02 RF-FC-003 / RF-FC-005; plan
docs/plans/2026-12-17-fase1-numeri-giusti.md §2 row E2.

DEFECT (cmc_costing.py:504-507): ``consume[center][product] += driver_qty`` over ALL the drivers of a center
(the ``UNIQUE(run, center, product, driver)`` of ``cmc.costing.line`` allows several per center), so a
multiple-base run sums machine hours + MOD hours (or hours + kg) into one base: a meaningless coefficient.

CONTRACT (E2) - data shape proposed by the test writer, ACCEPTED as AD-132 (17/12/2026)
- New model ``cmc.costing.pool`` ("Cost pool split of a final center"), inherits ``cmc.run.line.mixin``
  (locked when the run is computed, like ``cmc.costing.line``), same ACL as the lines (CMC user rwcd):
  ``run_id`` M2o ``cmc.costing.run`` (required, cascade), ``company_id`` related stored, ``center_id`` M2o final
  center (required, check_company), ``driver_id`` M2o ``cmc.cost.driver`` (required, check_company),
  ``share`` Float >= 0 = RELATIVE WEIGHT of the pool inside its center, normalised per center
  (pool_k = center pool x share_k / Σ share of the center, fixed and variable parts alike). Percentages work
  (Σ 100) but any positive weights do: here the manual's amounts are entered as weights (170.000 : 66.600),
  exact without a 71,8512 % rounding. A zero share = driver tracked, no cost. UNIQUE(run, center, driver).
- ``cmc.costing.run.pool_ids`` O2m, in ``_cmc_input_fields`` (writing it on a computed run -> UserError).
  Why per run and not a center configuration: it has the same lifecycle as ``line_ids`` (inputs of one
  computation, certified with it), needs no new menu, and a persistent «cost pool» catalogue (FS-0206 §5.1)
  can later prefill it the way ``action_cmc_prefill_lines`` prefills the lines.
- Multiple base: a center whose lines use ONE driver needs no split (v1 unchanged). A center whose lines use
  MORE than one driver: its pool is split by ``pool_ids`` into one pool per driver; coefficient_k = pool_k /
  Σ driver_qty_k of that center and driver; quota = coefficient_k x product qty_k. No split for such a center,
  or a split that misses one of its drivers, or a pool with share > 0 and no base (no line on its driver) ->
  UserError (ValidationError ok) naming the center, the run stays draft. Single base: unchanged (only the
  plant-wide driver lines count, M55), the split is ignored. The share applies alike to CF and CV; the pools of
  a center are rounded with largest remainder (Σ pool_k = center pool to the cent). AD-133: the practical
  capacity basis on a center with more than one pool is refused (test_wp04_ronin_regressions).
- ``cmc.costing.quota`` new field ``driver_id`` (M2o ``cmc.cost.driver``): one quota per product, center AND
  driver, ``coefficient`` = the pool's coefficient. Conservation: Σ quotas of a center = center pool.

Case Meccanica, AC-08 (FS-0206 §8.2): MON 43.901,53 split «personale» 30.000,00 on 2.200 MOD h (P1 1.000,
P2 1.200) and «macchine» 13.901,53 on 500 assembly machine h (P1 0,1 x 2.000 = 200, P2 0,3 x 1.000 = 300).
Oracles: coefficients 13,6364 and 27,8031 €/h; P1 9,5985 €/u, P2 24,7046 €/u; total 43.901,53.
Case Cinquini, AC-06: jobs A143 (direct 83.946,40; MOD 9.192 h; machine 305 h) and B349 (120.334,00; 12.620;
550) as products produced once; indirect 236.600 on one department, of which depreciation 170.000 (machine
hours) and the rest 66.600 (MOD hours). Oracles: single base A143 183.654,23, B349 257.226,17; multiple base
A143 172.656,21, B349 268.224,19 (the manual prints ,20 / ,22 with rounded coefficients); total 440.880,40.
Each case has its own company (a closing reads all final centers of its company).
"""

from odoo.exceptions import UserError
from odoo.tests.common import new_test_user, tagged

from .wp04_common import D_MID, Wp04Case

E2_MISSING = "E2 contract (L2): %s is missing - see the module docstring of test_acc_fs0206"


@tagged("post_install", "-at_install")
class TestAccFs0206(Wp04Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_meccanica_mon()
        cls._setup_cinquini()

    # ---- fixtures -----------------------------------------------------------

    @classmethod
    def _setup_meccanica_mon(cls):
        company = cls.env["res.company"].create({"name": "CMC ACC FS0206 Meccanica"})
        env = cls._company_env(company)
        cls.mec_company, cls.mec_env = company, env
        cls.mec_p1 = cls.env["product.product"].create({"name": "ACC0206 P1"})
        cls.mec_p2 = cls.env["product.product"].create({"name": "ACC0206 P2"})
        for product in cls.mec_p1 | cls.mec_p2:
            product.with_company(company).standard_price = 0.0  # the prime cost is not under test here
        cls.mec_labour = env["cmc.cost.driver"].create({"name": "ACC0206 ore MOD", "code": "A06MOD", "company_id": company.id})
        cls.mec_machine = env["cmc.cost.driver"].create({"name": "ACC0206 ore macchina montaggio", "code": "A06HM", "company_id": company.id})
        cls.mec_produced = cls._measure(env, company, "A06PQ")
        cls.mon = cls._center(env, "ACC0206 MON Montaggio", company)
        obj_p1, obj_p2 = env["cmc.cost.object"]._cmc_ensure_objects(cls.mec_p1 | cls.mec_p2, company=company)
        cls._indirect(env, cls.mon, 30000.00, "fixed")  # personale
        cls._indirect(env, cls.mon, 13901.53, "fixed")  # macchine
        cls.mec_closing = cls._closing(env, company)
        cls._fact(env, cls.mec_produced, obj_p1, 2000, center=cls.mon)
        cls._fact(env, cls.mec_produced, obj_p2, 1000, center=cls.mon)

    @classmethod
    def _setup_cinquini(cls):
        company = cls.env["res.company"].create({"name": "CMC ACC FS0206 Cinquini"})
        env = cls._company_env(company)
        cls.cq_company, cls.cq_env = company, env
        cls.a143 = cls.env["product.product"].create({"name": "ACC0206 commessa A143"})
        cls.b349 = cls.env["product.product"].create({"name": "ACC0206 commessa B349"})
        for product in cls.a143 | cls.b349:
            product.with_company(company).standard_price = 0.0
        cls.cq_labour = env["cmc.cost.driver"].create({"name": "ACC0206 ore MOD officina", "code": "A06CMOD", "company_id": company.id})
        cls.cq_machine = env["cmc.cost.driver"].create({"name": "ACC0206 ore macchina officina", "code": "A06CHM", "company_id": company.id})
        cls.cq_produced = cls._measure(env, company, "A06CPQ")
        cls.shop = cls._center(env, "ACC0206 officina", company)
        obj_a, obj_b = env["cmc.cost.object"]._cmc_ensure_objects(cls.a143 | cls.b349, company=company)
        cls._indirect(env, cls.shop, 170000.00, "fixed")  # ammortamenti
        cls._indirect(env, cls.shop, 66600.00, "fixed")  # altri indiretti
        # direct cost of the jobs, stamped (actual prime cost; they leave the pool)
        cls._direct(env, cls.shop, obj_a, 83946.40, cls.mp)
        cls._direct(env, cls.shop, obj_b, 120334.00, cls.mp)
        cls.cq_closing = cls._closing(env, company)
        cls._fact(env, cls.cq_produced, obj_a, 1, center=cls.shop)
        cls._fact(env, cls.cq_produced, obj_b, 1, center=cls.shop)

    # ---- helpers ------------------------------------------------------------

    def _require_e2_contract(self):
        self.assertIn("cmc.costing.pool", self.env.registry, E2_MISSING % "model cmc.costing.pool")
        self.assertIn("pool_ids", self.env["cmc.costing.run"]._fields, E2_MISSING % "cmc.costing.run.pool_ids")
        self.assertIn("driver_id", self.env["cmc.costing.quota"]._fields, E2_MISSING % "cmc.costing.quota.driver_id")

    @staticmethod
    def _line(center, product, driver, qty):
        return (0, 0, {"center_id": center.id, "product_id": product.id, "driver_id": driver.id, "driver_qty": qty})

    @staticmethod
    def _pool(center, driver, share):
        return (0, 0, {"center_id": center.id, "driver_id": driver.id, "share": share})

    def _run_mon(self, pools=None, env=None, compute=True):
        env = env or self.mec_env
        vals = {
            "name": "ACC FS-0206 AC-08", "company_id": self.mec_company.id, "closing_run_id": self.mec_closing.id,
            "date_from": self.mec_closing.date_from, "date_to": self.mec_closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, (self.mec_p1 | self.mec_p2).ids)],
            "line_ids": [
                self._line(self.mon, self.mec_p1, self.mec_labour, 1000), self._line(self.mon, self.mec_p2, self.mec_labour, 1200),
                self._line(self.mon, self.mec_p1, self.mec_machine, 200), self._line(self.mon, self.mec_p2, self.mec_machine, 300),
            ],
            "prime_cost_source": "actual", "produced_measure_id": self.mec_produced.id,
        }
        if pools is not None:
            vals["pool_ids"] = pools
        run = env["cmc.costing.run"].create(vals)
        if compute:
            run.action_compute()
        return run

    def _mon_pools(self):
        return [self._pool(self.mon, self.mec_labour, 30000.00), self._pool(self.mon, self.mec_machine, 13901.53)]

    def _run_cinquini(self, base, pools=None):
        vals = {
            "name": "ACC FS-0206 AC-06 %s" % base, "company_id": self.cq_company.id, "closing_run_id": self.cq_closing.id,
            "date_from": self.cq_closing.date_from, "date_to": self.cq_closing.date_to, "base": base,
            "product_ids": [(6, 0, (self.a143 | self.b349).ids)],
            "line_ids": [
                self._line(self.shop, self.a143, self.cq_labour, 9192), self._line(self.shop, self.b349, self.cq_labour, 12620),
                self._line(self.shop, self.a143, self.cq_machine, 305), self._line(self.shop, self.b349, self.cq_machine, 550),
            ],
            "prime_cost_source": "actual", "produced_measure_id": self.cq_produced.id,
        }
        if base == "single":
            vals["single_driver_id"] = self.cq_labour.id
        if pools is not None:
            vals["pool_ids"] = pools
        run = self.cq_env["cmc.costing.run"].create(vals)
        run.action_compute()
        return run

    # ---- AC-08: two pools in one center --------------------------------------

    def test_fs0206_ac08_two_pools_coefficients(self):
        # FS-0206 AC-08: «personale» 30.000 / 2.200 h = 13,6364 €/h, «macchine» 13.901,53 / 500 h = 27,8031 €/h
        self._require_e2_contract()
        run = self._run_mon(self._mon_pools())
        quotas = self._res(run, self.mec_p1).quota_ids
        self.assertEqual(len(quotas), 2)
        by_driver = {q.driver_id: q for q in quotas}
        self.assertEqual(set(by_driver), {self.mec_labour, self.mec_machine})
        self.assertAlmostEqual(by_driver[self.mec_labour].coefficient, 13.6364, places=4)
        self.assertAlmostEqual(by_driver[self.mec_machine].coefficient, 27.8031, places=4)
        self.assertRecordValues(by_driver[self.mec_labour], [{"center_id": self.mon.id, "driver_qty": 1000.0}])
        self.assertRecordValues(by_driver[self.mec_machine], [{"center_id": self.mon.id, "driver_qty": 200.0}])

    def test_fs0206_ac08_unit_indirect_per_product(self):
        # FS-0206 AC-08: P1 receives 9,5985 €/u, P2 24,7046 €/u from MON; total 43.901,53 (conservation)
        self._require_e2_contract()
        run = self._run_mon(self._mon_pools())
        r1, r2 = self._res(run, self.mec_p1), self._res(run, self.mec_p2)
        self.assertAlmostEqual(r1.cost_indiretto / 2000, 9.5985, places=4)
        self.assertAlmostEqual(r2.cost_indiretto / 1000, 24.7046, places=4)
        self.assertAlmostEqual(r1.cost_indiretto + r2.cost_indiretto, 43901.53, places=2)

    def test_fs0206_mixed_drivers_without_split_raises(self):
        # E2: MOD hours + machine hours on MON and no split -> blocked, naming the center (never summed)
        run = self._run_mon(compute=False)
        with self.assertRaisesRegex(UserError, "ACC0206 MON Montaggio"):
            run.action_compute()
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.result_ids)

    def test_fs0206_split_missing_a_driver_raises(self):
        # E2: a split that leaves the machine-hour lines of MON without their pool is not a split
        self._require_e2_contract()
        run = self._run_mon([self._pool(self.mon, self.mec_labour, 100.0)], compute=False)
        with self.assertRaisesRegex(UserError, "ACC0206 MON Montaggio"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_fs0206_percentages_equal_weights(self):
        # E2: the share is a weight normalised per center - 68,3363 % / 31,6637 % gives the AC-08 figures too
        self._require_e2_contract()
        labour = 30000.00 / 43901.53 * 100
        run = self._run_mon([self._pool(self.mon, self.mec_labour, labour), self._pool(self.mon, self.mec_machine, 100 - labour)])
        self.assertAlmostEqual(self._res(run, self.mec_p1).cost_indiretto / 2000, 9.5985, places=4)

    def test_fs0206_pools_locked_when_computed(self):
        # AD-001: the split is an input of a certified run, like the driver lines
        self._require_e2_contract()
        run = self._run_mon(self._mon_pools())
        with self.assertRaises(UserError):
            run.write({"pool_ids": [(1, run.pool_ids[:1].id, {"share": 1.0})]})
        with self.assertRaises(UserError):
            run.pool_ids[:1].write({"share": 1.0})

    def test_fs0206_cmc_user_splits_and_computes(self):
        # FS-0206 §3: the CMC user (Analista) defines the split and presses Compute - ACL on the new model
        self._require_e2_contract()
        user = new_test_user(
            self.env, login="acc0206_cmc", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=self.mec_company.id, company_ids=[(6, 0, self.mec_company.ids)],
        )
        env = self.env(user=user, context=dict(self.env.context, allowed_company_ids=self.mec_company.ids))
        run = self._run_mon(self._mon_pools(), env=env)
        self.assertEqual(run.env.uid, user.id)
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(self._res(run, self.mec_p2).cost_indiretto / 1000, 24.7046, places=4)

    def test_fs0206_pool_without_base_raises(self):
        # AD-132: a pool with share > 0 on a driver no product consumes on MON would vanish -> blocked, naming MON
        self._require_e2_contract()
        area = self.mec_env["cmc.cost.driver"].create({"name": "ACC0206 m2", "code": "A06M2", "company_id": self.mec_company.id})
        run = self._run_mon(self._mon_pools() + [self._pool(self.mon, area, 1000.0)], compute=False)
        with self.assertRaisesRegex(UserError, "ACC0206 MON Montaggio"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_fs0206_largest_remainder_three_equal_pools(self):
        # AD-132: 100,00 on three pools 1:1:1 -> 33,34 + 33,33 + 33,33 = 100,00 exactly (no cent created or lost)
        self._require_e2_contract()
        company = self.env["res.company"].create({"name": "CMC ACC FS0206 remainder"})
        env = self._company_env(company)
        z = self._center(env, "ACC0206 rem Z", company)
        drivers = env["cmc.cost.driver"].create(
            [{"name": "ACC0206 rem d%s" % i, "code": "A06R%s" % i, "company_id": company.id} for i in range(3)]
        )
        product = self.env["product.product"].create({"name": "ACC0206 rem P"})
        product.with_company(company).standard_price = 0.0  # M53: no produced measure needed with a zero price
        self._indirect(env, z, 100.0, "fixed")
        closing = self._closing(env, company)
        run = env["cmc.costing.run"].create({
            "name": "ACC FS-0206 remainder", "company_id": company.id, "closing_run_id": closing.id,
            "date_from": closing.date_from, "date_to": closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, product.ids)],
            "line_ids": [self._line(z, product, d, 1) for d in drivers],
            "pool_ids": [self._pool(z, d, 1.0) for d in drivers],
        })
        run.action_compute()
        quotas = run.result_ids.quota_ids
        self.assertEqual(len(quotas), 3)
        self.assertEqual(sorted(quotas.mapped("amount")), [33.33, 33.33, 33.34])
        self.assertEqual(run.company_id.currency_id.compare_amounts(sum(quotas.mapped("amount")), 100.0), 0)

    # ---- AC-06: manual, single vs multiple base -------------------------------

    def test_fs0206_ac06_single_base_manual(self):
        # FS-0206 AC-06 [cinquini r.4351-4463]: 236.600 / 21.812 MOD h -> A143 183.654,23, B349 257.226,17
        run = self._run_cinquini("single")
        self.assertRecordValues(
            self._res(run, self.a143) | self._res(run, self.b349),
            [
                {"cost_primo": 83946.40, "cost_indiretto": 99707.83, "cost_industriale": 183654.23},
                {"cost_primo": 120334.00, "cost_indiretto": 136892.17, "cost_industriale": 257226.17},
            ],
        )

    def test_fs0206_ac06_multiple_base_manual(self):
        # FS-0206 AC-06 [cinquini r.4516-4627]: depreciation 170.000 on 855 machine h, 66.600 on 21.812 MOD h
        # -> A143 172.656,21, B349 268.224,19; total 440.880,40. Each pool quota is rounded to the cent, so one
        # cent per pool is tolerated (the manual itself prints ,20 / ,22)
        self._require_e2_contract()
        run = self._run_cinquini(
            "multiple", [self._pool(self.shop, self.cq_machine, 170000.00), self._pool(self.shop, self.cq_labour, 66600.00)]
        )
        ra, rb = self._res(run, self.a143), self._res(run, self.b349)
        self.assertAlmostEqual(ra.cost_industriale, 172656.21, delta=0.015)
        self.assertAlmostEqual(rb.cost_industriale, 268224.19, delta=0.015)
        self.assertAlmostEqual(ra.cost_industriale + rb.cost_industriale, 440880.40, places=2)
        machine = ra.quota_ids.filtered(lambda q: q.driver_id == self.cq_machine)
        labour = ra.quota_ids.filtered(lambda q: q.driver_id == self.cq_labour)
        self.assertAlmostEqual(machine.coefficient, 170000 / 855, places=4)  # 198,8304 €/machine h
        self.assertAlmostEqual(labour.coefficient, 66600 / 21812, places=4)  # 3,0534 €/MOD h

    def test_ts005_t3_single_vs_multiple_difference_explained_by_base(self):
        # TS-005 T3: same jobs, two methods. Prime cost and total do not move; the 10.998,02 that leaves A143 for B349
        # is the depreciation: on MOD hours A143 bears 9.192/21.812 of it, on machine hours only 305/855
        self._require_e2_contract()
        single = self._run_cinquini("single")
        multiple = self._run_cinquini(
            "multiple", [self._pool(self.shop, self.cq_machine, 170000.00), self._pool(self.shop, self.cq_labour, 66600.00)]
        )
        for product in self.a143 | self.b349:
            with self.subTest(product=product.name):
                self.assertEqual(self._res(single, product).cost_primo, self._res(multiple, product).cost_primo)
        total = sum(self._res(run, p).cost_industriale for run in (single, multiple) for p in self.a143 | self.b349)
        self.assertAlmostEqual(total, 2 * 440880.40, places=2)
        shift = self._res(single, self.a143).cost_industriale - self._res(multiple, self.a143).cost_industriale
        self.assertAlmostEqual(shift, 10998.02, delta=0.015)
        self.assertAlmostEqual(
            self._res(multiple, self.b349).cost_industriale - self._res(single, self.b349).cost_industriale, shift, places=2
        )
        # the explanation: only the depreciation moves; the other indirect cost stays on MOD hours in both methods
        depreciation_shift = 170000.00 * (9192 / 21812 - 305 / 855)
        self.assertAlmostEqual(shift, depreciation_shift, delta=0.015)
        labour = self._res(multiple, self.a143).quota_ids.filtered(lambda q: q.driver_id == self.cq_labour)
        self.assertAlmostEqual(labour.amount, 66600.00 * 9192 / 21812, delta=0.01)

    def test_fs0206_single_base_ignores_split(self):
        # AD-132: in single base only the plant-wide driver counts; a split left on the run changes nothing
        self._require_e2_contract()
        run = self._run_cinquini(
            "single", [self._pool(self.shop, self.cq_machine, 170000.00), self._pool(self.shop, self.cq_labour, 66600.00)]
        )
        self.assertRecordValues(
            self._res(run, self.a143) | self._res(run, self.b349),
            [{"cost_industriale": 183654.23}, {"cost_industriale": 257226.17}],
        )

    def test_fs0206_ac06_multiple_base_without_split_raises(self):
        # E2: the manual case on multiple base without telling which cost goes on which base is blocked
        with self.assertRaisesRegex(UserError, "ACC0206 officina"):
            self._run_cinquini("multiple")

    # ---- access cost (volume) -------------------------------------------------

    def _volume_run(self, n):
        company = self.env["res.company"].create({"name": "CMC ACC FS0206 volume %s" % n})
        env = self._company_env(company)
        hours = env["cmc.cost.driver"].create({"name": "A06 vol H", "code": "A06VH", "company_id": company.id})
        kg = env["cmc.cost.driver"].create({"name": "A06 vol kg", "code": "A06VKG", "company_id": company.id})
        produced = self._measure(env, company, "A06VPQ")
        z = self._center(env, "ACC0206 vol Z %s" % n, company)
        products = self.env["product.product"].create([{"name": "ACC0206 vol %s-%s" % (n, i)} for i in range(n)])
        objects = env["cmc.cost.object"]._cmc_ensure_objects(products, company=company)
        self._indirect(env, z, 30.0 * n, "fixed")
        closing = self._closing(env, company)
        env["cmc.measure.quantity"].create([
            {"driver_id": produced.id, "date": D_MID, "company_id": company.id, "center_id": z.id,
             "cost_object_id": o.id, "quantity": 1.0}
            for o in objects
        ])
        lines = [self._line(z, p, hours, 2) for p in products] + [self._line(z, p, kg, 5) for p in products]
        return env["cmc.costing.run"].create({
            "name": "ACC FS-0206 volume %s" % n, "company_id": company.id, "closing_run_id": closing.id,
            "date_from": closing.date_from, "date_to": closing.date_to, "base": "multiple",
            "product_ids": [(6, 0, products.ids)], "line_ids": lines,
            "pool_ids": [self._pool(z, hours, 2.0), self._pool(z, kg, 1.0)],
            "prime_cost_source": "actual", "produced_measure_id": produced.id,
        })

    def test_fs0206_split_query_count_independent_of_products(self):
        # E2 / AD-114: the per-driver split groups in memory, it never reads per product (40 vs 3 products)
        self._require_e2_contract()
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
        # 1.200 = 800 on hours (20 per product) + 400 on kg (10 per product)
        self.assertEqual(len(big.result_ids), 40)
        self.assertAlmostEqual(big.result_ids[:1].cost_indiretto, 30.0, places=2)
        self.assertEqual(len(big.result_ids[:1].quota_ids), 2)
