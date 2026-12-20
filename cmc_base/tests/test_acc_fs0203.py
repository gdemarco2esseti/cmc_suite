"""Acceptance FS-0203 (E5) - the closing reads the services valid in the period.

Fase 1 «Numeri giusti», lotto L1, error E5 (docs/plans/2026-12-17-fase1-numeri-giusti.md §2).

CONTRACT
- ``cmc.closing.run._proportion_maps`` reads only the ``cmc.center.service`` rows valid in at least part of
  ``[date_from, date_to]`` of the run, with the same rule already used by the budget closing and the data
  check: ``cmc.center.service._cmc_period_domain(date_from, date_to)`` (empty bound = unbounded).
- An expired service (``date_to`` before the period) and a service not yet started (``date_from`` after the
  period) change no figure of the closing.

Manual case [cinquini r.5570-5650], FS-0203 AC-06 / AC-07:
  A cost 20.000, 800 h of which 300 to B and 500 to the final F1;
  B cost 30.000, 500 h of which 100 to A and 400 to the final F2.
  Reciprocal: A = 20.000 + 100/500 B, B = 30.000 + 300/800 A -> A 28.108,11, B 40.540,54;
    F1 gets 500/800 A = 17.567,57, F2 gets 400/500 B = 32.432,43, total 50.000,00.
  Step-down, A first: A gives 7.500,00 to B and 12.500,00 to F1; B closes 37.500,00 on F2; total 50.000,00.
Two finals (F1 served only by A, F2 only by B) so the share of each auxiliary is readable on its own final.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

PERIOD = {"date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31)}
DAY = date(2027, 1, 15)


@tagged("post_install", "-at_install")
class TestAccFs0203ServiceValidity(TransactionCase):
    """FS-0203 AC-06/AC-07 + E5: the closing of January ignores services that are not valid in January."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eur = cls.env.ref("base.EUR")
        eur.active = True
        # dedicated company: the closing aggregates every center and service of its company, demo data must not leak in
        cls.company = cls.env["res.company"].create({"name": "ACC FS-0203 Co", "currency_id": eur.id})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.driver = cls.env["cmc.cost.driver"].create(
            {"name": "ACC0203 hours", "code": "ACC0203_H", "company_id": cls.company.id}
        )
        cls.aux_a = cls._center("ACC0203 A", "auxiliary")
        cls.aux_b = cls._center("ACC0203 B", "auxiliary")
        cls.f1 = cls._center("ACC0203 F1", "final")
        cls.f2 = cls._center("ACC0203 F2", "final")
        for center, amount in ((cls.aux_a, 20000.0), (cls.aux_b, 30000.0)):
            cls.env["account.analytic.line"].create({
                "name": "ACC0203 cost", "account_id": center.id, "amount": -amount, "date": DAY,
                "company_id": cls.company.id, "cmc_behavior": "fixed",
            })
        # the services of the manual, valid from January 2027 on
        cls._service(cls.aux_a, cls.aux_b, 300, date_from=date(2027, 1, 1))
        cls._service(cls.aux_a, cls.f1, 500, date_from=date(2027, 1, 1))
        cls._service(cls.aux_b, cls.aux_a, 100, date_from=date(2027, 1, 1), date_to=date(2027, 1, 31))
        cls._service(cls.aux_b, cls.f2, 400, date_from=date(2027, 1, 1))

    @classmethod
    def _center(cls, name, ctype):
        return cls.env["account.analytic.account"].create(
            {"name": name, "plan_id": cls.plan.id, "cmc_center_type": ctype, "company_id": cls.company.id}
        )

    @classmethod
    def _service(cls, provider, receiver, qty, date_from=False, date_to=False):
        return cls.env["cmc.center.service"].create({
            "provider_id": provider.id, "receiver_id": receiver.id, "driver_id": cls.driver.id,
            "quantity": qty, "company_id": cls.company.id, "date_from": date_from, "date_to": date_to,
        })

    def _add_stale_services(self):
        """Services of other periods on the same keys: an expired A->F1 agreement (until 2026)
        and a not-yet-started B->A agreement (from February 2027). Neither is valid in January."""
        self._service(self.aux_a, self.f1, 1000, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))
        self._service(self.aux_b, self.aux_a, 900, date_from=date(2027, 2, 1))

    def _run(self, method, **kw):
        run = self.env["cmc.closing.run"].create({**PERIOD, "company_id": self.company.id, "method": method, **kw})
        run.action_compute()
        return run

    def _step_a_first(self):
        return self._run("step_down", step_order="manual", step_ids=[
            (0, 0, {"sequence": 1, "center_id": self.aux_a.id}),
            (0, 0, {"sequence": 2, "center_id": self.aux_b.id}),
        ])

    def _figures(self, run):
        line = {center: run.line_ids.filtered(lambda l, c=center: l.center_id == c) for center in
                (self.aux_a, self.aux_b, self.f1, self.f2)}
        return {
            "A": line[self.aux_a].cost_distributed, "B": line[self.aux_b].cost_distributed,
            "B_received": line[self.aux_b].cost_received,
            "F1": line[self.f1].cost_received, "F2": line[self.f2].cost_received,
        }

    def _assert_reciprocal_manual(self, run):
        fig = self._figures(run)
        self.assertAlmostEqual(fig["A"], 28108.11, places=2, msg="reciprocal: total cost of A")
        self.assertAlmostEqual(fig["B"], 40540.54, places=2, msg="reciprocal: total cost of B")
        self.assertAlmostEqual(fig["F1"], 17567.57, places=2, msg="reciprocal: finals get from A")
        self.assertAlmostEqual(fig["F2"], 32432.43, places=2, msg="reciprocal: finals get from B")
        self.assertAlmostEqual(fig["F1"] + fig["F2"], 50000.0, places=2)

    def _assert_step_down_manual(self, run):
        fig = self._figures(run)
        self.assertAlmostEqual(fig["B_received"], 7500.0, places=2, msg="step-down: A gives B")
        self.assertAlmostEqual(fig["B"], 37500.0, places=2, msg="step-down: B closes")
        self.assertAlmostEqual(fig["F1"], 12500.0, places=2, msg="step-down: A closes on the finals")
        self.assertAlmostEqual(fig["F2"], 37500.0, places=2)
        self.assertAlmostEqual(fig["F1"] + fig["F2"], 50000.0, places=2)

    # ------------------------------------------------------------------ manual case, services all valid

    def test_ac06_reciprocal_manual_case(self):
        """FS-0203 AC-06 [cinquini r.5570-5650]: reciprocal A 28.108,11, B 40.540,54, finals 17.567,57 + 32.432,43.

        Conformance anchor of the expired-service tests below (expected green before and after E5)."""
        self._assert_reciprocal_manual(self._run("reciprocal"))

    def test_ac07_step_down_manual_case(self):
        """FS-0203 AC-07 [cinquini r.5570-5650]: step-down A first, A 7.500 to B, B closes 37.500, A 12.500 to finals.

        Conformance anchor of the expired-service tests below (expected green before and after E5)."""
        self._assert_step_down_manual(self._step_a_first())

    # ------------------------------------------------------------------ E5: services out of the period

    def test_ac06_reciprocal_ignores_services_out_of_period(self):
        """FS-0203 AC-06 + E5 [cinquini r.5570-5650]: an expired and a not-yet-started service change nothing.

        Today ``_proportion_maps`` sums every service of the provider whatever its dates: A gets a base of
        300 + 500 + 1.000 h and B of 100 + 900 + 400 h, and the manual figures are lost."""
        self._add_stale_services()
        self._assert_reciprocal_manual(self._run("reciprocal"))

    def test_ac07_step_down_ignores_services_out_of_period(self):
        """FS-0203 AC-07 + E5 [cinquini r.5570-5650]: same stale services, step-down A first, same figures."""
        self._add_stale_services()
        self._assert_step_down_manual(self._step_a_first())

    def test_direct_ignores_expired_service(self):
        """FS-0203 §5.1 «Valida dal / al» + E5: the direct method too reads only January's services.

        Direct: A closes 20.000 on its finals only (F1 500 h) -> F1 20.000; B closes 30.000 on F2 (400 h).
        An expired A->F2 of 200 h (2026) would today move 20.000 x 200/700 = 5.714,29 from F1 to F2."""
        self._service(self.aux_a, self.f2, 200, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))
        fig = self._figures(self._run("direct"))
        self.assertAlmostEqual(fig["F1"], 20000.0, places=2)
        self.assertAlmostEqual(fig["F2"], 30000.0, places=2)
