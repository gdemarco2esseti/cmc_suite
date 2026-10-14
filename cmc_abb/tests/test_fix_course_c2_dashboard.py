"""C2 / K1 (AD-123) - the ABB card shows the computation of the selected period.

CONTRACT: ``_cmc_dashboard_abb_card`` uses ``_cmc_dashboard_period_run`` with the dates of the volume version
(``("source_version_id.date_from", "source_version_id.date_to")``) and ``[("baseline_run_id", "=", False)]``, and
passes the returned ``scope`` to ``_cmc_dashboard_card``: the last computed official run whose volume version
intersects the period (scope ``period``), else the last one with scope ``out_of_period``. What-if runs never.
"""

from odoo.tests import tagged

from .test_dashboard import CARD, DashboardCase


@tagged("post_install", "-at_install")
class TestFixCourseC2Dashboard(DashboardCase):
    _login = "dash_abb_c2_user"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Version = cls.env["cmc.plan.version"]
        cls.v26 = Version.create({"name": "C2 DASH 2026", "company_id": cls.company.id, "date_from": "2026-01-01", "date_to": "2026-12-31"})
        cls.v27 = Version.create({"name": "C2 DASH 2027", "company_id": cls.company.id, "date_from": "2027-01-01", "date_to": "2027-12-31"})
        cls.measure = cls.env["cmc.cost.driver"].create({
            "name": "C2 DASH output", "code": "C2DASHOUT", "measure_kind": "statistical", "company_id": cls.company.id,
        })

    @classmethod
    def _abb(cls, version, baseline=None, **figures):
        abb = cls.env["cmc.abb.run"].create({
            "name": "C2 DASH ABB %s" % version.name, "company_id": cls.company.id, "source_version_id": version.id,
            "output_measure_id": cls.measure.id, "baseline_run_id": baseline.id if baseline else False,
        })
        return cls._done(abb, **figures)

    def test_k1_card_shows_the_run_of_the_period(self):
        # K1 / AD-123: in 2026 the card shows the 2026 budget, not the newer 2027 one
        self._abb(self.v26, total_budgeted_cost=100.0, total_assigned_cost=80.0, total_unused_cost=20.0)
        self._abb(self.v27, total_budgeted_cost=5000.0, total_assigned_cost=4200.0, total_unused_cost=800.0)
        card = self._item(self._data(kind="year", ref="2026-06-15"), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertRawIn(100.0, card)
        self.assertNotIn(5000.0, [f["raw"] for f in card["figures"]])

    def test_k1_card_out_of_period(self):
        # K1 / AD-123: no budget for 2025 -> the last one is shown, marked outside the period
        self._abb(self.v27, total_budgeted_cost=5000.0, total_assigned_cost=4200.0, total_unused_cost=800.0)
        card = self._item(self._data(kind="year", ref="2025-06-15"), "cards", CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])

    def test_k1_what_if_of_the_period_is_ignored(self):
        # K1 / F3: a newer what-if on the same period is a scenario, not the budget
        base = self._abb(self.v26, total_budgeted_cost=100.0, total_assigned_cost=80.0, total_unused_cost=20.0)
        self._abb(self.v26, baseline=base, total_budgeted_cost=9999.0, total_assigned_cost=9000.0, total_unused_cost=999.0)
        card = self._item(self._data(kind="year", ref="2026-06-15"), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertRawIn(100.0, card)
