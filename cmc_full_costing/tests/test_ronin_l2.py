"""Ronin review of lot L2 (Fase 1), objections RN-002 and RN-003, as decided by the user on 18/12/2026.
(RN-001, net pool / gross rate, needs the labour transfer: it lives in cmc_hr_timesheet/tests/test_acc_fs0107.py.)

L2-RN-002 - user decision «the values frozen by the closing». A cost booked after the closing (an invoice of
February dated 31/01) must not move the January figures that read that closing:
- with a closing (``closing_run`` given to ``_cmc_fixed_variable_pools``), the own cost of a center is the frozen
  ``cmc.closing.line.cost_initial`` and its own variable ``cost_initial_variable`` (written today, never read);
- the gross cost for the capacity = frozen own + the labour-transfer legs of the period (R1, see FS-0107);
- without a closing the reading stays live, as today;
- reset + compute of the closing is the way to let the late cost in.
Fixture: the guide case Meccanica (cmc_base/tests/meccanica_common.py) + the FS-0208 directs, as test_acc_fs0207_i3.

L2-RN-003 - user decision «out of the scope, and the M53 check». In ``standard`` mode a product that is NOT declared
(neither in ``product_ids`` nor on a driver line) but is stamped by a work order (direct line with its cost object):
- gets no result row and no published rate (it is out of the run scope);
- its stamped directs stay out of the pool (AD-131: the pool does not depend on the scope);
- counts for M53: with a non-zero standard price and no produced measure the run is refused
  (``_cmc_check_standard_needs_quantity``). Actual mode is untouched (stamped products stay in scope).
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.tests.meccanica_common import DAY27, JAN27, MeccanicaMixin

from .wp04_common import Wp04Case

LATE_DAY = date(2027, 1, 31)
# FS-0208 directs stamped on TAG (54.000) and MON (55.000): prime cost, out of every pool
MEC_DIRECTS = 109000.0


@tagged("post_install", "-at_install")
class TestRoninL2FrozenClosing(MeccanicaMixin, Wp04Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company, _plan, centers = cls._meccanica_setup("RN002")
        env = cls._company_env(company)
        cls.mec_company, cls.mec_env = company, env
        cls.tag, cls.mon = centers["TAG"], centers["MON"]
        Product = cls.env["product.product"]
        cls.mec_p1 = Product.create({"name": "RN002 P1"})
        cls.mec_p2 = Product.create({"name": "RN002 P2"})
        cls.mec_p1.with_company(company).standard_price = 24.50
        cls.mec_p2.with_company(company).standard_price = 60.00
        cls.machine = env["cmc.cost.driver"].create({"name": "RN002 ore macchina", "code": "RN2HM", "company_id": company.id})
        cls.labour = env["cmc.cost.driver"].create({"name": "RN002 ore MOD", "code": "RN2MOD", "company_id": company.id})
        cls.mec_produced = cls._measure(env, company, "RN2PQ")
        obj_p1, obj_p2 = env["cmc.cost.object"]._cmc_ensure_objects(cls.mec_p1 | cls.mec_p2, company=company)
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

    def _late_invoice(self):
        """February: a supplier invoice dated 31/01, 2.000 of variable cost (energy) on TAG, after the closing."""
        return self._mec_cost(self.tag, 2000.0, "variable", date=LATE_DAY, name="RN002 energia fattura tardiva")

    def _run_meccanica(self):
        lines = [
            (self.tag, self.mec_p1, self.machine, 800), (self.tag, self.mec_p2, self.machine, 600),
            (self.mon, self.mec_p1, self.labour, 1000), (self.mon, self.mec_p2, self.labour, 1200),
        ]
        run = self.mec_env["cmc.costing.run"].create({
            "name": "RN002 Meccanica", "company_id": self.mec_company.id, "closing_run_id": self.mec_closing.id, **JAN27,
            "base": "multiple", "product_ids": [(6, 0, (self.mec_p1 | self.mec_p2).ids)],
            "line_ids": [(0, 0, {"center_id": c.id, "product_id": p.id, "driver_id": d.id, "driver_qty": q}) for c, p, d, q in lines],
            "prime_cost_source": "standard", "produced_measure_id": self.mec_produced.id, "capacity_basis": "practical",
        })
        run.action_compute()
        return run

    def _assert_tag_frozen(self, analysis):
        self.assertAlmostEqual(analysis.fixed_cost, 64953.57, places=2)
        self.assertAlmostEqual(analysis.total_cost - analysis.fixed_cost, 10424.90, places=2)
        self.assertAlmostEqual(analysis.coefficient_practical, 48.0423, places=4)
        self.assertAlmostEqual(analysis.unused_capacity_cost, 8119.20, places=2)

    def test_l2_rn002_capacity_reads_the_frozen_closing(self):
        """L2-RN-002: January is closed, then 2.000 of variable cost dated 31/01 arrives on TAG. The capacity analysis
        recomputed on that closing keeps CF 64.953,57, CV 10.424,90, coefficient 48,0423 and unused 8.119,20 (today
        it reads the lines live: CV 12.424,90, coefficient 49,4709)."""
        before = {line.center_id: (line.cost_initial, line.cost_initial_variable) for line in self.mec_closing.line_ids}
        self._late_invoice()
        self.ca_tag.action_recompute()
        self.ca_mon.action_recompute()
        self._assert_tag_frozen(self.ca_tag)
        self.assertAlmostEqual(self.ca_mon.unused_capacity_cost, 3203.87, places=2)
        # the closing itself is untouched: what the analysis reads is what the closing froze
        self.assertEqual({line.center_id: (line.cost_initial, line.cost_initial_variable) for line in self.mec_closing.line_ids}, before)

    def test_l2_rn002_full_costing_reads_the_frozen_closing(self):
        """L2-RN-002 / I3: same late 2.000 on TAG, then the January full costing run. Its capacity rows keep TAG F
        64.953,57 / V 10.424,90 / unused 8.119,20 and MON 38.446,43 / 5.455,10 / 3.203,87, equal to the analyses; the
        pool of the run equals the closing: Σ final residual 228.280,00 - directs 109.000,00 = 119.280,00 = Σ indirect
        + unused (today 121.280,00: the late 2.000 slips into a closed month)."""
        self._late_invoice()
        run = self._run_meccanica()
        self.assertEqual(run.state, "done")
        rows = {row.center_id: row for row in run.capacity_ids}
        self.assertRecordValues(rows[self.tag] | rows[self.mon], [
            {"fixed_cost": 64953.57, "variable_cost": 10424.90, "unabsorbed_cost": 8119.20},
            {"fixed_cost": 38446.43, "variable_cost": 5455.10, "unabsorbed_cost": 3203.87},
        ])
        self.ca_tag.action_recompute()
        self.assertAlmostEqual(rows[self.tag].unabsorbed_cost, self.ca_tag.unused_capacity_cost, places=2)
        finals = self.mec_closing.line_ids.filtered(lambda line: line.center_type == "final")
        closing_pool = sum(finals.mapped("cost_residual")) - MEC_DIRECTS
        self.assertAlmostEqual(closing_pool, 119280.00, places=2, msg="precondition: the closing's own figure")
        self.assertAlmostEqual(sum(row.fixed_cost + row.variable_cost for row in run.capacity_ids), closing_pool, places=2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")) + run.unabsorbed_cost, closing_pool, places=2)

    def test_l2_rn002_reset_and_recompute_lets_the_late_cost_in(self):
        """L2-RN-002 control: reset + compute of the January closing reads the 2.000 (TAG own variable 7.200 + 2.000 +
        the 54.000 of stamped materials = 63.200, the helper takes the directs out again): the analysis linked again reads CV 12.424,90, coefficient 49,4709 (40,5960 + 8,8749); the unused cost
        does not move (8.119,20), the late cost is variable."""
        self._late_invoice()
        (self.ca_tag | self.ca_mon).write({"closing_run_id": False})
        self.mec_closing.action_reset_to_draft()
        self.mec_closing.action_compute()
        tag_line = self._mec_line(self.mec_closing, self.tag)
        self.assertAlmostEqual(tag_line.cost_initial_variable, 63200.0, places=2)
        self.ca_tag.closing_run_id = self.mec_closing
        self.ca_tag.action_recompute()
        self.assertAlmostEqual(self.ca_tag.fixed_cost, 64953.57, places=2)
        self.assertAlmostEqual(self.ca_tag.total_cost - self.ca_tag.fixed_cost, 12424.90, places=2)
        self.assertAlmostEqual(self.ca_tag.coefficient_practical, 49.4709, places=4)
        self.assertAlmostEqual(self.ca_tag.unused_capacity_cost, 8119.20, places=2)

    def test_l2_rn002_without_closing_the_reading_stays_live(self):
        """L2-RN-002 guard (green today, must stay green): an analysis without closing reads the lines live, the late
        2.000 included - TAG own F 38.000, V 7.200 + 2.000 = 9.200 (the directs 54.000 stay out, nothing received)."""
        self._late_invoice()
        # one analysis per center and period: the TAG one is unlinked from the closing
        analysis = self.ca_tag
        analysis.closing_run_id = False
        analysis.action_recompute()
        self.assertAlmostEqual(analysis.fixed_cost, 38000.0, places=2)
        self.assertAlmostEqual(analysis.total_cost - analysis.fixed_cost, 9200.0, places=2)


@tagged("post_install", "-at_install")
class TestRoninL2StampedScope(Wp04Case):
    """WP04 fixture, company A, March 2026: Z 1.000 F + 200 V, W 600 F, the stamped directs of P1/P2 on Z; pool
    1.800. Product «Zeta» (standard price 85) is stamped by a work order on Z (100,00 of MOD, produced 10) and is
    declared nowhere."""

    def _zeta(self):
        zeta = self.env["product.product"].create({"name": "WP04 Zeta (solo timbrato)"})
        zeta.with_company(self.company_a).standard_price = 85.0
        obj = self.env_a["cmc.cost.object"]._cmc_ensure_objects(zeta, company=self.company_a)
        self._direct(self.env_a, self.z, obj, 100.0, self.mod)
        self._fact(self.env_a, self.produced, obj, 10, center=self.z)
        # a closing taken after the work order: its own cost includes Zeta's line, whatever the pool reads (RN-002)
        return zeta, obj, self._closing(self.env_a, self.company_a)

    def test_l2_rn003_stamped_product_counts_for_m53(self):
        """L2-RN-003 / M53: declared products at standard price 0 (P1 and P2 too, they are stamped as well) and no
        produced measure would compute; Zeta, stamped at 85,00, makes the run refuse like a declared product (today it
        is ignored by the check and then costed at 85 per unit next to period totals)."""
        for product in self.p1 | self.p2:
            product.with_company(self.company_a).standard_price = 0.0
        _zeta, _obj, closing = self._zeta()
        products = self.env["product.product"].create([{"name": "RN003 R%s" % i, "standard_price": 0} for i in range(2)])
        run = self._run_a(
            compute=False, closing_run_id=closing.id, prime_cost_source="standard", produced_measure_id=False,
            product_ids=[(6, 0, products.ids)],
            line_ids=[(0, 0, {"center_id": center.id, "product_id": p.id, "driver_id": self.hours.id, "driver_qty": 10})
                      for center in (self.z, self.w) for p in products],
        )
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn(run._fields["produced_measure_id"]._description_string(self.env), str(caught.exception))
        self.assertEqual(run.state, "draft")

    def test_l2_rn003_stamped_product_out_of_the_standard_scope(self):
        """L2-RN-003: standard run with the produced measure, P1/P2 declared. Zeta gets no result row and no published
        rate, and its 100,00 of directs stay out of the pool: Σ indirect = 1.800 (P1 + P2 only)."""
        zeta, obj, closing = self._zeta()
        run = self._run_a(closing_run_id=closing.id, prime_cost_source="standard")
        self.assertEqual(run.state, "done")
        self.assertNotIn(zeta, run.result_ids.product_id)
        self.assertEqual(run.result_ids.product_id, self.p1 | self.p2)
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_indiretto")), 1800.0, places=2)
        rates = self.env["cmc.rate"].sudo().search([
            ("holder_model", "=", "cmc.cost.object"), ("holder_id", "=", obj.id),
            ("origin_model", "=", run._name), ("origin_id", "=", run.id),
        ])
        self.assertFalse(rates, "no rate may be published for a product out of the scope")

    def test_l2_rn003_actual_mode_keeps_stamped_products(self):
        """L2-RN-003 guard (green today, must stay green): the scope rule is for standard mode only; in actual mode
        Zeta's stamped 100,00 is its prime cost and it keeps its row."""
        zeta, _obj, closing = self._zeta()
        run = self._run_a(closing_run_id=closing.id, prime_cost_source="actual")
        row = run.result_ids.filtered(lambda r: r.product_id == zeta)
        self.assertRecordValues(row, [{"cost_primo": 100.0, "prime_cost_origin": "actual"}])
