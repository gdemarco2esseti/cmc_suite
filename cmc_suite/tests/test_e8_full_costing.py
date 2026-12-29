"""Lot E8 across modules: full costing reads the generated figurative lines at the economic-technical level only
(FS-0109 §2, §8.3, RF-INT-018; AD-207).

Contract: docs/plans/2026-12-21-lotto-E8-contract.md §5. ``cmc_full_costing`` depends on ``cmc_base`` only and the generator
lives in ``cmc_account``: only the suite sees both, so the figurative line here comes from the real generator.
Fixture as ``cmc_full_costing/tests/test_costing_levels.py`` (TS-002/TS-006), October 2026:
Z 1,000.00 and W 600.00 (final centres), period centre 200.00; P1 / P2 drivers Z 60/40, W 30/30 (units P1 90, P2 70).
Without figuratives: P1 industrial 950.00, period share 112.50, full 1,062.50; P2 780.00, 87.50, 867.50.
The generated rent of 2,500.00 sits on Z: it must not enter Z's pool (industrial stays 950.00) and is spread by units at
the economic-technical level only: P1 2,500.00 x 90 / 160 = 1,406.25, P2 1,093.75.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_full_costing.tests.produced_common import produced_measure

OCT = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_LAST = date(2026, 10, 31)
OVERLAP = r"The nature E8 Affitto figurativo has both a figurative cost and figurative lines in the period: it is counted twice"


@tagged("post_install", "-at_install")
class TestE8FullCosting(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        AA, AL = cls.env["account.analytic.account"], cls.env["account.analytic.line"]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "E8 Ore", "code": "E8H"})
        cls.z = AA.create({"name": "E8 Z", "plan_id": cls.plan.id, "cmc_center_type": "final"})
        cls.w = AA.create({"name": "E8 W", "plan_id": cls.plan.id, "cmc_center_type": "final"})
        cls.comm = AA.create({"name": "E8 Commerciale", "plan_id": cls.plan.id, "cmc_is_period": True})
        for center, amount in ((cls.z, 1000.0), (cls.w, 600.0), (cls.comm, 200.0)):
            AL.create({"name": "E8 c", "account_id": center.id, "amount": -amount, "cmc_behavior": "fixed", "date": OCT_DAY})
        cls.p1 = cls.env["product.product"].create({"name": "E8 P1", "standard_price": 50})
        cls.p2 = cls.env["product.product"].create({"name": "E8 P2", "standard_price": 80})
        cls.produced = produced_measure(cls.env, cls.p1 | cls.p2, OCT_DAY)
        cls.n_rent = cls.env["cmc.cost.element"].create({"name": "E8 Affitto figurativo", "code": "E8FCRENT", "cmc_kind": "figurative"})
        cls.n_other = cls.env["cmc.cost.element"].create({"name": "E8 Interessi figurativi", "code": "E8FCINT", "cmc_kind": "figurative"})

    def _generate_rent(self):
        """FS-0109 AC-02 on Z: the real generator writes 2,500.00 of figurative rent for October."""
        self.env["cmc.figurative.setting"].create({
            "company_id": self.company.id, "figurative_type": "rent", "element_id": self.n_rent.id, "center_id": self.z.id,
            "date_from": OCT, "monthly_rent": 2500.00, "property_name": "Magazzino del titolare",
        })
        lines = self.env["cmc.figurative.setting"]._cmc_generate(self.company, OCT)["lines"]
        self.assertEqual(round(-sum(lines.mapped("amount")), 2), 2500.00, "precondition: the rent is generated")

    def _closing(self):
        closing = self.env["cmc.closing.run"].create({"name": "E8 Chiusura", "method": "direct", "date_from": OCT, "date_to": OCT_LAST})
        closing.action_compute()
        return closing

    def _run(self, closing):
        lines = [
            {"center_id": self.z.id, "product_id": self.p1.id, "driver_id": self.driver.id, "driver_qty": 60},
            {"center_id": self.z.id, "product_id": self.p2.id, "driver_id": self.driver.id, "driver_qty": 40},
            {"center_id": self.w.id, "product_id": self.p1.id, "driver_id": self.driver.id, "driver_qty": 30},
            {"center_id": self.w.id, "product_id": self.p2.id, "driver_id": self.driver.id, "driver_qty": 30},
        ]
        run = self.env["cmc.costing.run"].create({
            "name": "E8 Costing", "closing_run_id": closing.id, "date_from": OCT, "date_to": OCT_LAST, "base": "multiple",
            "produced_measure_id": self.produced.id, "product_ids": [(6, 0, (self.p1 | self.p2).ids)],
            "line_ids": [(0, 0, line) for line in lines],
        })
        run.action_compute()
        return run

    def test_closing_pool_ignores_the_generated_figurative(self):
        """FS-0109 §8.3 / AD-207: the closing (a caller of ``_cmc_cost_groups``) freezes Z at 1,000.00, not 3,500.00."""
        self._generate_rent()
        closing = self._closing()
        line = closing.line_ids.filtered(lambda row: row.center_id == self.z)
        self.assertEqual(round(line.cost_initial, 2), 1000.00)

    def test_industrial_cost_unchanged_figurative_at_economic_level(self):
        """RF-INT-018 / FS-0109 §2: the figurative rent never values the product (industrial and full unchanged) and enters
        the economic-technical cost only, spread by units: P1 +1,406.25, P2 +1,093.75."""
        self._generate_rent()
        run = self._run(self._closing())
        self.assertRecordValues(run.result_ids.sorted(lambda r: r.product_id.id), [
            {"product_id": self.p1.id, "cost_industriale": 950.00, "cost_complessivo": 1062.50, "cost_figurativo": 1406.25,
             "cost_economico_tecnico": 2468.75},
            {"product_id": self.p2.id, "cost_industriale": 780.00, "cost_complessivo": 867.50, "cost_figurativo": 1093.75,
             "cost_economico_tecnico": 1961.25},
        ])
        self.assertFalse(run.figurative_overlap_warning)

    def test_overlap_with_legacy_figurative_cost_warns(self):
        """AD-207: a legacy figurative cost with the same nature as the generated lines in the same month counts twice: the
        run says so; a legacy cost of another nature does not."""
        self._generate_rent()
        Legacy = self.env["cmc.figurative.cost"]
        other = Legacy.create({"name": "E8 interessi", "cost_element_id": self.n_other.id, "method": "lump", "amount": 100.0,
                               "date_from": OCT, "date_to": OCT_LAST})
        run = self._run(self._closing())
        self.assertFalse(run.figurative_overlap_warning)
        other.cost_element_id = self.n_rent
        run.invalidate_recordset(["figurative_overlap_warning"])
        self.assertRegex(run.figurative_overlap_warning or "", OVERLAP)
