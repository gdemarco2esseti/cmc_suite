"""Lot E2 - FS-0104 AC-07 (US-04, RF-BAS-022) and FS-0110 QC-08: missing manual measures, carry-forward and reminder.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §6, §8.
- ``_cmc_missing_measures(company, month)``: the measures of the previous month (origin manual / imported / carried
  forward) whose key has no measure in ``month``.
- ``_cmc_carry_forward_measures(company, month)``: with ``res.company.cmc_measure_carry_forward`` on, copies them into
  ``month`` with origin ``carried_forward``; always one activity per driver x responsible «Confirm or update the
  measures of {month} by {deadline}», deadline = the ``cmc_measure_due_workday``-th working day (Mon-Fri, default 5) of
  the month after. Responsible: driver ``responsible_id`` -> centre ``cmc_manager_id`` (Lot D, only if the field
  exists) -> owner of the responsibility centre assigned to the centre in that month. Idempotent; closed months skipped.
- QC-08 «Manual measures missing or carried forward», warning, count.
"""

from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import SEP, E2Mixin
from .f2_01_common import OCT

DEADLINE = date(2026, 11, 6)  # 5th working day of November 2026 (01/11 is a Sunday)
SUMMARY = "Confirm or update the measures of October 2026 by 11/06/2026"


@tagged("post_install", "-at_install")
class TestE2CarryForward(E2Mixin, TransactionCase):
    """FS-0104 US-04: the manual measures of the month close on time: proposed from the previous month and asked for."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Carry")
        cls.m2.responsible_id = cls.neri
        cls.company.cmc_measure_carry_forward = True
        cls.september = cls.env["cmc.measure.quantity"].create([
            {"driver_id": cls.m2.id, "center_id": center.id, "company_id": cls.company.id, "date": SEP, "quantity": qty,
             "origin": "manual", "note": "Planimetria rev. 2025"}
            for center, qty in ((cls.mon, 600.0), (cls.ver, 300.0), (cls.mag, 400.0), (cls.amm, 200.0))
        ])

    def _carry(self):
        self.env["cmc.measure.quantity"].with_context(lang="en_US")._cmc_carry_forward_measures(self.company, OCT)

    def _october(self, center=None):
        domain = [("driver_id", "=", self.m2.id), ("company_id", "=", self.company.id), ("date", "=", OCT)]
        if center:
            domain.append(("center_id", "=", center.id))
        return self.env["cmc.measure.quantity"].search(domain)

    def _activities(self, driver=None, user=None):
        domain = [("res_model", "=", "cmc.cost.driver"), ("res_id", "=", (driver or self.m2).id)]
        if user:
            domain.append(("user_id", "=", user.id))
        return self.env["mail.activity"].search(domain)

    # ---- AC-07 ------------------------------------------------------------------------------------------------------

    def test_ac07_missing_measure_carried_forward(self):
        """AC-07: September m2 of MON 600, nobody typed October -> «m2 — MON — October 2026» = 600, origin carried forward."""
        self._carry()
        self.assertRecordValues(self._october(self.mon), [{"quantity": 600.0, "origin": "carried_forward", "version_id": False}])
        self.assertEqual(len(self._october()), 4)

    def test_ac07_reminder_activity_to_the_responsible(self):
        """AC-07: A. Neri gets «Confirm or update the measures of October 2026 by 11/06/2026», one for the driver."""
        self._carry()
        activity = self._activities(user=self.neri)
        self.assertEqual(len(activity), 1, "one reminder per driver and responsible, not one per centre")
        self.assertEqual(activity.summary, SUMMARY)
        self.assertEqual(activity.date_deadline, DEADLINE)

    def test_ac07_responsible_confirms_the_carried_measure(self):
        """AC-07 + §7.1 step 3: the reminded A. Neri can act on it: his confirmation makes the measure Manual with his
        name; without a note his save is refused (AC-04)."""
        self._carry()
        measure = self._october(self.mon).with_user(self.neri).with_context(lang="en_US")
        with self.assertRaises(ValidationError) as caught:
            measure.write({"quantity": 600.0})
        self.assertEqual(str(caught.exception), "Indicate the source of the data (e.g. floor plan, meter reading).")
        measure.write({"quantity": 600.0, "note": "Planimetria rev. 2025, confermata"})
        self.assertRecordValues(measure, [{"origin": "manual", "author_id": self.neri.id}])

    def test_ac07_typed_measure_not_carried(self):
        """AC-07: a measure typed for October is not replaced nor duplicated."""
        typed = self._measure(self.m2, self.ver, 310.0)
        self._carry()
        self.assertEqual(self._october(self.ver), typed)
        self.assertEqual(typed.origin, "manual")

    def test_ac07_idempotent(self):
        """Contract §6: the cron runs daily: a second run adds no measure and no activity."""
        self._carry()
        self._carry()
        self.assertEqual(len(self._october()), 4)
        self.assertEqual(len(self._activities(user=self.neri)), 1)

    def test_ac07_carry_forward_off_still_reminds(self):
        """FS-0104 §6 «riproposta automatica sì/no»: off -> nothing carried, the reminder still goes."""
        self.company.cmc_measure_carry_forward = False
        self._carry()
        self.assertFalse(self._october())
        self.assertEqual(len(self._activities(user=self.neri)), 1)

    def test_ac07_fallback_to_responsibility_centre_owner(self):
        """DL-201 fallback: driver without responsible -> the owner of the responsibility centre MON belongs to in
        October (the Lot D centre manager is read only when that field exists)."""
        self.m2.responsible_id = False
        owner = self.manager
        resp = self.env["cmc.responsibility.center"].create({"name": "E2 Produzione", "company_id": self.company.id, "owner_id": owner.id})
        self.env["cmc.responsibility.assignment"].create({"responsibility_id": resp.id, "center_id": self.mon.id, "date_from": date(2026, 1, 1)})
        self._carry()
        self.assertEqual(len(self._activities(user=owner)), 1)
        self.assertFalse(self._activities(user=self.neri))

    def test_ac07_closed_month_skipped(self):
        """I1 / DL-016: October closed -> nothing carried into it, and no error for the cron."""
        self._f201_close(OCT)
        self._carry()
        self.assertFalse(self._october())

    def test_ac07_automatic_measures_not_carried(self):
        """Contract §6: an automatic measure is collected again, never carried forward."""
        self._engine_measure(self.hours, self.mon, 1150.0, month=SEP, origin="automatic", feeder_key="e2_hours")
        self._carry()
        self.assertFalse(self.env["cmc.measure.quantity"].search([("driver_id", "=", self.hours.id), ("date", "=", OCT)]))

    def test_ac07_cron_exists(self):
        """FS-0104 §7.1 step 2: the job runs by itself."""
        cron = self.env.ref("cmc_base.ir_cron_cmc_measure_reminders")
        self.assertEqual(cron.model_id.model, "cmc.measure.quantity")
        self.assertIn("_cmc_cron_measure_reminders", cron.code)

    def test_ac07_carry_forward_query_count_independent_of_keys(self):
        """NFR / cost of access: 4 or 40 missing measures of the same driver cost the same queries."""
        Center = self.env["account.analytic.account"]
        centers = Center.create([{"name": "E2 Carry %s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(36)])
        few = self._count_queries(self._carry)
        self.env["cmc.measure.quantity"].create([
            {"driver_id": self.m2.id, "center_id": center.id, "company_id": self.company.id, "date": date(2026, 10, 1),
             "quantity": 1.0, "origin": "manual", "note": "x"}
            for center in centers
        ])
        Measure = self.env["cmc.measure.quantity"].with_context(lang="en_US")
        many = self._count_queries(lambda: Measure._cmc_carry_forward_measures(self.company, date(2026, 11, 1)))
        self.assertEqual(len(self.env["cmc.measure.quantity"].search([("company_id", "=", self.company.id), ("date", "=", date(2026, 11, 1))])), 40)
        self.assertLessEqual(many, few + 5, "40 missing measures must cost the queries of 4")


@tagged("post_install", "-at_install")
class TestE2QualityCheck08(E2Mixin, TransactionCase):
    """FS-0110 §5.2 QC-08: manual measures missing or carried forward, warning, count."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("QC08")
        cls.env["cmc.measure.quantity"].create([
            {"driver_id": cls.m2.id, "center_id": center.id, "company_id": cls.company.id, "date": SEP, "quantity": qty,
             "origin": "manual", "note": "Planimetria"}
            for center, qty in ((cls.mon, 600.0), (cls.ver, 300.0))
        ])

    def _run(self):
        period = self._f201_period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-08")
        self.assertEqual(len(result), 1, "one QC-08 result")
        return result

    def test_qc08_registered_as_warning(self):
        """FS-0110 §5.2: QC-08 is in the registry of cmc_base, warning, not locked."""
        definition = self.env["cmc.quality.check"]._cmc_qc_definitions()["QC-08"]
        self.assertEqual((definition["severity"], definition["locked"]), ("warning", False))

    def test_qc08_missing_and_carried_measures_counted(self):
        """FS-0110 §7.1 step 1: «QC-08 warning: m2 VER carried forward»; MON missing counts too -> 2."""
        self.env["cmc.measure.quantity"].create({
            "driver_id": self.m2.id, "center_id": self.ver.id, "company_id": self.company.id, "date": OCT, "quantity": 300.0,
            "origin": "carried_forward",
        })
        result = self._run()
        self.assertRecordValues(result, [{"state": "warning", "count": 2}])
        opened = self.env["cmc.measure.quantity"].search(result.action_open_lines()["domain"])
        self.assertEqual(opened.center_id, self.mon | self.ver, "it opens the carried VER and the September MON still missing")

    def test_qc08_passes_when_every_measure_is_typed(self):
        """FS-0110: both centres typed for October -> passed."""
        self._measure(self.m2, self.mon, 600.0)
        self._measure(self.m2, self.ver, 300.0)
        self.assertEqual(self._run().state, "passed")

    def test_qc08_missing_measures_query_count_independent_of_keys(self):
        """NFR / cost of access: the missing-measure reader (QC-08, the «Missing measures» list) on 2 or 40 keys."""
        Measure = self.env["cmc.measure.quantity"]
        few = self._count_queries(lambda: Measure._cmc_missing_measures(self.company, OCT))
        Center = self.env["account.analytic.account"]
        centers = Center.create([{"name": "E2 QC08 %s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(38)])
        Measure.create([
            {"driver_id": self.m2.id, "center_id": center.id, "company_id": self.company.id, "date": SEP, "quantity": 1.0,
             "origin": "manual", "note": "x"}
            for center in centers
        ])
        many = self._count_queries(lambda: Measure._cmc_missing_measures(self.company, OCT))
        self.assertEqual(len(Measure._cmc_missing_measures(self.company, OCT)), 40)
        self.assertLessEqual(many, few + 2, "40 keys must cost the queries of 2")
