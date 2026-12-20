"""Corsia C3 (fix anomalie pre-corso) - cmc_full_costing: red tests written before the fix.

Sources: video-guide/cmc/corso/ADR_fix.md (F34, M53, M54, M55, M56, M57, M58) and DISPATCH_fix.md section 1
(K3 cost base, K5 prorate). Fixture: wp04_common (company A, March 2026, Z/W final centers, hours driver,
produced measure P1 100 / P2 50).

CONTRACT (for the model-dev of the lane)
- M53: ``prime_cost_source = 'standard'`` WITHOUT ``produced_measure_id`` -> Compute raises (UserError or
  ValidationError) naming the field "Produced Quantity Measure" (a unit standard price must not be added to
  period totals). Proposed scope: only when a product in scope has a non-zero standard price in the run company
  (with a zero price nothing incoherent is summed, see ``test_m53_zero_standard_price_still_computes``).
- M54: ``std_price_delta`` = ``unit_cost_industriale - standard_price_ref`` when the produced quantity exists;
  otherwise not computable: new Boolean ``cmc.costing.result.std_price_delta_not_computable`` True and delta 0.
- M55: the plant-wide base is the quantity of the ``single_driver_id`` lines ONLY (single base: lines on other
  drivers do not enter the base). Period costs and indirect figuratives are spread on that same homogeneous
  quantity (in both bases); with lines on several drivers and no ``single_driver_id`` while there is a period or
  indirect figurative pool -> ValidationError. With one driver only, no plant-wide driver is needed (old tests).
- F34 / K5: dated figuratives -> ``prorate(amount, (date_from, date_to), run, "days")``; interest-rate figuratives
  -> ``prorate(amount, (year), run, "months")`` (= months of the run / 12); undated lump sums -> whole amount per
  computation (unchanged).
- M56: ``cmc.costing.simulate`` on a result without produced quantity: Char ``qty_warning`` set, and
  ``action_cmc_curve`` raises UserError (unit costs would be 0).
- M57 / K3: the period pool goes through ``_cmc_cost_groups`` with the cost base: a revenue line on a period
  center does not reduce it.
- M58: Compute refreshes only the feeders of the drivers used by the run (line drivers, produced measure, plant
  driver): ``_cmc_refresh_feeders(..., keys=<those keys>)``.
"""

import calendar
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import new_test_user, tagged

from .wp04_common import D_FROM, D_MID, Wp04Case


@tagged("post_install", "-at_install")
class TestFixC3FullCosting(Wp04Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="c3_fc_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company_a.id, company_ids=[(6, 0, cls.company_a.ids)],
        )
        cls.kg = cls.env_a["cmc.cost.driver"].create({"name": "C3 kg", "code": "C3KG", "company_id": cls.company_a.id})
        cls.fig_el = cls.env_a["cmc.cost.element"].create(
            {"name": "C3 notional interest", "code": "C3FIG", "cmc_kind": "figurative", "company_id": cls.company_a.id}
        )

    # ---- helpers ------------------------------------------------------------

    def _period_center(self, cost, revenue=0.0):
        center = self.env_a["account.analytic.account"].create(
            {"name": "C3 commercial", "plan_id": self.plan.id, "cmc_is_period": True, "company_id": self.company_a.id}
        )
        AL = self.env_a["account.analytic.line"]
        AL.create({"name": "comm", "account_id": center.id, "amount": -cost, "company_id": self.company_a.id,
                   "cmc_behavior": "fixed", "date": D_MID})
        if revenue:
            # an invoice distributed on the period center: positive and unclassified, i.e. revenue (K3)
            AL.create({"name": "comm revenue", "account_id": center.id, "amount": revenue, "company_id": self.company_a.id,
                       "date": D_MID})
        return center

    def _mixed_lines(self):
        # Z on hours (plant-wide driver), W on kg: two units that cannot be summed
        return [
            {"center_id": self.z.id, "product_id": self.p1.id, "driver_id": self.hours.id, "driver_qty": 60},
            {"center_id": self.z.id, "product_id": self.p2.id, "driver_id": self.hours.id, "driver_qty": 40},
            {"center_id": self.w.id, "product_id": self.p1.id, "driver_id": self.kg.id, "driver_qty": 300},
            {"center_id": self.w.id, "product_id": self.p2.id, "driver_id": self.kg.id, "driver_qty": 900},
        ]

    def _figurative(self, **vals):
        return self.env_a["cmc.figurative.cost"].create({
            "name": "C3 fig", "cost_element_id": self.fig_el.id, "company_id": self.company_a.id,
            "cmc_directness": "indirect", **vals,
        })

    # ---- M53 ----------------------------------------------------------------

    def test_m53_standard_without_produced_measure_raises(self):
        # M53: a unit standard price plus period totals is not a cost: the CMC user is asked for the produced measure
        run = self._run_a(compute=False, prime_cost_source="standard", produced_measure_id=False)
        with self.assertRaises(UserError) as caught:  # ValidationError is a UserError
            run.with_user(self.user).action_compute()
        label = run._fields["produced_measure_id"]._description_string(self.env)
        self.assertIn(label, str(caught.exception))
        self.assertEqual(run.state, "draft")

    def test_m53_standard_with_produced_measure_computes(self):
        # M53 guard: with the produced measure the standard prime is standard price x quantity (RN-001)
        run = self._run_a(prime_cost_source="standard")
        self.assertEqual(self._res(run, self.p1).cost_primo, 5000.0)

    def test_m53_zero_standard_price_still_computes(self):
        """changed on purpose: L2-RN-003 - M53 now also reads the products stamped by a work order, and the fixture
        stamps P1 (50) and P2 (80) on Z: they get price 0 here, so that every product the check sees is at 0."""
        # M53 (proposed scope): products without a standard price add nothing incoherent: the run computes
        for product in self.p1 | self.p2:
            product.with_company(self.company_a).standard_price = 0.0
        products = self.env["product.product"].create([{"name": "C3 R%s" % i, "standard_price": 0} for i in range(2)])
        run = self._run_a(
            compute=False, prime_cost_source="standard", produced_measure_id=False, product_ids=[(6, 0, products.ids)],
            line_ids=[(0, 0, {"center_id": center.id, "product_id": p.id, "driver_id": self.hours.id, "driver_qty": 10})
                      for center in (self.z, self.w) for p in products],
        )
        run.action_compute()
        self.assertEqual(run.state, "done")

    # ---- M54 ----------------------------------------------------------------

    def test_m54_delta_is_unit_with_quantity(self):
        # M54: industrial UNIT cost minus the unit standard reference, when the produced quantity exists
        r1 = self._res(self._run_a(), self.p1)
        self.assertTrue(r1.produced_qty)
        self.assertAlmostEqual(r1.std_price_delta, r1.unit_cost_industriale - r1.standard_price_ref, places=2)
        self.assertFalse(r1.std_price_delta_not_computable)

    def test_m54_delta_not_computable_without_quantity(self):
        # M54: no produced quantity -> "n.c.", never a total compared with a unit price
        r1 = self._res(self._run_a(produced_measure_id=False), self.p1)
        self.assertIn("std_price_delta_not_computable", r1._fields)
        self.assertRecordValues(r1, [{"std_price_delta_not_computable": True, "std_price_delta": 0.0}])

    # ---- M55 ----------------------------------------------------------------

    def test_m55_single_base_uses_plant_driver_only(self):
        # M55: single base = hours only (P1 90 / P2 70); the kg line is another unit and stays out of the base
        lines = [*self._lines_a(), {"center_id": self.z.id, "product_id": self.p2.id, "driver_id": self.kg.id, "driver_qty": 1000}]
        run = self._run_a(base="single", single_driver_id=self.hours.id, line_ids=[(0, 0, ln) for ln in lines])
        # pool fixed 1600 + variable 200 = 1800 over 160 hours
        self.assertRecordValues(run.result_ids.sorted(lambda r: r.product_id == self.p2), [
            {"product_id": self.p1.id, "cost_indiretto": 1012.5},
            {"product_id": self.p2.id, "cost_indiretto": 787.5},
        ])

    def test_m55_period_cost_spread_on_plant_driver(self):
        # M55: period cost 160 spread on the hours of the plant-wide driver only (P1 60 / P2 40), not on hours + kg
        self._period_center(160.0)
        run = self._run_a(single_driver_id=self.hours.id, line_ids=[(0, 0, ln) for ln in self._mixed_lines()])
        self.assertEqual(self._res(run, self.p1).cost_comm_admin, 96.0)
        self.assertEqual(self._res(run, self.p2).cost_comm_admin, 64.0)

    def test_m55_indirect_figurative_spread_on_plant_driver(self):
        # M55: the indirect figurative pool follows the same homogeneous base as the period costs
        self._figurative(method="lump", amount=100.0)
        run = self._run_a(single_driver_id=self.hours.id, line_ids=[(0, 0, ln) for ln in self._mixed_lines()])
        self.assertEqual(self._res(run, self.p1).cost_figurativo, 60.0)
        self.assertEqual(self._res(run, self.p2).cost_figurativo, 40.0)

    def test_m55_mixed_drivers_without_plant_driver_raise(self):
        # M55: hours and kg cannot be summed: a period pool on mixed drivers needs the plant-wide driver
        self._period_center(160.0)
        run = self._run_a(compute=False, line_ids=[(0, 0, ln) for ln in self._mixed_lines()])
        with self.assertRaises(ValidationError):
            run.action_compute()

    # ---- F34 ----------------------------------------------------------------

    def test_f34_dated_figurative_prorated_by_days(self):
        # F34 / K5: a figurative valid over the whole year enters a March run for 31 / 365 of its amount
        days = 366 if calendar.isleap(D_FROM.year) else 365
        self._figurative(method="lump", amount=float(days), date_from=date(D_FROM.year, 1, 1), date_to=date(D_FROM.year, 12, 31))
        run = self._run_a()
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_figurativo")), 31.0, places=2)

    def test_f34_rate_figurative_is_one_twelfth_per_month(self):
        # F34 / K5: interest at an ANNUAL rate (12,000 x 5% = 600) on a monthly run = 600 / 12
        fig = self._figurative(method="interest", capital=12000.0, rate=0.05)
        self.assertEqual(fig.amount, 600.0)
        run = self._run_a()
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_figurativo")), 50.0, places=2)

    def test_f34_undated_lump_whole_per_computation(self):
        # F34 / AD-127: an undated lump sum is an amount per computation (declared in the help): unchanged
        self._figurative(method="lump", amount=100.0)
        run = self._run_a()
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_figurativo")), 100.0, places=2)

    # ---- M56 ----------------------------------------------------------------

    def test_m56_simulator_without_produced_quantity_warns_and_blocks(self):
        # M56: without produced quantity the unit costs are 0: say it, and do not draw a meaningless curve
        result = self._res(self._run_a(produced_measure_id=False), self.p1)
        wizard = self.env_a["cmc.costing.simulate"].with_user(self.user).create(
            {"result_id": result.id, "bid_price": 70.0, "volumes": "50,100"})
        self.assertIn("qty_warning", wizard._fields)
        self.assertTrue(wizard.qty_warning)
        with self.assertRaises(UserError):
            wizard.action_cmc_curve()

    def test_m56_simulator_with_produced_quantity_no_warning(self):
        # M56 guard: with the produced quantity the simulator works as before, without warning
        result = self._res(self._run_a(), self.p1)
        wizard = self.env_a["cmc.costing.simulate"].with_user(self.user).create(
            {"result_id": result.id, "bid_price": 70.0, "volumes": "50,100"})
        self.assertFalse(wizard["qty_warning"] if "qty_warning" in wizard._fields else False)
        wizard.action_cmc_curve()
        self.assertEqual(len(wizard.curve_line_ids), 2)

    # ---- M57 ----------------------------------------------------------------

    def test_m57_revenue_on_period_center_does_not_reduce_pool(self):
        # M57 / AD-124 / K3: a customer invoice on the commercial center is revenue, not a cost recovery
        self._period_center(200.0, revenue=50.0)
        run = self._run_a()
        self.assertAlmostEqual(sum(run.result_ids.mapped("cost_comm_admin")), 200.0, places=2)

    # ---- M58 ----------------------------------------------------------------

    def test_m58_compute_refreshes_only_used_feeders(self):
        # M58: Compute reloads the feeders of the drivers the run uses, not every feeder of the period
        Quantity = self.registry["cmc.measure.quantity"]
        original_profiles = Quantity._cmc_feeder_profiles
        fake = {"key": "c3_fake_produced", "model": "cmc.measure.quantity", "domain": [], "date_field": "date",
                "quantity": "quantity", "driver": self.produced, "center_field": False, "object_field": False}
        fake_unused = dict(fake, key="c3_fake_unused", driver=self.kg)

        def profiles(model):
            return original_profiles(model) + [fake, fake_unused]

        calls = []

        def refresh(model, date_from, date_to, company=None, keys=None):
            calls.append(keys)

        with patch.object(Quantity, "_cmc_feeder_profiles", profiles), patch.object(Quantity, "_cmc_refresh_feeders", refresh):
            used = self.hours | self.produced
            expected = {
                p["key"] for p in profiles(self.env["cmc.measure.quantity"])
                if (self.env.ref(p["driver"]) if isinstance(p["driver"], str) else p["driver"]) in used
            }
            self._run_a()
        self.assertTrue(calls, "Compute no longer refreshes the produced-measure feeder")
        self.assertNotIn(None, calls, "Compute refreshes every feeder of the period (keys=None)")
        self.assertEqual(set().union(*calls), expected)
        self.assertNotIn("c3_fake_unused", set().union(*calls))

