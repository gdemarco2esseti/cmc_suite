"""Fix anomalie pre-corso, corsia C6: K1 / AD-123 on the job costing card of the controller dashboard.

CONTRACT
- The card ``job_costing.jobs`` picks its run through ``cmc.cockpit._cmc_dashboard_period_run`` (K1): the latest
  computed job cost run INTERSECTING the selected period (``date_from`` / ``date_to``), else the latest computed
  one; the card carries ``scope`` (``period`` / ``out_of_period``).
"""

from odoo.tests.common import tagged

from .test_dashboard import DashboardCase

CARD = "job_costing.jobs"
MARCH = ("month", "2026-03-15")


@tagged("post_install", "-at_install")
class TestFixCourseC6Dashboard(DashboardCase):
    _login = "c6_dash_job_user"

    def _job_run(self, date_from, date_to, **figures):
        run = self.env["cmc.job.cost.run"].create({
            "name": "C6 DASH %s" % date_to, "company_id": self.company.id, "date_from": date_from, "date_to": date_to,
        })
        return self._done(run, **figures)

    def test_k1_job_card_prefers_the_run_of_the_period(self):
        # K1 / AD-123: in March the card shows the March run, not the newer December one
        march = self._job_run("2026-03-01", "2026-03-31", wip_total=100.0)
        self._job_run("2026-12-01", "2026-12-31", wip_total=999.0)
        card = self._item(self._data(*MARCH, user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "period")
        self.assertEqual(card["run_date_to"], "2026-03-31")
        self.assertRawIn(march.wip_total, card)

    def test_k1_job_card_out_of_period_when_no_run_intersects(self):
        # K1 / AD-123: only a December run, March selected -> the card shows it, flagged out of period
        self._job_run("2026-12-01", "2026-12-31", wip_total=999.0)
        card = self._item(self._data(*MARCH, user=self.user), "cards", CARD)
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])
