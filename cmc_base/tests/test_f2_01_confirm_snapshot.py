"""FS-0105 RF-BAS-027/028/029 (DL-009/010/011/012) - confirmation, input snapshot and run register.

CONTRACT (docs/plans/2026-12-20-fase2-01-lotto-A.md §2.4)
- ``cmc.run.mixin``: ``cmc_confirmed`` / ``cmc_confirmed_by_id`` / ``cmc_confirmed_on``; ``action_cmc_confirm()``
  and ``action_cmc_unconfirm()`` Controller only; origins in ``cmc.run.usage`` must be confirmed first (a plan
  version counts when approved); a confirmed consumer blocks the unconfirm of its origin; Reset of a confirmed run
  Controller only. ``cmc_input_delta`` = current inputs - snapshot; ``cmc_upstream_changed`` on consumers.
- ``cmc.run.register``: one row per run, number EL-YYYY-MM-NNN at the first Compute, state draft/done/confirmed,
  snapshot (``snapshot_ids`` / ``snapshot_total``), ``assumptions``, ``reopen_note``; read-only for users.

Numbers of the spec (AC-11): October input 293,666.67 on MON, then a late cost of 1,200.00.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .f2_01_common import NOV_DAY, OCT, OCT_DAY, OCT_SPAN, F201Mixin

INPUT = 293666.67
LATE = 1200.00


@tagged("post_install", "-at_install")
class TestF201ConfirmSnapshot(F201Mixin, TransactionCase):
    """RF-BAS-027/028/029: what a run read is photographed, confirmed in dependency order and registered."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("Confirm")
        cls._f201_cost(INPUT, OCT_DAY)

    def _depends_on(self, consumer, origins):
        # what a consumer engine does at Compute (AD-002)
        consumer.with_context(cmc_run_state=CMC_RUN_STATE)._cmc_record_usage(origins)

    def _confirm(self, *runs):
        for run in runs:
            run.with_user(self.manager).action_cmc_confirm()

    # ---- confirmation (RF-BAS-027) -----------------------------------------------------------

    def test_confirm_by_controller(self):
        # DL-009: the Controller confirms a computed run, with user and date
        run = self._f201_closing()
        self._confirm(run)
        self.assertRecordValues(run, [{"state": "done", "cmc_confirmed": True, "cmc_confirmed_by_id": self.manager.id}])
        self.assertTrue(run.cmc_confirmed_on)

    def test_confirm_refused_to_analyst(self):
        # DL-002 / DL-009: only the Controller confirms
        run = self._f201_closing()
        with self.assertRaises(AccessError):
            run.with_user(self.analyst).action_cmc_confirm()
        self.assertFalse(run.cmc_confirmed)

    def test_confirm_requires_computed_run(self):
        # DL-009: only a computed run can be confirmed
        run = self._f201_closing(compute=False)
        with self.assertRaisesRegex(UserError, r"Compute .* before confirming it"):
            run.with_user(self.manager).action_cmc_confirm()

    def test_confirm_blocked_by_unconfirmed_origin(self):
        # AC-09: «Confirm EL-2026-10-001 first: this run depends on it»
        origin = self._f201_closing()
        consumer = self._f201_closing()
        self._depends_on(consumer, origin)
        with self.assertRaises(UserError) as caught:
            consumer.with_user(self.manager).action_cmc_confirm()
        message = str(caught.exception)
        self.assertRegex(message, r"^Confirm .* first: this run depends on it\.$")
        self.assertIn(origin.display_name, message)
        self.assertFalse(consumer.cmc_confirmed)

    def test_confirm_after_origin_confirmed(self):
        # AC-09: in dependency order the confirmation passes
        origin = self._f201_closing()
        consumer = self._f201_closing()
        self._depends_on(consumer, origin)
        self._confirm(origin, consumer)
        self.assertTrue(consumer.cmc_confirmed)

    def test_approved_version_counts_as_confirmed_origin(self):
        # DL-009: a plan version is confirmed by its approval
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, **OCT_SPAN}
        )
        version.with_user(self.manager).action_approve()
        consumer = self._f201_closing()
        self._depends_on(consumer, version)
        self._confirm(consumer)
        self.assertTrue(consumer.cmc_confirmed)

    def test_confirm_not_available_on_plan_version(self):
        # DL-009: a version is approved, not confirmed
        version = self.env["cmc.plan.version"].create(
            {"name": "F201 Budget", "company_id": self.company.id, **OCT_SPAN}
        )
        version.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            version.with_user(self.manager).action_cmc_confirm()

    def test_unconfirm_blocked_by_confirmed_consumer(self):
        # AC-10: «EL-2026-10-001 is used by EL-2026-10-004, which is confirmed: unconfirm that first»
        origin = self._f201_closing()
        consumer = self._f201_closing()
        self._depends_on(consumer, origin)
        self._confirm(origin, consumer)
        with self.assertRaisesRegex(UserError, r"is used by .*, which is confirmed: unconfirm that first"):
            origin.with_user(self.manager).action_cmc_unconfirm()
        self.assertTrue(origin.cmc_confirmed)

    def test_unconfirm_in_dependency_order(self):
        # AC-10: the consumer first, then its origin
        origin = self._f201_closing()
        consumer = self._f201_closing()
        self._depends_on(consumer, origin)
        self._confirm(origin, consumer)
        consumer.with_user(self.manager).action_cmc_unconfirm()
        origin.with_user(self.manager).action_cmc_unconfirm()
        self.assertRecordValues(origin | consumer, [{"cmc_confirmed": False}, {"cmc_confirmed": False}])

    def test_unconfirm_refused_to_analyst(self):
        # DL-009: only the Controller takes a confirmation back
        run = self._f201_closing()
        self._confirm(run)
        with self.assertRaises(AccessError):
            run.with_user(self.analyst).action_cmc_unconfirm()
        self.assertTrue(run.cmc_confirmed)

    def test_reset_of_confirmed_run_reserved_to_controller(self):
        # DL-009: an Analyst resets a computed run, not a confirmed one
        run = self._f201_closing()
        self._confirm(run)
        with self.assertRaises(AccessError):
            run.with_user(self.analyst).action_reset_to_draft()
        self.assertEqual(run.state, "done")
        run.with_user(self.manager).action_reset_to_draft()
        self.assertRecordValues(run, [{"state": "draft", "cmc_confirmed": False, "cmc_confirmed_by_id": False}])

    def test_analyst_still_resets_unconfirmed_run(self):
        # DL-009: the confirmation adds a gate, the plain computed run keeps its lifecycle
        run = self._f201_closing()
        run.with_user(self.analyst).action_reset_to_draft()
        self.assertEqual(run.state, "draft")

    # ---- snapshot (RF-BAS-028) -----------------------------------------------------------------

    def test_snapshot_total_is_the_input_read(self):
        # AC-08 (generic part, DL-010): the snapshot holds the cost read by the run, per center x element
        run = self._f201_closing()
        register = self._f201_register(run)
        self.assertAlmostEqual(register.snapshot_total, INPUT, places=2)
        self.assertAlmostEqual(sum(register.snapshot_ids.mapped("amount")), INPUT, places=2)
        self.assertEqual(register.snapshot_ids.center_id, self.center)
        self.assertEqual(run.cmc_input_delta, 0.0)

    def test_late_cost_shows_input_delta_results_unchanged(self):
        # AC-11: «Inputs changed after the computation: +1,200.00» and the results stay on 293,666.67
        run = self._f201_closing()
        self._confirm(run)
        self._f201_cost(LATE, OCT_DAY)
        run.invalidate_recordset(["cmc_input_delta"])
        self.assertAlmostEqual(run.cmc_input_delta, LATE, places=2)
        register = self._f201_register(run)
        register.invalidate_recordset(["input_delta"])
        self.assertAlmostEqual(register.input_delta, LATE, places=2)
        self.assertAlmostEqual(register.snapshot_total, INPUT, places=2)
        line = run.line_ids.filtered(lambda row: row.center_id == self.center)
        self.assertAlmostEqual(line.cost_initial, INPUT, places=2)

    def test_cost_outside_span_leaves_no_delta(self):
        # DL-010: only the span of the run is photographed
        run = self._f201_closing()
        self._f201_cost(LATE, NOV_DAY)
        run.invalidate_recordset(["cmc_input_delta"])
        self.assertEqual(run.cmc_input_delta, 0.0)

    def test_upstream_changed_on_consumer(self):
        # DL-010: a consumer warns that an origin has changed inputs
        origin = self._f201_closing(date_from=OCT, date_to=OCT_SPAN["date_to"])
        consumer = self._f201_closing(date_from=NOV_DAY.replace(day=1), date_to=NOV_DAY.replace(day=30))
        self._depends_on(consumer, origin)
        self.assertFalse(consumer.cmc_upstream_changed)
        self._f201_cost(LATE, OCT_DAY)
        (origin | consumer).invalidate_recordset(["cmc_input_delta", "cmc_upstream_changed"])
        self.assertTrue(consumer.cmc_upstream_changed)
        self.assertEqual(consumer.cmc_input_delta, 0.0)
        register = self._f201_register(consumer)
        register.invalidate_recordset(["upstream_changed"])
        self.assertTrue(register.upstream_changed)

    def test_reset_drops_snapshot_and_recompute_takes_a_new_one(self):
        # DL-010: the snapshot belongs to the computation, a recompute photographs again
        run = self._f201_closing()
        self._f201_cost(LATE, OCT_DAY)
        run.with_user(self.analyst).action_reset_to_draft()
        register = self._f201_register(run)
        self.assertFalse(register.snapshot_ids)
        run.with_user(self.analyst).action_compute()
        self.assertAlmostEqual(register.snapshot_total, INPUT + LATE, places=2)
        run.invalidate_recordset(["cmc_input_delta"])
        self.assertEqual(run.cmc_input_delta, 0.0)

    # ---- register (RF-BAS-029) ---------------------------------------------------------------

    def test_no_register_row_before_compute(self):
        # DL-011: the number is assigned at the first Compute
        run = self._f201_closing(compute=False)
        self.assertFalse(self._f201_register(run))

    def test_register_row_on_first_compute(self):
        # DL-011: one row per run with number EL-YYYY-MM-NNN, method, period, author
        run = self._f201_closing()
        register = self._f201_register(run)
        self.assertEqual(len(register), 1)
        # padding 3 is a minimum: a "standard" sequence is not rolled back with the test, so on a reused db the
        # counter goes past 999
        self.assertRegex(register.name, r"^EL-2026-10-\d{3,}$")
        self.assertRecordValues(register, [{
            "method": run._description, "company_id": self.company.id, "version_id": False,
            "date_from": OCT_SPAN["date_from"], "date_to": OCT_SPAN["date_to"], "state": "done",
            "computed_by_id": self.analyst.id, "reopen_note": False,
        }])
        self.assertTrue(register.computed_on)

    def test_register_numbers_distinct(self):
        # DL-011: each run has its own number
        first = self._f201_register(self._f201_closing())
        second = self._f201_register(self._f201_closing())
        self.assertNotEqual(first.name, second.name)

    def test_register_state_follows_confirmation(self):
        # DL-011: the register shows draft / computed / confirmed with who and when
        run = self._f201_closing()
        self._confirm(run)
        register = self._f201_register(run)
        self.assertRecordValues(register, [{"state": "confirmed", "confirmed_by_id": self.manager.id}])
        self.assertTrue(register.confirmed_on)

    def test_register_keeps_number_after_reset(self):
        # DL-011: a reset keeps the row and its number, the state goes back to draft
        run = self._f201_closing()
        register = self._f201_register(run)
        number = register.name
        run.with_user(self.analyst).action_reset_to_draft()
        self.assertEqual(self._f201_register(run), register)
        self.assertRecordValues(register, [{"name": number, "state": "draft"}])
        run.with_user(self.analyst).action_compute()
        self.assertRecordValues(self._f201_register(run), [{"name": number, "state": "done"}])

    def test_register_assumptions_declare_method_and_period(self):
        # DL-012: the assumptions are derived, never asked
        run = self._f201_closing()
        assumptions = self._f201_register(run).assumptions
        self.assertIn("Method: %s" % run._description, assumptions)
        self.assertIn("Period:", assumptions)
        self.assertIn("Version:", assumptions)

    def test_register_upstream_rows(self):
        # DL-011: the register links the rows of the origins
        origin = self._f201_closing()
        consumer = self._f201_closing()
        self._depends_on(consumer, origin)
        register = self._f201_register(consumer)
        register.invalidate_recordset(["upstream_register_ids"])
        self.assertEqual(register.upstream_register_ids, self._f201_register(origin))

    def test_register_buttons_delegate_to_run(self):
        # DL-011: the Controller confirms and unconfirms from the register
        run = self._f201_closing()
        register = self._f201_register(run)
        register.with_user(self.manager).action_confirm()
        self.assertTrue(run.cmc_confirmed)
        register.with_user(self.manager).action_unconfirm()
        self.assertFalse(run.cmc_confirmed)
        action = register.with_user(self.analyst).action_open_run()
        self.assertEqual((action["res_model"], action["res_id"]), (run._name, run.id))

    def test_reopen_note_on_confirmed_run_of_the_month(self):
        # AC-06: reopening October warns on the confirmed runs of October
        confirmed = self._f201_closing()
        self._confirm(confirmed)
        unconfirmed = self._f201_closing()
        period = self._f201_close(OCT)
        period.with_user(self.manager).action_reopen("Fattura manutenzione tardiva")
        note = self._f201_register(confirmed).reopen_note
        self.assertRegex(note, r"^Period reopened on .+ by .+: Fattura manutenzione tardiva$")
        self.assertIn(self.manager.name, note)
        self.assertFalse(self._f201_register(unconfirmed).reopen_note)

    def test_register_read_only_for_users(self):
        # DL-011: the register is written by the engine only
        register = self._f201_register(self._f201_closing())
        self.assertTrue(register.with_user(self.analyst).read(["name"]))
        with self.assertRaises(AccessError):
            register.with_user(self.analyst).write({"assumptions": "hand-made"})
        with self.assertRaises(AccessError):
            register.with_user(self.analyst).unlink()
        with self.assertRaises(AccessError):
            self.env["cmc.run.register"].with_user(self.analyst).create(
                {"res_model": "cmc.closing.run", "res_id": 0, "company_id": self.company.id}
            )


M2 = 1500.0
M2_CHANGED = 1600.0


@tagged("post_install", "-at_install")
class TestF201SnapshotMeasures(F201Mixin, TransactionCase):
    """DL-022 / RN-002: the snapshot also holds the measures of the run's version in its span (driver x center);
    a changed measure is an «input changed» even when no cost moved.

    CONTRACT (DL-022): ``cmc.run.snapshot`` gains ``driver_id`` (cmc.cost.driver) and ``quantity`` (Float); cost rows
    have an empty driver, measure rows have a driver, a quantity and no amount. ``cmc.run.mixin.cmc_measures_changed``
    (Boolean, not stored) and ``cmc.run.register.measures_changed`` mirror it. ``cmc_input_delta`` stays a cost figure.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("Measures")
        cls._f201_cost(INPUT, OCT_DAY)
        # the spec's step 3 (cascade on m2): the floor area of MON in October
        cls.measure = cls.env["cmc.measure.quantity"].with_user(cls.analyst).create({
            "driver_id": cls.driver.id, "center_id": cls.center.id, "company_id": cls.company.id, "date": OCT, "quantity": M2, "note": "Floor plan",
        })

    def _refresh(self, run):
        run.invalidate_recordset(["cmc_input_delta", "cmc_measures_changed"])
        register = self._f201_register(run)
        register.invalidate_recordset(["input_delta", "measures_changed"])
        return register

    def test_dl022_snapshot_holds_the_measure(self):
        # DL-022: the snapshot photographs the m2 of MON in October next to the costs
        register = self._f201_register(self._f201_closing())
        measures = register.snapshot_ids.filtered("driver_id")
        self.assertRecordValues(measures, [{"driver_id": self.driver.id, "center_id": self.center.id, "quantity": M2}])
        costs = register.snapshot_ids - measures
        self.assertTrue(costs, "the cost rows are still there")
        self.assertFalse(costs.driver_id, "a cost row has no driver")
        # the measure is not money: the photographed total is still the cost read
        self.assertAlmostEqual(register.snapshot_total, INPUT, places=2)

    def test_dl022_unchanged_measure_not_flagged(self):
        # DL-022: nothing changed -> no warning
        run = self._f201_closing()
        register = self._refresh(run)
        self.assertFalse(run.cmc_measures_changed)
        self.assertFalse(register.measures_changed)

    def test_dl022_changed_measure_flagged_cost_delta_zero(self):
        # RN-002: m2 1,500 -> 1,600 while October is open: «input changed» on run and register, the cost delta stays 0
        run = self._f201_closing()
        self.measure.with_user(self.analyst).quantity = M2_CHANGED
        register = self._refresh(run)
        self.assertTrue(run.cmc_measures_changed)
        self.assertTrue(register.measures_changed)
        self.assertEqual(run.cmc_input_delta, 0.0)
        self.assertEqual(register.input_delta, 0.0)

    def test_dl022_new_measure_in_span_flagged(self):
        # DL-022: a measure added after the compute (another center) is a changed input too
        run = self._f201_closing()
        other = self.env["account.analytic.account"].create(
            {"name": "F201 Measures WELD", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        self.env["cmc.measure.quantity"].with_user(self.analyst).create({
            "driver_id": self.driver.id, "center_id": other.id, "company_id": self.company.id, "date": OCT, "quantity": 200.0, "note": "Floor plan",
        })
        self._refresh(run)
        self.assertTrue(run.cmc_measures_changed)

    def test_dl022_removed_measure_flagged(self):
        # DL-022: a measure deleted after the compute is a changed input
        run = self._f201_closing()
        self.measure.with_user(self.analyst).unlink()
        self._refresh(run)
        self.assertTrue(run.cmc_measures_changed)

    def test_dl022_measure_outside_span_not_flagged(self):
        # DL-022: only the span of the run is photographed
        run = self._f201_closing()
        self.env["cmc.measure.quantity"].with_user(self.analyst).create({
            "driver_id": self.driver.id, "center_id": self.center.id, "company_id": self.company.id, "date": NOV_DAY, "quantity": 99.0, "note": "Floor plan",
        })
        self._refresh(run)
        self.assertFalse(run.cmc_measures_changed)

    def test_dl022_measure_of_other_version_not_flagged(self):
        # DL-022: the run of the Actual reads the Actual's measures, not the budget's
        run = self._f201_closing()
        budget = self.env["cmc.plan.version"].create({"name": "F201 Measures Budget", "company_id": self.company.id, **OCT_SPAN})
        self.env["cmc.measure.quantity"].with_user(self.analyst).create({
            "driver_id": self.driver.id, "center_id": self.center.id, "company_id": self.company.id, "date": OCT,
            "quantity": 1800.0, "version_id": budget.id,
        })
        self._refresh(run)
        self.assertFalse(run.cmc_measures_changed)

    def test_dl022_recompute_takes_new_measure(self):
        # DL-022: the snapshot belongs to the computation; after Reset + Compute the new m2 is the reference
        run = self._f201_closing()
        self.measure.with_user(self.analyst).quantity = M2_CHANGED
        run.with_user(self.analyst).action_reset_to_draft()
        run.with_user(self.analyst).action_compute()
        register = self._refresh(run)
        self.assertEqual(register.snapshot_ids.filtered("driver_id").quantity, M2_CHANGED)
        self.assertFalse(run.cmc_measures_changed)

    def test_dl022_measures_changed_batched_over_register_list(self):
        # cost of access: the register list reads the flag for every row -> the measure query must not scale
        # with the number of runs (volume fixture: 20 computed runs)
        runs = self.env["cmc.closing.run"]
        for _i in range(20):
            runs |= self._f201_closing()
        self.measure.with_user(self.analyst).quantity = M2_CHANGED
        runs.invalidate_recordset(["cmc_measures_changed"])
        with self._f201_capture_queries() as queries:
            flags = runs.mapped("cmc_measures_changed")
        self.assertTrue(all(flags))
        hits = [q for q in queries if "cmc_measure_quantity" in str(q)]
        self.assertLessEqual(len(hits), 2, "the measure check scales with the runs: %s queries for 20 runs" % len(hits))
