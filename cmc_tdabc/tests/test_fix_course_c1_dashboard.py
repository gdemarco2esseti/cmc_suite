"""C1 fix delivery - TDABC card on the period rule and weighted capacity use (M137, K1 / AD-123).

CONTRACT (DISPATCH_fix.md §1 K1, ADR M137)
- Card, KPI and alert read the run chosen by ``_cmc_dashboard_period_run``: the latest done run intersecting the
  period wins over a newer run outside it. The card carries ``scope``.
- KPI and alert only with ``scope == "period"``: out of the period the KPI is "—" (raw None) and no alert.
- Capacity use = average WEIGHTED on the practical capacity of the resources (Σ required / Σ capacity of the
  chosen scenario), no longer the plain average per resource.
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

PERIOD = {"kind": "year", "ref": "2026-06-15"}
CARD = "tdabc.run"
ALERT = "tdabc.over_capacity"
KPI = "tdabc.capacity"
MODEL = "cmc.tdabc.run"
Y_FROM, Y_TO = date(2026, 1, 1), date(2026, 12, 31)
OLD_FROM, OLD_TO = date(2025, 1, 1), date(2025, 12, 31)


@tagged("post_install", "-at_install")
class TestFixCourseC1DashboardTdabc(TransactionCase):
    # why: the running period is capped at today; a fixed clock keeps the 2026 fixtures deterministic
    freeze_time = _freeze_time("2026-12-31 12:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "CMC C1 Dash TDABC"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="cmc_c1_dash_tdabc_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        Resource = cls.env["cmc.tdabc.resource"]
        # capacities 1000 and 500 min (util 100 %): weights 2:1
        cls.res_a = Resource.create({"name": "C1 press", "cost": 1000.0, "theoretical_time": 1000.0, "util_factor": 100.0,
                                     "company_id": cls.company.id})
        cls.res_b = Resource.create({"name": "C1 lathe", "cost": 500.0, "theoretical_time": 500.0, "util_factor": 100.0,
                                     "company_id": cls.company.id})

    def _data(self):
        # the dashboard is read by a plain CMC user (role of the requirement)
        return self.env["cmc.cockpit"].with_user(self.user).with_context(allowed_company_ids=[self.company.id]).get_dashboard_data(PERIOD)

    @staticmethod
    def _item(items, key):
        return next((item for item in items if item["key"] == key), None)

    def _make_run(self, rows, name, date_from=Y_FROM, date_to=Y_TO):
        """rows: dicts of cmc.tdabc.capacity.result values (run_id added)."""
        rec = self.env[MODEL].create({"name": name, "company_id": self.company.id, "date_from": date_from, "date_to": date_to})
        self.env["cmc.tdabc.capacity.result"].with_context(cmc_run_state=CMC_RUN_STATE).create([{"run_id": rec.id, **row} for row in rows])
        rec.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        return rec

    def _row(self, resource, required, unused, over=False, scenario="manual", unused_cost=0.0):
        cap = required + unused
        return {"scenario": scenario, "resource_id": resource.id, "required_time": required, "unused_time": unused,
                "capacity_use_pct": required / cap * 100.0 if cap else 0.0, "over_capacity": over, "unused_cost": unused_cost}

    @staticmethod
    def _use_pct(card):
        return next(f["raw"] for f in card["figures"] if f["key"] == "tdabc.use_pct")

    def test_m137_card_prefers_run_in_period_over_newer_one_outside(self):
        # M137 / K1: a 2025 run computed later must not hide the 2026 run on the 2026 dashboard
        in_period = self._make_run([self._row(self.res_a, 400.0, 600.0)], "C1 TD 2026")
        self._make_run([self._row(self.res_a, 900.0, 100.0)], "C1 TD 2025", OLD_FROM, OLD_TO)
        card = self._item(self._data()["cards"], CARD)
        self.assertIn(in_period.name, card["subtitle"])
        self.assertEqual(card.get("scope"), "period")
        self.assertAlmostEqual(self._use_pct(card), 40.0, places=2)

    def test_m137_capacity_use_weighted_on_capacity(self):
        # M137: press 900/1000 (90 %) and lathe 50/500 (10 %): weighted 950/1500 = 63.33 %, not the plain 50 %
        self._make_run([self._row(self.res_a, 900.0, 100.0), self._row(self.res_b, 50.0, 450.0)], "C1 TD weighted")
        self.assertAlmostEqual(self._use_pct(self._item(self._data()["cards"], CARD)), 950.0 / 1500.0 * 100.0, places=2)

    def test_m137_kpi_dash_when_only_run_is_out_of_period(self):
        # K1 rule of use: a 2025 unused capacity is not the 2026 figure -> KPI "—" (raw None), card out_of_period
        self._make_run([self._row(self.res_a, 400.0, 600.0, unused_cost=600.0)], "C1 TD old", OLD_FROM, OLD_TO)
        data = self._data()
        kpi = self._item(data["kpis"], KPI)
        self.assertIsNotNone(kpi)
        self.assertIsNone(kpi["raw"])
        self.assertEqual(self._item(data["cards"], CARD).get("scope"), "out_of_period")

    def test_m137_no_over_capacity_alert_out_of_period(self):
        # K1 rule of use: over capacity in 2025 is no 2026 alert
        self._make_run([self._row(self.res_a, 1200.0, -200.0, over=True)], "C1 TD old over", OLD_FROM, OLD_TO)
        self.assertIsNone(self._item(self._data()["alerts"], ALERT))
