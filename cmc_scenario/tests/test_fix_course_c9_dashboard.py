"""C9 fix pre-corso - M113 (K1 / AD-123): the scenario card shows the run of the selected period.

Contract (DISPATCH_fix.md K1): ``_cmc_dashboard_period_run`` picks the latest computed run that intersects the period
(comparison dated by ``scenario_id.date_from/date_to``, simulation by ``version_id``), else the latest overall marked
``"out_of_period"``; the card dict carries ``"scope"`` and ``in_period = scope != "out_of_period"``.
"""

from odoo.tests import tagged

from .test_dashboard import CARD, DashboardCase


@tagged("post_install", "-at_install")
class TestFixCourseC9ScenarioDashboard(DashboardCase):
    _login = "dash_scenario_c9_user"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.v2025 = cls._version_of(2025)
        cls.v2026 = cls._version_of(2026)

    @classmethod
    def _version_of(cls, year):
        return cls.env["cmc.plan.version"].create({
            "name": "DASH c9 %s" % year, "company_id": cls.company.id, "version_type": "simulation",
            "date_from": "%s-01-01" % year, "date_to": "%s-12-31" % year,
        })

    @classmethod
    def _comparison(cls, version, delta):
        run = cls.env["cmc.scenario.comparison"].create({
            "name": "DASH c9 comparison", "company_id": cls.company.id, "evaluator_key": "dash", "scenario_id": version.id,
        })
        return cls._done(run, delta_profit=delta)

    @classmethod
    def _simulation(cls, version, p50):
        run = cls.env["cmc.scenario.simulation"].create({
            "name": "DASH c9 simulation", "company_id": cls.company.id, "evaluator_key": "dash", "version_id": version.id,
        })
        return cls._done(run, p50_output=p50)

    def test_m113_comparison_of_the_period_not_the_latest(self):
        # M113: the 2025 comparison is older than the 2026 one, but it is the one of the 2025 period
        self._comparison(self.v2025, 222.0)
        self._comparison(self.v2026, 111.0)
        card = self._item(self._data(kind="year", ref="2025-06-15", user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertRawIn(222.0, card)
        raws = [figure["raw"] for figure in card["figures"]]
        self.assertNotIn(111.0, raws)

    def test_m113_outside_any_period_shows_the_latest_marked(self):
        # M113 / AD-123: no run in the period -> the latest one, marked "outside the selected period"
        self._comparison(self.v2025, 222.0)
        self._comparison(self.v2026, 111.0)
        card = self._item(self._data(kind="month", ref="2030-01-15", user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])
        self.assertRawIn(111.0, card)

    def test_m113_simulation_of_the_period(self):
        # M113: same rule for the simulation, dated by its version
        self._simulation(self.v2025, 333.0)
        self._simulation(self.v2026, 444.0)
        card = self._item(self._data(kind="year", ref="2025-06-15", user=self.user), "cards", CARD)
        self.assertRawIn(333.0, card)
        self.assertNotIn(444.0, [figure["raw"] for figure in card["figures"]])
