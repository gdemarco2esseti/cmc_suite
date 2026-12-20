"""Acceptance FS-0207 (E6) - capacity analysis: coefficient per level and cost of unused capacity.

Fase 1 «Numeri giusti», lotto L1, error E6 (docs/plans/2026-12-17-fase1-numeri-giusti.md §2).

CONTRACT (``cmc.capacity.analysis``)
- Coefficient of a capacity level = CF / capacity_level + v, with v = variable cost / ``capacity_actual``
  (the variable share always divides by the actual volume, FS-0207 §11). 0 when the level is 0.
- CF is the fixed cost AFTER the reallocation: own fixed cost + the cost the center received in the closing.
  New input ``closing_run_id`` (Many2one ``cmc.closing.run``, same pattern as
  ``cmc.process.run.closing_run_id``): when set, the center's ``cost_received`` of that run is added to the
  pool, split fixed/variable as the closing propagated it (L2, AD-129: ``cmc.closing.line.cost_received_variable``
  joins CV, the rest CF; the L1 reading «received all fixed» survives only for closings computed before the
  upgrade, with a warning - see test_acc_fs0207_fv). ``test_received_cost_enters_fixed_pool`` has an all-fixed
  origin, so its figures do not move; ``test_received_cost_split_with_origin_ratio`` has a variable origin.
- ``unused_capacity_cost`` = CF x (practical - actual) / practical, CF included the received cost; never
  negative: above the practical capacity it is 0 (the over-absorption is not an idle cost).
- New derived ``unused_theoretical_cost`` = CF / theoretical x (theoretical - practical): the cost of the
  theoretical capacity left idle by construction, with the practical as base (FS-0207 AC-06). Field name
  proposed by this test: the dev-lead may rename it, keeping the figure.

Oracles: FS-0207 AC-06 [cinquini r.6882-6891], AC-07 [cinquini r.6914-7281], AC-01/02/04/05 (Meccanica §A.5).
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

PERIOD = {"date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31)}
DAY = date(2027, 1, 15)


@tagged("post_install", "-at_install")
class TestAccFs0207Capacity(TransactionCase):
    """FS-0207: unit cost = v + CF/Q at the chosen capacity level; unused capacity on CF after reallocation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eur = cls.env.ref("base.EUR")
        eur.active = True
        # dedicated company: the closing and the cost reads aggregate the whole company, demo data must not leak in
        cls.company = cls.env["res.company"].create({"name": "ACC FS-0207 Co", "currency_id": eur.id})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.CA = cls.env["cmc.capacity.analysis"]

    @classmethod
    def _center(cls, name, ctype="final"):
        return cls.env["account.analytic.account"].create(
            {"name": name, "plan_id": cls.plan.id, "cmc_center_type": ctype, "company_id": cls.company.id}
        )

    @classmethod
    def _cost(cls, center, amount, behavior):
        # Odoo natural sign: a cost is a negative analytic amount
        cls.env["account.analytic.line"].create({
            "name": "ACC0207 %s" % behavior, "account_id": center.id, "amount": -amount, "date": DAY,
            "company_id": cls.company.id, "cmc_behavior": behavior,
        })

    def _analysis(self, center, **capacities):
        return self.CA.create({**PERIOD, "company_id": self.company.id, "center_id": center.id, **capacities})

    # ------------------------------------------------------------------ AC-06: five levels

    def test_ac06_coefficients_per_level(self):
        """FS-0207 AC-06 [cinquini r.6882-6891]: CF 500, v 2 €/h -> 2,5000 / 2,6250 / 2,8333 / 2,9091 / 3,0000.

        Levels 1.000 / 800 / 600 / 550 / 500 h; CV = 2 x 500 h actual = 1.000.
        Today the code divides the whole cost (1.500) by each level: 1,50 / 1,875 / 2,50 / 2,7273 / 3,00."""
        center = self._center("ACC0207 AC06")
        self._cost(center, 500.0, "fixed")
        self._cost(center, 1000.0, "variable")
        ca = self._analysis(center, capacity_theoretical=1000.0, capacity_practical=800.0, capacity_normal=600.0,
                            capacity_budget=550.0, capacity_actual=500.0)
        self.assertAlmostEqual(ca.coefficient_theoretical, 2.5000, places=4)
        self.assertAlmostEqual(ca.coefficient_practical, 2.6250, places=4)
        self.assertAlmostEqual(ca.coefficient_normal, 2.8333, places=4)
        self.assertAlmostEqual(ca.coefficient_budget, 2.9091, places=4)
        self.assertAlmostEqual(ca.coefficient_actual, 3.0000, places=4)

    def test_ac06_unused_theoretical_capacity_on_practical_base(self):
        """FS-0207 AC-06 [cinquini r.6882-6891]: cost of the theoretical capacity left unused with the practical
        base = 500 / 1.000 x (1.000 - 800) = 100,00. New field (see CONTRACT)."""
        center = self._center("ACC0207 AC06 idle")
        self._cost(center, 500.0, "fixed")
        self._cost(center, 1000.0, "variable")
        self.assertIn("unused_theoretical_cost", self.CA._fields,
                      "contract: cmc.capacity.analysis.unused_theoretical_cost is missing")
        ca = self._analysis(center, capacity_theoretical=1000.0, capacity_practical=800.0, capacity_actual=500.0)
        self.assertAlmostEqual(ca.unused_theoretical_cost, 100.0, places=2)
        # the idle cost on the practical base keeps its formula: 500 x 300 / 800
        self.assertAlmostEqual(ca.unused_capacity_cost, 187.5, places=2)

    # ------------------------------------------------------------------ AC-07: maintenance Z / Y

    def test_ac07_practical_vs_actual_capacity(self):
        """FS-0207 AC-07 [cinquini r.6914-7281]: CF 2.400, v 10 €/h, practical 120 h, April Z 60 h + Y 20 h.

        Practical: 2.400/120 + 10 = 30 €/h -> Z 1.800,00, Y 600,00, unused 800,00.
        Actual (80 h): 2.400/80 + 10 = 40 €/h -> Z 2.400,00, Y 800,00, nothing unused.
        Today the practical coefficient is (2.400 + 800) / 120 = 26,67 €/h."""
        center = self._center("ACC0207 maintenance", "auxiliary")
        self._cost(center, 2400.0, "fixed")
        self._cost(center, 800.0, "variable")  # v 10 €/h x 80 h worked
        ca = self._analysis(center, capacity_practical=120.0, capacity_actual=80.0)
        self.assertAlmostEqual(ca.coefficient_practical, 30.0, places=4)
        self.assertAlmostEqual(60 * ca.coefficient_practical, 1800.0, places=2)
        self.assertAlmostEqual(20 * ca.coefficient_practical, 600.0, places=2)
        self.assertAlmostEqual(ca.unused_capacity_cost, 800.0, places=2)
        self.assertAlmostEqual(ca.coefficient_actual, 40.0, places=4)
        self.assertAlmostEqual(60 * ca.coefficient_actual, 2400.0, places=2)
        self.assertAlmostEqual(20 * ca.coefficient_actual, 800.0, places=2)
        # at actual capacity the two receivers absorb the whole cost: nothing is left unused
        self.assertAlmostEqual(80 * ca.coefficient_actual, ca.total_cost, places=2)

    # ------------------------------------------------------------------ AC-01/02/04/05: Meccanica TAG and MON

    def test_ac01_ac05_meccanica_tag(self):
        """FS-0207 AC-01 + AC-05 + §8.2 (Meccanica §A.5): TAG variable 10.424,90, fixed 64.953,57,
        theoretical 2.000, practical 1.600, normal 1.500, actual 1.400 h.

        Coefficients 39,9231 (theoretical) / 48,0423 (practical) / 50,7487 (normal) / 53,8418 (actual);
        unused at practical 8.119,20. The pool is booked as own lines here (the received share of TAG is
        covered by test_received_cost_enters_fixed_pool)."""
        tag = self._center("ACC0207 TAG", "intermediate")
        self._cost(tag, 64953.57, "fixed")
        self._cost(tag, 10424.90, "variable")
        ca = self._analysis(tag, capacity_theoretical=2000.0, capacity_practical=1600.0, capacity_normal=1500.0,
                            capacity_actual=1400.0)
        self.assertAlmostEqual(ca.coefficient_theoretical, 39.9231, places=4)
        self.assertAlmostEqual(ca.coefficient_practical, 48.0423, places=4)
        self.assertAlmostEqual(ca.coefficient_normal, 50.7487, places=4)
        self.assertAlmostEqual(ca.coefficient_actual, 53.8418, places=4)
        self.assertAlmostEqual(ca.unused_capacity_cost, 8119.20, places=2)

    def test_ac02_ac04_meccanica_mon_and_total_unused(self):
        """FS-0207 AC-02 + AC-04 (Meccanica §A.5): MON variable 5.455,10, fixed 38.446,43, practical 2.400,
        actual 2.200 h -> coefficient 18,4989 €/h, unused 3.203,87; with TAG 8.119,20 the period total is 11.323,07."""
        tag = self._center("ACC0207 TAG2", "intermediate")
        mon = self._center("ACC0207 MON", "intermediate")
        self._cost(tag, 64953.57, "fixed")
        self._cost(tag, 10424.90, "variable")
        self._cost(mon, 38446.43, "fixed")
        self._cost(mon, 5455.10, "variable")
        ca_tag = self._analysis(tag, capacity_practical=1600.0, capacity_actual=1400.0)
        ca_mon = self._analysis(mon, capacity_practical=2400.0, capacity_actual=2200.0)
        self.assertAlmostEqual(ca_mon.coefficient_practical, 18.4989, places=4)
        self.assertAlmostEqual(ca_mon.unused_capacity_cost, 3203.87, places=2)
        self.assertAlmostEqual(ca_tag.unused_capacity_cost + ca_mon.unused_capacity_cost, 11323.07, places=2)

    # ------------------------------------------------------------------ E6: received cost and above practical

    def test_received_cost_enters_fixed_pool(self):
        """FS-0207 §5.2 «anche per le quote ricevute dal ribaltamento» + E6 (gap_02 RF-FC-014 (a)).

        Constructed oracle (no manual example): auxiliary P (fixed 1.000) closed directly on final F;
        F own fixed 2.000 + variable 600, practical 100 h, actual 60 h.
        CF after reallocation 3.000; v = 600/60 = 10 -> practical coefficient 30 + 10 = 40 €/h;
        unused 3.000 x 40/100 = 1.200,00. Today the analysis sees only F's own fixed cost (2.000 -> 800)."""
        provider = self._center("ACC0207 P", "auxiliary")
        final = self._center("ACC0207 F", "final")
        self._cost(provider, 1000.0, "fixed")
        self._cost(final, 2000.0, "fixed")
        self._cost(final, 600.0, "variable")
        driver = self.env["cmc.cost.driver"].create(
            {"name": "ACC0207 hours", "code": "ACC0207_H", "company_id": self.company.id}
        )
        self.env["cmc.center.service"].create({
            "provider_id": provider.id, "receiver_id": final.id, "driver_id": driver.id, "quantity": 100.0,
            "company_id": self.company.id,
        })
        closing = self.env["cmc.closing.run"].create({**PERIOD, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        self.assertAlmostEqual(closing.line_ids.filtered(lambda l: l.center_id == final).cost_received, 1000.0)
        self.assertIn("closing_run_id", self.CA._fields, "contract: cmc.capacity.analysis.closing_run_id is missing")
        ca = self._analysis(final, capacity_practical=100.0, capacity_actual=60.0, closing_run_id=closing.id)
        self.assertAlmostEqual(ca.fixed_cost, 3000.0, places=2)
        self.assertAlmostEqual(ca.coefficient_practical, 40.0, places=4)
        self.assertAlmostEqual(ca.unused_capacity_cost, 1200.0, places=2)

    def test_unused_never_negative_above_practical(self):
        """FS-0207 AC-11 + §11 «La capacità inutilizzata non è mai negativa» + E6 (gap_02 RF-FC-014 (c)).

        Fixed 1.000, practical 100 h, actual 120 h: unused 0,00 (today 1.000 - 10 x 120 = -200,00).
        The warning and the exposed over-absorption of AC-11 have no field yet: not asserted here."""
        center = self._center("ACC0207 over")
        self._cost(center, 1000.0, "fixed")
        ca = self._analysis(center, capacity_practical=100.0, capacity_actual=120.0)
        self.assertEqual(ca.unused_capacity_cost, 0.0)

    def test_received_cost_split_with_origin_ratio(self):
        """FS-0207 §7.1 step 1 + AD-129 (L2): the variable part of the received cost joins CV, not CF.

        Constructed oracle: auxiliary P fixed 600 + variable 400 closed directly on final F (100 h); F own fixed
        2.000 + variable 600, practical 100 h, actual 60 h. Received 1.000 = V 400 + F 600 -> CF 2.600,
        CV 1.000; practical coefficient 26,00 + 1.000/60 = 42,6667 €/h; unused 2.600 x 40/100 = 1.040,00.
        L1 (received all fixed): CF 3.000, coefficient 40,00, unused 1.200,00."""
        provider = self._center("ACC0207 PV", "auxiliary")
        final = self._center("ACC0207 FV", "final")
        self._cost(provider, 600.0, "fixed")
        self._cost(provider, 400.0, "variable")
        self._cost(final, 2000.0, "fixed")
        self._cost(final, 600.0, "variable")
        driver = self.env["cmc.cost.driver"].create(
            {"name": "ACC0207 hours V", "code": "ACC0207_HV", "company_id": self.company.id}
        )
        self.env["cmc.center.service"].create({
            "provider_id": provider.id, "receiver_id": final.id, "driver_id": driver.id, "quantity": 100.0,
            "company_id": self.company.id,
        })
        closing = self.env["cmc.closing.run"].create({**PERIOD, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        ca = self._analysis(final, capacity_practical=100.0, capacity_actual=60.0, closing_run_id=closing.id)
        self.assertAlmostEqual(ca.fixed_cost, 2600.0, places=2)
        self.assertAlmostEqual(ca.total_cost, 3600.0, places=2)
        self.assertAlmostEqual(ca.coefficient_practical, 26.0 + 1000.0 / 60, places=4)
        self.assertAlmostEqual(ca.unused_capacity_cost, 1040.0, places=2)
