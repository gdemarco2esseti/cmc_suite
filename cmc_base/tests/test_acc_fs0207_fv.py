"""Fase 1 / L2 - fixed / variable split of the cost received in the closing (AD-129) and ONE CF/CV pool per center x
period shared by the capacity analysis and full costing (AD-130).

Source: FS-0207 §7.1 step 1 («variabili 10.424,90 = energia 7.200,00 + quota variabile ricevuta 3.224,90»), §8.2;
FS-0203 §8.2 (reciprocal); FS-0204 §7.1 / §8.1 (MAN V 4.720, LOG V 360). Fixture: ``meccanica_common``.

CONTRACT (names proposed by the test writer, AD-129 / AD-130 fix the behaviour)
- ``cmc.closing.line`` two new STORED amounts written by Compute: ``cost_initial_variable`` (own variable cost,
  ``cmc_behavior = 'variable'`` only) and ``cost_received_variable`` (the variable cost received, propagated with
  the same method on the vector of the initial variable costs); DERIVED ``cost_received_fixed`` =
  ``cost_received - cost_received_variable``. The variable vector is conserved with ``_conserve``: on every
  line fixed + variable = received to the cent, and Σ variable received by the finals = Σ variable initial of
  the centers closed.
- Direct and step-down: the variable share of each flow = variable / total of the provider at that step
  (origin ratio). Semi-variable and unclassified costs are FIXED (RN-003).
- ``cmc.closing.run.fv_split_computed`` Boolean: True after every Compute; False on the closings that exist
  before the upgrade. With False the helper treats the whole received cost as fixed and the consumers show
  a non-blocking warning ``fv_split_warning`` (Char, computed, empty when the split is there), naming the closing.
- Helper (AD-130) ``account.analytic.account._cmc_fixed_variable_pools(date_from, date_to, company,
  closing_run=False)`` -> ``{center id: (fixed, variable)}`` for every center of self: CV = variable initial +
  variable received - stamped direct variable; CF = (initial + received) - stamped direct - CV. Stamped direct =
  ``cmc_directness = 'direct'`` with a ``product.product`` cost object of the company in the period; a direct
  line without cost object stays in the pool. Set-based: the query count does not depend on the number of
  centers. ``cmc.capacity.analysis`` reads it (``fixed_cost`` = CF, ``total_cost`` = CF + CV).
- Migration helper ``cmc.capacity.analysis._cmc_unlink_period_mismatch()`` (called by the cmc_base
  post-migrate): unlinks the analyses whose closing has another period, returns their number; it never
  touches a closing (cost_initial / cost_received / cost_residual and the flag stay as they are).
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

from .meccanica_common import DAY27, JAN27, MeccanicaMixin

AD129_MISSING = "AD-129 contract: %s is missing - see the module docstring of test_acc_fs0207_fv"


@tagged("post_install", "-at_install")
class TestAccFs0207FixedVariable(MeccanicaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company, cls.plan, cls.c = cls._meccanica_setup("FV")
        cls.tag, cls.mon, cls.man, cls.log = (cls.c[k] for k in ("TAG", "MON", "MAN", "LOG"))
        cls.CA = cls.env["cmc.capacity.analysis"]

    def _require_ad129(self):
        Line = self.env["cmc.closing.line"]
        for fname in ("cost_initial_variable", "cost_received_variable", "cost_received_fixed"):
            self.assertIn(fname, Line._fields, AD129_MISSING % ("cmc.closing.line.%s" % fname))
        self.assertIn("fv_split_computed", self.env["cmc.closing.run"]._fields, AD129_MISSING % "cmc.closing.run.fv_split_computed")

    def _require_ad130(self):
        self.assertTrue(hasattr(self.env["account.analytic.account"], "_cmc_fixed_variable_pools"),
                        "AD-130 contract: account.analytic.account._cmc_fixed_variable_pools() is missing")

    def _assert_split(self, closing, center, variable, fixed, received):
        line = self._mec_line(closing, center)
        self.assertAlmostEqual(line.cost_received, received, places=2, msg="%s received" % center.name)
        self.assertAlmostEqual(line.cost_received_variable, variable, delta=0.011, msg="%s variable received" % center.name)
        self.assertAlmostEqual(line.cost_received_fixed, fixed, delta=0.011, msg="%s fixed received" % center.name)

    def _assert_invariants(self, closing):
        currency = self.company.currency_id
        for line in closing.line_ids:
            # I2: F + V = received, to the cent, on every line (finals and auxiliaries)
            self.assertEqual(
                currency.compare_amounts(line.cost_received_fixed + line.cost_received_variable, line.cost_received), 0,
                "%s: F + V != received" % line.center_id.name,
            )
        finals_v = sum(closing.line_ids.filtered(lambda l: l.center_type == "final").mapped("cost_received_variable"))
        aux_v = sum(closing.line_ids.filtered(lambda l: l.center_type != "final").mapped("cost_initial_variable"))
        self.assertAlmostEqual(aux_v, 5080.00, places=2)
        self.assertEqual(currency.compare_amounts(finals_v, aux_v), 0, "variable cost not conserved")

    # ------------------------------------------------------------------ AD-129 closing split

    def test_ad129_reciprocal_meccanica_split(self):
        """AD-129 / FS-0207 §7.1 / FS-0203 §8.2: TAG receives 30.178,47 = V 3.224,90 + F 26.953,57, MON 16.651,53 =
        V 1.855,10 + F 14.796,43 (today the received cost has no split: everything reads as fixed)."""
        self._require_ad129()
        closing = self._mec_closing(self.company, "reciprocal")
        self.assertTrue(closing.fv_split_computed)
        self._assert_split(closing, self.tag, 3224.90, 26953.57, 30178.47)
        self._assert_split(closing, self.mon, 1855.10, 14796.43, 16651.53)
        self.assertRecordValues(
            self._mec_line(closing, self.man) | self._mec_line(closing, self.log),
            [{"cost_initial_variable": 4720.0}, {"cost_initial_variable": 360.0}],
        )
        self.assertAlmostEqual(self._mec_line(closing, self.tag).cost_initial_variable, 7200.0, places=2)
        self._assert_invariants(closing)

    def test_ad129_direct_origin_ratio(self):
        """AD-129 / FS-0203 §8.2 «Diretto»: MAN 28.820 (V 4.720) on 400 h, LOG 18.010 (V 360) on 900 -> TAG V
        2.950 + 240 = 3.190,00 of 30.019,17 (F 26.829,17), MON V 1.770 + 120 = 1.890,00 of 16.810,83 (F 14.920,83)."""
        self._require_ad129()
        closing = self._mec_closing(self.company, "direct")
        self._assert_split(closing, self.tag, 3190.00, 26829.17, 30019.17)
        self._assert_split(closing, self.mon, 1890.00, 14920.83, 16810.83)
        self._assert_invariants(closing)

    def test_ad129_step_down_origin_ratio_at_each_step(self):
        """AD-129 / FS-0203 §8.2 «Cascata automatica»: MAN first, V share 4.720/28.820 -> LOG gets V 944,00;
        LOG closes 23.774 with V 360 + 944 = 1.304 -> TAG V 2.360 + 869,33 = 3.229,33 (F 27.030,00),
        MON V 1.416 + 434,67 = 1.850,67 (F 14.720,00)."""
        self._require_ad129()
        closing = self._mec_closing(self.company, "step_down", step_order="service_share")
        self._assert_split(closing, self.log, 944.00, 4820.00, 5764.00)
        self._assert_split(closing, self.tag, 3229.33, 27030.00, 30259.33)
        self._assert_split(closing, self.mon, 1850.67, 14720.00, 16570.67)
        self._assert_invariants(closing)

    def test_ad129_semi_variable_and_unclassified_origin_is_fixed(self):
        """AD-129 / RN-003: a semi-variable (1.000) and an unclassified (500) cost of MAN are fixed: the variable
        vector stays 4.720 / 360 and the finals still receive V 5.080,00 in total, the 1.500 go to F
        (TAG receives 948,98 more: 1.500 / 0,98 x 50 % + 306,12 x 60 %, all fixed)."""
        self._require_ad129()
        self._mec_cost(self.man, 1000.0, "semi_variable")
        self._mec_cost(self.man, 500.0, False)
        closing = self._mec_closing(self.company, "reciprocal")
        self.assertAlmostEqual(self._mec_line(closing, self.man).cost_initial_variable, 4720.0, places=2)
        self._assert_split(closing, self.tag, 3224.90, 26953.57 + 948.98, 30178.47 + 948.98)
        self._assert_invariants(closing)

    # ------------------------------------------------------------------ AD-130 capacity analysis on the shared pool

    def _analyses(self, closing):
        ca_tag = self.CA.create({**JAN27, "company_id": self.company.id, "center_id": self.tag.id, "closing_run_id": closing.id,
                                 "capacity_theoretical": 2000.0, "capacity_practical": 1600.0, "capacity_normal": 1500.0,
                                 "capacity_actual": 1400.0})
        ca_mon = self.CA.create({**JAN27, "company_id": self.company.id, "center_id": self.mon.id, "closing_run_id": closing.id,
                                 "capacity_practical": 2400.0, "capacity_actual": 2200.0})
        return ca_tag, ca_mon

    def test_ad130_tag_analysis_linked_to_reciprocal_closing(self):
        """AD-130 / FS-0207 AC-01 + §8.2 (TAG after the reciprocal closing): CF 64.953,57, CV 10.424,90, practical
        coefficient 48,0423 (40,5960 + 7,4464), unused 8.119,20; MON 18,4989, unused 3.203,87; total 11.323,07.
        Today the received 30.178,47 is all fixed: CF 68.178,47, unused 8.522,31."""
        closing = self._mec_closing(self.company, "reciprocal")
        ca_tag, ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, 64953.57, places=2)
        self.assertAlmostEqual(ca_tag.total_cost - ca_tag.fixed_cost, 10424.90, places=2)
        self.assertAlmostEqual(ca_tag.coefficient_practical, 48.0423, places=4)
        self.assertAlmostEqual(ca_tag.coefficient_theoretical, 39.9231, places=4)
        self.assertAlmostEqual(ca_tag.unused_capacity_cost, 8119.20, places=2)
        self.assertAlmostEqual(ca_mon.fixed_cost, 38446.43, places=2)
        self.assertAlmostEqual(ca_mon.coefficient_practical, 18.4989, places=4)
        self.assertAlmostEqual(ca_mon.unused_capacity_cost, 3203.87, places=2)
        self.assertAlmostEqual(ca_tag.unused_capacity_cost + ca_mon.unused_capacity_cost, 11323.07, places=2)
        self.assertFalse(ca_tag.fv_split_warning)

    def test_ad130_helper_pools_match_analysis(self):
        """AD-130 I3: the one helper gives TAG (64.953,57; 10.424,90), MON (38.446,43; 5.455,10), and the analysis
        reads exactly those figures."""
        self._require_ad130()
        closing = self._mec_closing(self.company, "reciprocal")
        pools = (self.tag | self.mon)._cmc_fixed_variable_pools(JAN27["date_from"], JAN27["date_to"], self.company, closing_run=closing)
        self.assertAlmostEqual(pools[self.tag.id][0], 64953.57, places=2)
        self.assertAlmostEqual(pools[self.tag.id][1], 10424.90, places=2)
        self.assertAlmostEqual(pools[self.mon.id][0], 38446.43, places=2)
        self.assertAlmostEqual(pools[self.mon.id][1], 5455.10, places=2)
        ca_tag, _ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, pools[self.tag.id][0], places=2)
        self.assertAlmostEqual(ca_tag.total_cost, sum(pools[self.tag.id]), places=2)

    def test_ad130_stamped_direct_lines_leave_the_pool(self):
        """AD-130 (with AD-131 / FS-0208): materials stamped with the finished product on TAG (54.000, variable)
        are prime cost, not center cost - the analysis keeps CF 64.953,57 / CV 10.424,90. A direct line WITHOUT
        cost object (1.000 fixed) stays in the pool: CF 65.953,57."""
        product = self.env["product.product"].create({"name": "MEC FV P1"})
        obj = self.env["cmc.cost.object"]._cmc_ensure_objects(product, company=self.company)
        self._mec_cost(self.tag, 54000.0, "variable", cmc_directness="direct", cmc_cost_object_id=obj.id)
        closing = self._mec_closing(self.company, "reciprocal")
        ca_tag, _ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, 64953.57, places=2)
        self.assertAlmostEqual(ca_tag.total_cost - ca_tag.fixed_cost, 10424.90, places=2)
        self.assertAlmostEqual(ca_tag.unused_capacity_cost, 8119.20, places=2)

    def test_ad130_direct_line_without_object_stays_in_pool(self):
        """AD-130: «diretto senza oggetto resta nel pool» - a direct fixed 1.000 on TAG with no cost object."""
        self._mec_cost(self.tag, 1000.0, "fixed", cmc_directness="direct")
        closing = self._mec_closing(self.company, "reciprocal")
        ca_tag, _ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, 65953.57, places=2)

    def test_ad130_semi_variable_and_unclassified_in_fixed_pool(self):
        """RN-003 / AD-129: TAG semi-variable 400 + unclassified 500 join CF (65.853,57), CV stays 10.424,90."""
        self._mec_cost(self.tag, 400.0, "semi_variable")
        self._mec_cost(self.tag, 500.0, False)
        closing = self._mec_closing(self.company, "reciprocal")
        ca_tag, _ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, 65853.57, places=2)
        self.assertAlmostEqual(ca_tag.total_cost - ca_tag.fixed_cost, 10424.90, places=2)

    # ------------------------------------------------------------------ AD-129 legacy closings

    def _make_legacy(self, closing):
        """A closing computed before the upgrade: no split stored, flag False (what the new columns hold)."""
        self.env.flush_all()
        self.env.cr.execute("UPDATE cmc_closing_run SET fv_split_computed = false WHERE id = %s", (closing.id,))
        self.env.cr.execute(
            "UPDATE cmc_closing_line SET cost_initial_variable = 0, cost_received_variable = 0 WHERE run_id = %s", (closing.id,)
        )
        self.env.invalidate_all()

    def test_ad129_legacy_closing_received_all_fixed_with_warning(self):
        """AD-129: on a legacy closing (flag False) the received 30.178,47 is all fixed - CF 68.178,47, CV 7.200 -
        and the analysis warns, naming the closing; after reset + compute the split is there (CF 64.953,57)."""
        self._require_ad129()
        closing = self._mec_closing(self.company, "reciprocal")
        self._make_legacy(closing)
        self.assertFalse(closing.fv_split_computed)
        ca_tag, _ca_mon = self._analyses(closing)
        self.assertAlmostEqual(ca_tag.fixed_cost, 68178.47, places=2)
        self.assertAlmostEqual(ca_tag.total_cost - ca_tag.fixed_cost, 7200.0, places=2)
        self.assertTrue(ca_tag.fv_split_warning, "a legacy closing must be signalled on the analysis")
        self.assertIn(closing.name, ca_tag.fv_split_warning)
        # recompute the closing: unlink first (RN-001 c), reset, compute, link again
        (ca_tag | _ca_mon).write({"closing_run_id": False})
        closing.action_reset_to_draft()
        closing.action_compute()
        self.assertTrue(closing.fv_split_computed)
        ca_tag.closing_run_id = closing
        self.assertAlmostEqual(ca_tag.fixed_cost, 64953.57, places=2)
        self.assertFalse(ca_tag.fv_split_warning)

    def test_ad129_migration_keeps_closings_and_unlinks_other_periods(self):
        """AD-129 / AD-130 migration: a done closing keeps cost_initial / received / residual and flag False; an
        analysis linked (before the upgrade) to a closing of ANOTHER period is unlinked, an equal period stays."""
        self._require_ad129()
        self.assertTrue(hasattr(self.CA, "_cmc_unlink_period_mismatch"),
                        "AD-130 contract: cmc.capacity.analysis._cmc_unlink_period_mismatch() is missing")
        closing = self._mec_closing(self.company, "reciprocal")
        quarter = self._mec_closing(self.company, "direct", date_from=date(2027, 1, 1), date_to=date(2027, 3, 31))
        self._make_legacy(closing)
        before = {line.id: (line.cost_initial, line.cost_received, line.cost_residual) for line in closing.line_ids}
        ca_tag, ca_mon = self._analyses(closing)
        # MON was linked to the quarterly closing by the L1 rule «covers the period», now refused: put it there in SQL
        self.env.flush_all()
        self.env.cr.execute("UPDATE cmc_capacity_analysis SET closing_run_id = %s WHERE id = %s", (quarter.id, ca_mon.id))
        self.env.invalidate_all()
        unlinked = (ca_tag | ca_mon)._cmc_unlink_period_mismatch()
        self.assertEqual(unlinked, 1)
        self.assertEqual(ca_tag.closing_run_id, closing)
        self.assertFalse(ca_mon.closing_run_id)
        self.assertFalse(closing.fv_split_computed)
        self.assertEqual(
            {line.id: (line.cost_initial, line.cost_received, line.cost_residual) for line in closing.line_ids}, before
        )

    # ------------------------------------------------------------------ AD-130 access cost

    def _volume(self, n):
        eur = self.env.ref("base.EUR")
        company = self.env["res.company"].create({"name": "MEC FV volume %s" % n, "currency_id": eur.id})
        Account = self.env["account.analytic.account"]
        aux = Account.create({"name": "FV vol aux %s" % n, "plan_id": self.plan.id, "cmc_center_type": "auxiliary", "company_id": company.id})
        finals = Account.create([
            {"name": "FV vol F%s-%s" % (n, i), "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": company.id}
            for i in range(n)
        ])
        driver = self.env["cmc.cost.driver"].create({"name": "FV vol h", "code": "FVVOL", "company_id": company.id})
        self.env["account.analytic.line"].create(
            [{"name": "fv", "account_id": c.id, "amount": -amount, "date": DAY27, "company_id": company.id, "cmc_behavior": b}
             for c in aux | finals for amount, b in ((100.0, "fixed"), (50.0, "variable"))]
        )
        self.env["cmc.center.service"].create([
            {"provider_id": aux.id, "receiver_id": f.id, "driver_id": driver.id, "quantity": 1.0, "company_id": company.id}
            for f in finals
        ])
        closing = self.env["cmc.closing.run"].create({**JAN27, "company_id": company.id, "method": "direct"})
        closing.action_compute()
        return finals, company, closing

    def _pools(self, finals, company, closing):
        return finals._cmc_fixed_variable_pools(JAN27["date_from"], JAN27["date_to"], company, closing_run=closing)

    def test_ad130_helper_query_count_independent_of_centers(self):
        """AD-130 «set-based»: 30 centers cost the same queries as 3 (a list of analyses reads every center)."""
        self._require_ad130()
        small, big = self._volume(3), self._volume(30)
        self._pools(*small)  # warm the registry-level caches
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        self._pools(*small)
        budget = self.cr.sql_log_count - start
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            pools = self._pools(*big)
        # and right: 100 + 50 own, the aux 150 (V 50) spread on 30 -> F 3,33 / V 1,67 each (cent rounding)
        self.assertEqual(len(pools), 30)
        self.assertAlmostEqual(sum(v for _f, v in pools.values()), 30 * 50.0 + 50.0, places=2)
        self.assertAlmostEqual(sum(f for f, _v in pools.values()), 30 * 100.0 + 100.0, places=2)
