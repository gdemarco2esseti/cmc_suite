"""C1 fix delivery - ABC card on the period rule (M137 applied to ABC, K1 / AD-123, F02).

CONTRACT (DISPATCH_fix.md §1 K1)
- The ABC card, KPI and alert read the run chosen by ``_cmc_dashboard_period_run`` (``date_from``/``date_to``):
  the latest done run that intersects the period wins over a newer run outside it; otherwise the latest overall.
- The card dict carries ``scope`` = ``period`` / ``out_of_period`` / ``unlinked`` (undated run).
- KPI and alert only with ``scope == "period"``: an out-of-period run never raises "ABC cost not assigned".
- F02: the status reference of a running period is the last closed month end (frozen clock 2026-12-31 -> 2026-11-30).
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

PERIOD = {"kind": "year", "ref": "2026-06-15"}
CARD = "abc.run"
ALERT = "abc.unassigned"
KPI = "abc.capacity"
MODEL = "cmc.abc.run"


@tagged("post_install", "-at_install")
class TestFixCourseC1DashboardAbc(TransactionCase):
    # why: the running period is capped at today; a fixed clock keeps the 2026 fixtures deterministic
    freeze_time = _freeze_time("2026-12-31 12:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "CMC C1 Dash ABC"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="cmc_c1_dash_abc_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    def _data(self):
        # the dashboard is read by a plain CMC user (role of the requirement)
        return self.env["cmc.cockpit"].with_user(self.user).with_context(allowed_company_ids=[self.company.id]).get_dashboard_data(PERIOD)

    @staticmethod
    def _item(items, key):
        return next((item for item in items if item["key"] == key), None)

    def _make_run(self, date_from, date_to, name, **outputs):
        rec = self.env[MODEL].create({"name": name, "company_id": self.company.id, "date_from": date_from, "date_to": date_to})
        rec.with_context(cmc_run_state=CMC_RUN_STATE).write({**outputs, "state": "done"})
        return rec

    def test_m137_card_prefers_run_in_period_over_newer_one_outside(self):
        # K1 / AD-123: a 2025 run computed later must not hide the 2026 run on the 2026 dashboard
        in_period = self._make_run(date(2026, 1, 1), date(2026, 12, 31), "C1 ABC 2026", total_object_cost=111.0)
        self._make_run(date(2025, 1, 1), date(2025, 12, 31), "C1 ABC 2025", total_object_cost=999.0)
        card = self._item(self._data()["cards"], CARD)
        self.assertIn(in_period.name, card["subtitle"])
        self.assertEqual(card.get("scope"), "period")
        self.assertTrue(card["in_period"])

    def test_m137_card_scope_out_of_period(self):
        # K1: only a run outside the period -> shown (safety net) with scope out_of_period
        self._make_run(date(2025, 1, 1), date(2025, 12, 31), "C1 ABC old")
        card = self._item(self._data()["cards"], CARD)
        self.assertEqual(card.get("scope"), "out_of_period")
        self.assertFalse(card["in_period"])

    def test_m137_card_scope_unlinked_for_undated_run(self):
        # K1: an undated run is not tied to the period
        self._make_run(False, False, "C1 ABC undated")
        card = self._item(self._data()["cards"], CARD)
        self.assertEqual(card.get("scope"), "unlinked")

    def test_m137_no_unassigned_alert_out_of_period(self):
        # K1 rule of use: alerts only with scope == period (a 2025 residual is not a 2026 problem)
        self._make_run(date(2025, 1, 1), date(2025, 12, 31), "C1 ABC old", unassigned_cost=50.0)
        self.assertIsNone(self._item(self._data()["alerts"], ALERT))

    def test_m137_unassigned_alert_from_run_in_period(self):
        # K1: the alert reads the in-period run even when a newer run lies outside the period
        in_period = self._make_run(date(2026, 1, 1), date(2026, 12, 31), "C1 ABC 2026", unassigned_cost=70.0)
        self._make_run(date(2025, 1, 1), date(2025, 12, 31), "C1 ABC 2025", unassigned_cost=0.0)
        alert = self._item(self._data()["alerts"], ALERT)
        self.assertIsNotNone(alert)
        self.assertEqual([list(leaf) for leaf in alert["domain"]], [["id", "=", in_period.id]])

    def test_f02_run_to_last_closed_month_is_up_to_date(self):
        # F02: on 2026-12-31 December is not closed: a run to 2026-11-30 is up to date, not "outdated"
        self._make_run(date(2026, 1, 1), date(2026, 11, 30), "C1 ABC to November")
        self.assertEqual(self._item(self._data()["cards"], CARD)["status"], "up_to_date")
