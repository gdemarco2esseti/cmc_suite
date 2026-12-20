"""Acceptance FS-0101 / FS-0202 (E3, cmc_base side) - one definition of the cost base, also for responsibility centers.

Fase 1 «Numeri giusti», lotto L1, error E3 (docs/plans/2026-12-17-fase1-numeri-giusti.md §2;
21_audit_tecnico_trasversale.md R2).

CONTRACT
- ``cmc.responsibility.center._cmc_center_figures`` reads the cost with the ONE cost base
  (``account.analytic.line._cmc_cost_base_domain()``, the same read by ``_cmc_cost_groups``) instead of its own
  ``amount < 0`` rule (``cmc_responsibility.py:97``); relocation lines keep counting as cost (they net out).
- So, for the same centers and period: controllable + non controllable cost = ``_cmc_cost_groups`` cost, and
  revenue = the lines OUT of the cost base.

Constructed oracle (no manual example): center with a fixed cost of 1.000 and a classified reversal of 100
(a positive line with a behaviour, no GL account: in the cost base, it reduces the cost) and an unclassified
revenue of 500. Cost base 900, revenue 500. Today the responsibility report says cost 1.000 and revenue 600.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

SPAN = (date(2027, 1, 1), date(2027, 1, 31))
DAY = date(2027, 1, 15)


@tagged("post_install", "-at_install")
class TestAccFs0101OneCostBase(TransactionCase):
    """E3: the responsibility report and the cost engines read the same cost base."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.company = cls.env["res.company"].create({"name": "ACC FS-0101 Co", "currency_id": eur.id})
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "ACC0101 center", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        AL = cls.env["account.analytic.line"]
        for name, amount, behavior in (("cost", -1000.0, "fixed"), ("reversal", 100.0, "fixed"), ("revenue", 500.0, False)):
            AL.create({"name": "ACC0101 %s" % name, "account_id": cls.center.id, "amount": amount, "date": DAY,
                       "company_id": cls.company.id, "cmc_behavior": behavior})
        cls.resp = cls.env["cmc.responsibility.center"].create({
            "name": "ACC0101 resp", "company_id": cls.company.id, "responsibility_type": "profit",
            "owner_id": cls.env.user.id, "center_ids": [(6, 0, cls.center.ids)],
        })

    def test_fixture_cost_base(self):
        """FS-0101 (AD-124): guard - the cost base of the center is 1.000 - 100 = 900."""
        cost = self.center._cmc_cost_groups(*SPAN, company=self.company)
        self.assertAlmostEqual(cost.get(self.center.id, 0.0), 900.0, places=2)

    def test_responsibility_cost_is_the_cost_base(self):
        """FS-0202 §8.3 + E3: the responsibility cost equals the cost base (900), not the negative lines (1.000)."""
        figures = self.resp._cmc_responsibility_summary(*SPAN)[self.resp.id]
        cost = self.center._cmc_cost_groups(*SPAN, company=self.company).get(self.center.id, 0.0)
        self.assertAlmostEqual(figures["controllable_cost"] + figures["non_controllable_cost"], cost, places=2)
        self.assertAlmostEqual(figures["controllable_cost"] + figures["non_controllable_cost"], 900.0, places=2)

    def test_responsibility_revenue_is_outside_the_cost_base(self):
        """FS-0202 §8.3 + E3: revenue 500 (the classified reversal is a cost correction, not revenue); result 500 - 900."""
        figures = self.resp._cmc_responsibility_summary(*SPAN)[self.resp.id]
        self.assertAlmostEqual(figures["revenue"], 500.0, places=2)
        self.assertAlmostEqual(figures["result"], -400.0, places=2)
