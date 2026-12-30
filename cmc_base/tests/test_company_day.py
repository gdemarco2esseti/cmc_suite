"""One rule for the day and the month of a date and time: those of the company (DL-546, DL-547)."""

from datetime import date, datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models import cmc_utils

from .day_common import SUMMER, WINTER, CompanyDayMixin

JAN, FEB = date(2026, 1, 1), date(2026, 2, 1)


@tagged("post_install", "-at_install")
class TestCompanyDay(CompanyDayMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "Night Srl"})

    def setUp(self):
        super().setUp()
        self._set_company_zone(self.company)

    def test_day_of_the_company_whoever_asks(self):
        for env in self._callers():
            for moment, day in (WINTER, SUMMER):
                self.assertEqual(cmc_utils.company_day(self.company.with_env(env), moment), day)

    def test_day_is_now_by_default(self):
        with freeze_time(WINTER[0]):
            self.assertEqual(cmc_utils.company_day(self.company), WINTER[1])

    def test_timezone_of_the_address_without_a_calendar(self):
        self.company.resource_calendar_id = False
        self.assertEqual(cmc_utils.company_day(self.company, WINTER[0]), date(2026, 1, 31))
        self.company.partner_id.tz = False
        self.assertEqual(cmc_utils.company_tz(self.company), "UTC")

    def test_bounds_of_a_span(self):
        # the clocks change on 29 March: the month starts one hour before midnight UTC and ends two
        self.assertEqual(
            cmc_utils.company_bounds(self.company, date(2026, 3, 1), date(2026, 3, 31)), (datetime(2026, 2, 28, 23), datetime(2026, 3, 31, 22)))

    def test_scheduled_actions_use_the_day_of_each_company(self):
        """At 23:30 UTC of 31 January it is already February in Rome, still January in Los Angeles."""
        west = self.env["res.company"].create({"name": "West Inc"})
        self._set_company_zone(west, "America/Los_Angeles")
        Measure = type(self.env["cmc.measure.quantity"])
        collected, reminded = {}, {}

        def refresh(_model, date_from, date_to, company=None, keys=None):
            collected[company] = (date_from, date_to)

        def carry(_model, company, month):
            reminded[company] = month

        with freeze_time(WINTER[0]), patch.object(Measure, "_cmc_refresh_feeders", refresh), patch.object(Measure, "_cmc_carry_forward_measures", carry):
            self.env["cmc.measure.quantity"]._cmc_cron_refresh_feeders()
            self.env["cmc.measure.quantity"]._cmc_cron_measure_reminders()
        self.assertEqual((collected[self.company], collected[west]), ((JAN, FEB), (date(2025, 12, 1), date(2026, 1, 31))))
        self.assertEqual((reminded[self.company], reminded[west]), (JAN, date(2025, 12, 1)))
