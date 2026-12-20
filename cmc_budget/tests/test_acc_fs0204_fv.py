"""Fase 1 / L2 - AD-129 on the dual rate closing (FS-0204 §7.1 step 3: «quote fisse ... variabili ...»).

CONTRACT (AD-129; field names proposed in cmc_base/tests/test_acc_fs0207_fv.py)
- Provider charged with the GPK dual rate: variable received by each receiver = budget variable rate x actual
  service; fixed received = budget fixed x planned share. Stored on ``cmc.closing.line.cost_received_variable``,
  ``cost_received_fixed`` = ``cost_received - cost_received_variable``.
- Provider without a budget line in the version (actual basis): the variable share of its flows follows the
  origin ratio (provider variable / provider total), as in the base direct method.
- ``cost_initial_variable`` = actual variable cost of the center (``cmc_behavior = 'variable'`` only).

Hand-computed on the ALC-06 fixture (test_budget_gpk), March 2033, direct method:
  P (dual rate): budget fixed 6.000 + variable 4.000 on 400 planned h (R1 300, R2 100), rate 10 €/h; actual
  services R1 250, R2 150; actual cost F 6.100 + V 4.500.
    R1: F 6.000 x 300/400 = 4.500, V 10 x 250 = 2.500;  R2: F 1.500, V 1.500.
  P3 (no budget, actual basis): actual F 600 + V 400, services R1 250, R2 150.
    R1: 625 = V 250 + F 375;  R2: 375 = V 150 + F 225.
  Totals: R1 received 7.625 = V 2.750 + F 4.875; R2 3.375 = V 1.650 + F 1.725.
"""

from odoo.tests.common import tagged

from .common import CmcBudgetCase, d

MARCH = {"date_from": d(3), "date_to": d(3, 31)}


@tagged("post_install", "-at_install")
class TestAccFs0204FixedVariable(CmcBudgetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.maint = cls.env["cmc.cost.driver"].create({"name": "BUD FV maintenance hours", "code": "BUDFVM"})
        cls.provider = cls._center("BUD FV gpk P", "auxiliary")
        cls.p3 = cls._center("BUD FV actual P3", "auxiliary")
        cls.r1 = cls._center("BUD FV R1")
        cls.r2 = cls._center("BUD FV R2")
        cls.version = cls._version(name="BUD FV gpk 2033")
        cls._line(cls.version, cls.provider, 3, 6000.0, element=cls.rent, driver_id=cls.maint.id)
        cls._line(cls.version, cls.provider, 3, 4000.0, element=cls.energy, behavior="variable", driver_id=cls.maint.id)
        cls._qty(cls.maint, cls.r1, 3, 300.0, version=cls.version)
        cls._qty(cls.maint, cls.r2, 3, 100.0, version=cls.version)
        for provider in (cls.provider, cls.p3):
            for receiver, qty in ((cls.r1, 250.0), (cls.r2, 150.0)):
                cls.env["cmc.center.service"].create(
                    {"provider_id": provider.id, "receiver_id": receiver.id, "driver_id": cls.maint.id, "quantity": qty}
                )
        cls._cost(cls.provider, 6100.0, d(3, 10))
        cls._cost(cls.provider, 4500.0, d(3, 10), element=cls.energy, behavior="variable")
        cls._cost(cls.p3, 600.0, d(3, 10))
        cls._cost(cls.p3, 400.0, d(3, 10), element=cls.energy, behavior="variable")

    def _close(self):
        self._approve(self.version)
        run = self.env["cmc.closing.run"].with_user(self.manager).create({
            "name": "BUD FV gpk", "method": "direct", **MARCH, "allocation_basis": "dual_rate",
            "gpk_version_id": self.version.id,
        })
        run.action_compute()
        return run.sudo()

    def _line_of(self, run, center):
        return run.line_ids.filtered(lambda line: line.center_id == center)

    def test_ad129_dual_rate_variable_is_rate_times_actual_service(self):
        # AD-129 / FS-0204 §7.1: V = 10 €/h x actual hours, F = budget fixed x planned share; P3 by origin ratio
        line_fields = self.env["cmc.closing.line"]._fields
        self.assertIn("cost_received_variable", line_fields, "AD-129 contract: cmc.closing.line.cost_received_variable is missing")
        run = self._close()
        self.assertRecordValues(
            self._line_of(run, self.r1) | self._line_of(run, self.r2),
            [
                {"cost_received": 7625.0, "cost_received_variable": 2750.0, "cost_received_fixed": 4875.0},
                {"cost_received": 3375.0, "cost_received_variable": 1650.0, "cost_received_fixed": 1725.0},
            ],
        )

    def test_ad129_dual_rate_f_plus_v_equals_received(self):
        # AD-129 I2: on every line fixed + variable = received; the provider keeps its variance (600) apart
        self.assertIn("cost_initial_variable", self.env["cmc.closing.line"]._fields,
                      "AD-129 contract: cmc.closing.line.cost_initial_variable is missing")
        run = self._close()
        currency = run.company_id.currency_id
        for line in run.line_ids:
            self.assertEqual(
                currency.compare_amounts(line.cost_received_fixed + line.cost_received_variable, line.cost_received), 0,
                "%s: F + V != received" % line.center_id.name,
            )
        self.assertRecordValues(
            self._line_of(run, self.provider),
            [{"cost_initial_variable": 4500.0, "cost_distributed": 10000.0, "cost_residual": 600.0}],
        )
        self.assertTrue(run.fv_split_computed)
