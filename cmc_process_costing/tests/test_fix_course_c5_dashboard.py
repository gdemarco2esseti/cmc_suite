"""Fix anomalie pre-corso, corsia C5: K1 / AD-123 on the process costing card of the controller dashboard.

CONTRACT
- The card ``process_costing.run`` picks its run through ``cmc.cockpit._cmc_dashboard_period_run`` (K1): the latest
  computed run INTERSECTING the selected period, else the latest computed one; the card carries ``scope``
  (``period`` / ``out_of_period``).
- The alert ``process_costing.control_difference`` is raised only for a run with ``scope == "period"``.
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

CARD = "process_costing.run"
ALERT = "process_costing.control_difference"
MARCH = {"kind": "month", "ref": "2026-03-15"}


@tagged("post_install", "-at_install")
class TestFixCourseC5Dashboard(TransactionCase):
    # why: a fixed clock keeps the 2026 periods closed
    freeze_time = _freeze_time("2026-12-31 12:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "C5 Dash Process"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="c5_dash_process_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "C5 DASH dept", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.product = cls.env["product.product"].create({"name": "C5 DASH output"})

    def _data(self, period):
        return (
            self.env["cmc.cockpit"].with_user(self.user).with_context(allowed_company_ids=[self.company.id])
            .get_dashboard_data(period)
        )

    @staticmethod
    def _item(items, key):
        return next((item for item in items if item["key"] == key), None)

    def _done_run(self, date_from, date_to, **outputs):
        run = self.env["cmc.process.run"].create({
            "name": "C5 DASH %s" % date_to, "company_id": self.company.id, "center_id": self.center.id,
            "product_id": self.product.id, "date_from": date_from, "date_to": date_to,
        })
        run.with_context(cmc_run_state=CMC_RUN_STATE).write({**outputs, "state": "done"})
        return run

    def test_k1_card_prefers_the_run_of_the_period(self):
        # K1 / AD-123: in March the card shows the March run, not the newer December one
        march = self._done_run(date(2026, 3, 1), date(2026, 3, 31), transferred_out_cost=10.0)
        self._done_run(date(2026, 12, 1), date(2026, 12, 31), transferred_out_cost=99.0)
        card = self._item(self._data(MARCH)["cards"], CARD)
        self.assertEqual(card["scope"], "period")
        self.assertEqual(card["run_date_to"], "2026-03-31")
        self.assertIn(march.name, card["subtitle"])

    def test_k1_card_out_of_period_when_no_run_intersects(self):
        # K1 / AD-123: only a December run, March selected -> the card shows it, flagged out of period
        self._done_run(date(2026, 12, 1), date(2026, 12, 31), transferred_out_cost=99.0)
        card = self._item(self._data(MARCH)["cards"], CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])

    def test_k1_no_alert_from_an_out_of_period_run(self):
        # K1 / AD-123: alerts are computed only on a run of the period
        self._done_run(date(2026, 12, 1), date(2026, 12, 31), control_difference=3.0)
        self.assertIsNone(self._item(self._data(MARCH)["alerts"], ALERT))

    def test_k1_alert_from_the_run_of_the_period(self):
        # K1 / AD-123 (guard): a broken control total in the selected month still raises the alert
        self._done_run(date(2026, 3, 1), date(2026, 3, 31), control_difference=3.0)
        self._done_run(date(2026, 12, 1), date(2026, 12, 31), control_difference=0.0)
        self.assertIsNotNone(self._item(self._data(MARCH)["alerts"], ALERT))
