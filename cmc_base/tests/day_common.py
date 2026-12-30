"""Instants around midnight and callers of another timezone, for the tests of the day of the company (DL-546, DL-547)."""

from datetime import date, datetime

# (UTC instant, day in Italy): one hour ahead in winter, two in summer, at 00:30 of the first of the month
WINTER = (datetime(2026, 1, 31, 23, 30), date(2026, 2, 1))
SUMMER = (datetime(2026, 6, 30, 22, 30), date(2026, 7, 1))


class CompanyDayMixin:
    def _set_company_zone(self, company, tz="Europe/Rome"):
        company.sudo().resource_calendar_id.tz = tz
        # why: the timezone of the address is on no standard form, it must not win over the one of the calendar
        company.sudo().partner_id.tz = "America/Los_Angeles"

    def _callers(self, user=None):
        """Whoever launches must not decide the day: a user of another timezone, then one with none (a scheduled action)."""
        user = user or self.env.user
        for tz in ("America/New_York", False):
            user.sudo().tz = tz
            yield self.env(user=user, context={**self.env.context, "tz": tz})
