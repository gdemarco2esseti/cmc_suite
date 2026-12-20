"""Fix pre-course, lane C8: F22 + F23 on the cockpit (K1 / AD-123, "the run of the period").

CONTRACT
- The card ``profitability.run``, the KPI and the alert read ``_cmc_dashboard_period_run(period, cmc.profit.run, ...)``:
  the last done run intersecting the period, else the last done one (scope ``out_of_period``).
- The alert ``profitability.unassigned`` is computed only with scope ``period`` and fires when ``unassigned_cost``
  < 0 (F22, natural sign), amount = |unassigned_cost|, domain [("id", "=", run id)].
"""

from odoo.tests import tagged

from .test_dashboard import ALERT, CARD, DashboardCase


@tagged("post_install", "-at_install")
class TestFixCourseC8Dashboard(DashboardCase):
    _login = "dash_profit_c8_user"

    @classmethod
    def _profit(cls, date_from, date_to, **figures):
        profit = cls.env["cmc.profit.run"].create({
            "name": "C8 profit %s" % date_to, "company_id": cls.company.id, "date_from": date_from, "date_to": date_to,
        })
        return cls._done(profit, **figures)

    def test_k1_card_and_alert_on_run_of_the_period(self):
        # F23 / AD-123: a newer run of 2027 does not hide the 2026 run when 2026 is the period (CMC user)
        in_period = self._profit("2026-01-01", "2026-06-30", revenue_total=1000.0, unassigned_cost=-300.0)
        self._profit("2027-01-01", "2027-12-31", revenue_total=9999.0, unassigned_cost=0.0)
        data = self._data(user=self.user)
        card = self._item(data, "cards", CARD)
        self.assertEqual((card["scope"], card["run_date_to"]), ("period", "2026-06-30"))
        alert = self._item(data, "alerts", ALERT)
        self.assertTrue(alert)
        self.assertEqual([list(term) for term in alert["domain"]], [["id", "=", in_period.id]])
        self.assertAlmostEqual(alert["amount"], 300.0, places=2)

    def test_k1_no_alert_for_run_out_of_period(self):
        # AD-123: a run outside the period is shown (muted card) but raises no alert, whatever its figures
        self._profit("2025-01-01", "2025-12-31", revenue_total=1000.0, unassigned_cost=-300.0)
        data = self._data(user=self.user)
        self.assertEqual(self._item(data, "cards", CARD)["scope"], "out_of_period")
        self.assertIsNone(self._item(data, "alerts", ALERT))
