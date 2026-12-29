"""Lot E2 - FS-0104 AC-02, AC-03, §8.3: the automatic collection upserts by key (AD-209) and keeps the history.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §4.
The data are made by the real producer ``_cmc_refresh_feeders``; the source is a profile patched in the test (hours
summed per centre and month from analytic lines, a stand-in for the timesheet bridge, same as test_measure_quantity).
"""

from datetime import date
from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged

from .e2_common import E2Mixin
from .f2_01_common import OCT

FEED_KEY = "e2_test_hours"
OCT_END = date(2026, 10, 31)


@tagged("post_install", "-at_install")
class TestE2Feeders(E2Mixin, TransactionCase):
    """FS-0104 US-02: the automatic measures of the period collect themselves and keep their identity."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Feed")
        cls.hours.write({"source": "feeder", "feeder_key": FEED_KEY})
        cls.profile = {
            "key": FEED_KEY, "model": "account.analytic.line", "domain": [("name", "=like", "e2feed%")], "date_field": "date",
            "quantity": "unit_amount", "driver": cls.hours, "center_field": "account_id", "object_field": False, "object_type": False,
        }

    def _hours(self, center, hours, day=date(2026, 10, 15), count=1):
        return self.env["account.analytic.line"].create([
            {"name": "e2feed", "account_id": center.id, "company_id": self.company.id, "date": day, "amount": 0.0, "unit_amount": hours}
            for _i in range(count)
        ])

    def _collect(self, user=None):
        Measure = type(self.env["cmc.measure.quantity"])
        with patch.object(Measure, "_cmc_feeder_profiles", lambda model: [dict(self.profile)]):
            self.env["cmc.measure.quantity"].with_user(user or self.analyst)._cmc_refresh_feeders(
                OCT, OCT_END, company=self.company, keys=[FEED_KEY]
            )

    def _facts(self, center=None):
        return self.env["cmc.measure.quantity"].search([
            ("driver_id", "=", self.hours.id), ("company_id", "=", self.company.id), ("center_id", "=", (center or self.mon).id),
        ])

    def test_ac02_collection_creates_automatic_measure(self):
        """AC-02: MON logged 1,150 hours in October -> «Ore MOD — MON — October 2026 — Actual» = 1,150, origin Automatic."""
        self._hours(self.mon, 1000.0)
        self._hours(self.mon, 150.0)
        self._collect()
        self.assertRecordValues(self._facts(), [{
            "quantity": 1150.0, "origin": "automatic", "date": OCT, "version_id": False, "feeder_key": FEED_KEY,
            "author_id": self.analyst.id,
        }])

    def test_ac03_new_collection_updates_the_same_measure_with_history(self):
        """AC-03 / AD-209: 8 more hours of MON and a new collection -> the same measure becomes 1,158 and its history
        holds the previous 1,150."""
        self._hours(self.mon, 1150.0)
        self._collect()
        measure = self._facts()
        self._hours(self.mon, 8.0)
        self._collect()
        self.assertEqual(self._facts(), measure, "upsert by key: the measure keeps its identity")
        self.assertEqual(measure.quantity, 1158.0)
        self.assertRecordValues(measure.history_ids, [{"quantity_before": 1150.0, "quantity_after": 1158.0, "user_id": self.analyst.id}])

    def test_ac03_unchanged_collection_writes_no_history(self):
        """AD-209: a collection that finds the same number leaves no history row."""
        self._hours(self.mon, 1150.0)
        self._collect()
        self._collect()
        self.assertFalse(self._facts().history_ids)

    def test_ac03_converted_manual_measure_left_alone(self):
        """FS-0104 §11: a measure converted to manual with a note is no longer the feeder's: the collection neither
        overwrites it nor adds a second measure on its key."""
        self._hours(self.mon, 1150.0)
        self._collect()
        measure = self._facts()
        measure.with_user(self.analyst).write({"origin": "manual", "note": "Ore di Rossi corrette a mano", "quantity": 1100.0})
        self._hours(self.mon, 8.0)
        self._collect()
        self.assertEqual(self._facts(), measure)
        self.assertRecordValues(measure, [{"origin": "manual", "quantity": 1100.0}])

    def test_ac03_other_centres_follow_their_own_key(self):
        """AD-209: the key is driver x month x centre x object: VER gets its own measure, MON is untouched."""
        self._hours(self.mon, 1150.0)
        self._collect()
        mon = self._facts()
        self._hours(self.ver, 520.0)
        self._collect()
        self.assertEqual(self._facts(), mon)
        self.assertFalse(mon.history_ids)
        self.assertEqual(self._facts(self.ver).quantity, 520.0)

    def test_ac03_refresh_query_count_independent_of_source_lines(self):
        """NFR (AD-209): the upsert reads the source aggregated; 3 or 60 new timesheet lines cost the same queries."""
        self._hours(self.mon, 100.0)
        self._hours(self.ver, 100.0)
        self._collect()
        self._hours(self.mon, 1.0, count=3)
        few = self._count_queries(self._collect)
        self._hours(self.ver, 1.0, count=60)
        many = self._count_queries(self._collect)
        self.assertLessEqual(many, few + 3, "60 source lines must cost the queries of 3")
        self.assertEqual(self._facts(self.ver).quantity, 160.0)
