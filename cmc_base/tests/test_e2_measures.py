"""Lot E2 - FS-0104 §5.2, §11 the measure registry: origin, author, note, history, one measure per key, automatic measures
locked, measures used by confirmed runs (AC-04, AC-05).

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §2, §3.
The hand-entry rules (note, quantity >= 0, one measure per key, automatic locked) apply to the Actual written by a user
(not ``env.su``): the tests act as the Analyst.
"""

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import NOTE, E2Mixin
from .f2_01_common import NOV, OCT, OCT_DAY

AC04_MESSAGE = "Indicate the source of the data (e.g. floor plan, meter reading)."
NEGATIVE_MESSAGE = "The quantity of a measure cannot be negative."
AUTOMATIC_MESSAGE = "The measure is collected automatically: correct the source document or convert the measure to manual with a note."


@tagged("post_install", "-at_install")
class TestE2Measures(E2Mixin, TransactionCase):
    """FS-0104 US-03: every number of the registry has an origin, an author, a date, a source and a history."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Mea")

    def _as_analyst(self, record):
        return record.with_user(self.analyst).with_context(lang="en_US")

    # ---- AC-04: manual measure needs its source ---------------------------------------------------------------------

    def test_ac04_manual_measure_without_note_blocked(self):
        """AC-04: «m2 — VER — October 2026» = 300 without a note -> blocked."""
        with self.assertRaises(ValidationError) as caught:
            self._as_analyst(self.env["cmc.measure.quantity"]).create({
                "driver_id": self.m2.id, "center_id": self.ver.id, "company_id": self.company.id, "date": OCT, "quantity": 300.0,
            })
        self.assertEqual(str(caught.exception), AC04_MESSAGE)

    def test_ac04_blank_note_blocked(self):
        """AC-04: a note made of spaces is no source."""
        with self.assertRaises(ValidationError) as caught:
            self._measure(self.m2, self.ver, 300.0, note="   ")
        self.assertEqual(str(caught.exception), AC04_MESSAGE)

    def test_ac04_note_cannot_be_removed(self):
        """AC-04: the rule holds on write: a manual measure cannot lose its note."""
        measure = self._measure(self.m2, self.ver, 300.0)
        with self.assertRaises(ValidationError) as caught:
            self._as_analyst(measure).write({"note": False})
        self.assertEqual(str(caught.exception), AC04_MESSAGE)

    def test_ac04_manual_measure_records_origin_author_date(self):
        """FS-0104 §5.2 / §7.1 step 3: origin Manual, author and date of entry recorded."""
        measure = self._measure(self.m2, self.ver, 300.0)
        self.assertRecordValues(measure, [{"origin": "manual", "author_id": self.analyst.id, "note": NOTE, "quantity": 300.0}])
        self.assertTrue(measure.entered_on)

    def test_ac04_author_follows_the_last_change(self):
        """FS-0104 §7.1 step 3: the author is who last set the value, not who created the row."""
        measure = self._measure(self.m2, self.ver, 300.0)
        measure.with_user(self.neri).write({"quantity": 310.0})
        self.assertEqual(measure.author_id, self.neri)

    def test_planned_measure_needs_no_note(self):
        """Contract §3: the hand-entry rules are the Actual's; a budget measure (doc 05) keeps its old behaviour."""
        budget = self.env["cmc.plan.version"].create({"name": "E2 Budget", "company_id": self.company.id, "date_from": OCT, "date_to": NOV})
        measure = self._measure(self.m2, self.ver, 320.0, note=None, version_id=budget.id)
        self.assertEqual(measure.quantity, 320.0)

    # ---- §11 business rules ------------------------------------------------------------------------------------------

    def test_negative_quantity_blocked(self):
        """FS-0104 §11: quantity >= 0."""
        with self.assertRaises(ValidationError) as caught:
            self._as_analyst(self.env["cmc.measure.quantity"]).create({
                "driver_id": self.m2.id, "center_id": self.ver.id, "company_id": self.company.id, "date": OCT,
                "quantity": -1.0, "note": NOTE,
            })
        self.assertEqual(str(caught.exception), NEGATIVE_MESSAGE)

    def test_one_measure_per_key(self):
        """FS-0104 §11: one measure per driver x entity x period x version: «change it»."""
        self._measure(self.m2, self.ver, 300.0)
        with self.assertRaises(ValidationError) as caught:
            self._as_analyst(self.env["cmc.measure.quantity"]).create({
                "driver_id": self.m2.id, "center_id": self.ver.id, "company_id": self.company.id, "date": OCT_DAY,
                "quantity": 310.0, "note": NOTE,
            })
        self.assertEqual(
            str(caught.exception), "A measure of %s for VER in October 2026 already exists: change it." % self.m2.name,
        )

    def test_one_measure_per_key_other_month_or_center_allowed(self):
        """FS-0104 §11: the key is driver x entity x month x version: another month or centre is another measure."""
        self._measure(self.m2, self.ver, 300.0)
        other_month = self._measure(self.m2, self.ver, 300.0, month=NOV)
        other_center = self._measure(self.m2, self.mon, 600.0)
        self.assertTrue(other_month and other_center)

    def test_one_measure_per_key_on_write(self):
        """FS-0104 §11: moving a measure onto an occupied key is refused too."""
        self._measure(self.m2, self.ver, 300.0)
        november = self._measure(self.m2, self.ver, 300.0, month=NOV)
        with self.assertRaises(ValidationError):
            self._as_analyst(november).write({"date": OCT})

    def test_automatic_measure_not_editable_by_hand(self):
        """FS-0104 §11: a measure collected by a feeder is corrected in its source document, not by hand."""
        measure = self._engine_measure(self.hours, self.mon, 1150.0, origin="automatic", feeder_key="e2_hours")
        with self.assertRaises(UserError) as caught:
            self._as_analyst(measure).write({"quantity": 1100.0})
        self.assertEqual(str(caught.exception), AUTOMATIC_MESSAGE)
        self.assertEqual(measure.quantity, 1150.0)

    def test_automatic_measure_converted_to_manual_with_note(self):
        """FS-0104 §11: «or convert the measure to manual with a note»: origin Manual, feeder key emptied."""
        measure = self._engine_measure(self.hours, self.mon, 1150.0, origin="automatic", feeder_key="e2_hours")
        self._as_analyst(measure).write({"origin": "manual", "note": "Correzione fogli ore di Rossi", "quantity": 1100.0})
        self.assertRecordValues(measure, [{"origin": "manual", "quantity": 1100.0, "feeder_key": False, "author_id": self.analyst.id}])

    def test_automatic_measure_conversion_needs_a_note(self):
        """FS-0104 §11 + AC-04: the conversion without a note is refused like any manual measure without source."""
        measure = self._engine_measure(self.hours, self.mon, 1150.0, origin="automatic", feeder_key="e2_hours")
        with self.assertRaises(ValidationError) as caught:
            self._as_analyst(measure).write({"origin": "manual", "quantity": 1100.0})
        self.assertEqual(str(caught.exception), AC04_MESSAGE)

    # ---- history -----------------------------------------------------------------------------------------------------

    def test_history_row_on_quantity_change(self):
        """FS-0104 §5.2 «Storico»: previous value, author and date of each change."""
        measure = self._measure(self.m2, self.ver, 300.0)
        self._as_analyst(measure).write({"quantity": 350.0})
        self._as_analyst(measure).write({"note": NOTE + " bis"})  # no quantity change: no history row
        self.assertRecordValues(measure.history_ids, [{"quantity_before": 300.0, "quantity_after": 350.0, "user_id": self.analyst.id}])
        self.assertTrue(measure.history_ids.changed_on)

    def test_history_is_read_only_for_the_analyst(self):
        """Contract §2: the history is written by the system only."""
        measure = self._measure(self.m2, self.ver, 300.0)
        self._as_analyst(measure).write({"quantity": 350.0})
        history = measure.history_ids.with_user(self.analyst)
        self.assertEqual(history.quantity_before, 300.0)
        with self.assertRaises(AccessError):
            history.write({"quantity_before": 1.0})

    def test_outsider_cannot_read_history(self):
        """Contract §2: an internal user without CdG group sees no measure history."""
        with self.assertRaises(AccessError):
            self.env["cmc.measure.quantity.history"].with_user(self.outsider).search([])

    def test_outsider_cannot_create_a_measure(self):
        """FS-0104 §3: only the CdG roles enter measures."""
        with self.assertRaises(AccessError):
            self._measure(self.m2, self.ver, 300.0, user=self.outsider)

    # ---- AC-05: measure used by a confirmed run ----------------------------------------------------------------------

    def _confirmed_closing(self):
        self._f201_cost(1000.0, OCT_DAY)
        run = self._f201_closing()
        run.with_user(self.manager).action_cmc_confirm()
        return self._f201_register(run)

    def test_ac05_change_of_measure_used_by_confirmed_run(self):
        """AC-05: m2 VER October 300 photographed by a confirmed run, October open: the Analyst sets 350 -> value 350,
        history 300 with author and date, warning naming the run; the run keeps 300 in its photograph."""
        measure = self._measure(self.m2, self.ver, 300.0)
        register = self._confirmed_closing()
        self._as_analyst(measure).write({"quantity": 350.0})
        self.assertEqual(measure.quantity, 350.0)
        self.assertRecordValues(measure.history_ids, [{"quantity_before": 300.0, "quantity_after": 350.0, "user_id": self.analyst.id}])
        measure.invalidate_recordset(["used_by_register_ids", "confirmed_run_warning"])
        reader = self._as_analyst(measure)
        self.assertEqual(reader.used_by_register_ids, register)
        self.assertEqual(
            reader.confirmed_run_warning,
            "The measure is used by the confirmed run %s: the run does not change; to use the new value reset it to draft "
            "and compute it again." % register.name,
        )
        photographed = register.snapshot_ids.filtered(lambda row: row.driver_id == self.m2 and row.center_id == self.ver)
        self.assertEqual(photographed.quantity, 300.0, "the run still shows 300 in its photograph")

    def test_ac05_no_warning_without_confirmed_run(self):
        """AC-05: a computed but unconfirmed run is no reason for the warning."""
        measure = self._measure(self.m2, self.ver, 300.0)
        self._f201_cost(1000.0, OCT_DAY)
        self._f201_closing()
        self.assertFalse(measure.used_by_register_ids)
        self.assertFalse(measure.confirmed_run_warning)

    def test_ac05_other_centre_not_flagged(self):
        """AC-05: the run photographed m2 of VER; the m2 of MON in the same month is another input."""
        self._measure(self.m2, self.ver, 300.0)
        self._confirmed_closing()
        mon = self._measure(self.m2, self.mon, 600.0)
        self.assertFalse(mon.used_by_register_ids)

    def test_ac05_closed_period_still_locks_the_measure(self):
        """FS-0104 §11 «Periodo chiuso» (regression, DL-007): after the close of October the measure is frozen."""
        measure = self._measure(self.m2, self.ver, 300.0)
        self._f201_close(OCT)
        with self.assertRaises(UserError) as caught:
            self._as_analyst(measure).write({"quantity": 350.0})
        self.assertIn("is closed for version Actual", str(caught.exception))

    def test_ac05_used_by_query_count_independent_of_measures(self):
        """NFR / cost of access: «used by confirmed runs» is shown in the measure list: 4 or 40 measures, same queries."""
        Center = self.env["account.analytic.account"]
        centers = Center.create([{"name": "E2 Q%s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(40)])
        measures = self.env["cmc.measure.quantity"].create([
            {"driver_id": self.m2.id, "center_id": center.id, "company_id": self.company.id, "date": OCT, "quantity": 10.0}
            for center in centers
        ])
        self._confirmed_closing()

        def read(records):
            records.with_user(self.analyst).mapped("confirmed_run_warning")

        few = self._count_queries(lambda: read(measures[:4]))
        many = self._count_queries(lambda: read(measures))
        self.assertLessEqual(many, few + 2, "40 measures must cost the queries of 4")
        self.assertTrue(measures[0].used_by_register_ids)
