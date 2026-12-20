"""C7 fix (pre-course anomalies) - cmc_kpi_mrp: M85, M86, M87, M88, T13.

Source: video-guide/cmc/corso/ADR_fix.md (M85-M88, T13), schede/cmc_kpi_mrp.md "Dubbi / anomalie" 1-5,
DISPATCH_fix.md section 3 "C7".

CONTRACT (new or changed, binding for the developer; amends common.py sections 2 and 6)
=====================================================================================
M85 MCE = value-added time / lead time <= 100 % (Kaplan-Cooper). The value-added minutes of an MO are the UNION of
    the productive intervals of ALL its work orders (two operations running in parallel on the same MO count the
    shared time once), not the sum of the per-work-order merged minutes (RN-002 merged only inside one work order).
    The ``mrp_value_added_minutes`` fact of (month, center, product) is the sum over the done MOs of that union.
    Still one ``_read_group``-style feeder: ``test_kpi_mrp_performance`` keeps the query budget (store it on the MO).
M86 cycle time = ``mrp_wo_minutes`` / ``mrp_routed_produced`` on the SAME perimeter: same MOs, rework MOs on both
    sides, and an unbuild treated the same way on both sides. An unbuild gives back units, never minutes, so the
    ``mrp_routed_produced_qty`` feeder is the GROSS produced quantity of the routed MOs (NOT net of unbuilds);
    ``mrp_produced_qty`` and ``mrp_rework_qty`` stay net of unbuilds (AD-111, unchanged).
M87 the shipped ``mrp_fpy`` KPI carries a ``description`` stating its assumption: one reworked unit = one unit that
    failed the first pass (the rework MO re-processes failed units, it does not produce new ones).
M88 the library ships no target: a loaded KPI has ``has_target`` False and its months are "Target missing"
    (``no_target``), value kept, never a green / amber / red light; typing a target turns the light on.
Cost of access (M85): the union per MO must not read the time entries MO by MO in the feeder; the budget is the
    existing ``test_kpi_mrp_performance`` (15 MOs x 2 work orders, ``MRP_KEYS`` include the value-added key).
T13 the KPI codes of ``LIBRARY`` are not extracted as translatable terms by the Odoo python extractor (only the
    names are): no ``msgid "mrp_fpy"`` can be generated any more.
"""

from datetime import date
from pathlib import Path

from babel.messages import extract
from freezegun import freeze_time

from odoo.tests import tagged
from odoo.tools.misc import file_path

from odoo.addons.cmc_kpi_mrp.models.cmc_kpi import LIBRARY

from .common import JAN, MAR, KpiMrpCase, dt

APR = date(2026, 4, 1)
APR_END = date(2026, 4, 30)


@tagged("post_install", "-at_install")
class TestFixC7KpiMrp(KpiMrpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # two operations of 60 min per unit: a 1-unit MO expects 60 + 60, so every logged minute is productive
        cls.bom_parallel = cls._bom(cls.gear, cls.blank, [(cls.wc_cut, "Cut", 60.0), (cls.wc_assembly, "Assemble", 60.0)])
        cls.parallel_center = cls._center("KPIMRP parallel")

    def _logged_mo(self, released, logs, done, center):
        """1-unit MO released at ``released``; ``logs`` = [(minutes, end)] per operation (real duration setter, the
        productive interval is [end - minutes, end]); closed at ``done``."""
        mo = self.env["mrp.production"].create({
            "product_id": self.gear.id, "product_qty": 1.0, "bom_id": self.bom_parallel.id,
            "cmc_center_id": center.id, "date_start": released,
        })
        with freeze_time(released):
            mo.action_confirm()
        for workorder, (minutes, end) in zip(mo.workorder_ids.sorted(lambda wo: wo.operation_id.id), logs):
            with freeze_time(end):
                workorder.duration = minutes
        with freeze_time(done):
            self._close(mo, 1.0)
        return mo

    # ---- M85 ----------------------------------------------------------------------------------------------

    def test_m85_parallel_work_orders_preconditions(self):
        # guard: Cut and Assemble both productive 08:00-09:00 on the same MO, released 08:00, closed 09:00 (lead 60)
        mo = self._logged_mo(dt(3, 2), [(60.0, dt(3, 2, 9)), (60.0, dt(3, 2, 9))], dt(3, 2, 9), self.parallel_center)
        times = mo.workorder_ids.time_ids
        self.assertEqual(times.mapped("loss_type"), ["productive", "productive"])
        self.assertEqual(set(times.mapped("date_start")), {dt(3, 2)})
        self.assertEqual(mo.cmc_lead_time, 60.0)
        self.assertEqual(sum(mo.workorder_ids.mapped("cmc_productive_minutes")), 120.0)

    def test_m85_parallel_work_orders_value_added_counted_once(self):
        # M85 / kpi_mrp 1: the hour shared by two parallel operations is one hour of value added, not two
        self._logged_mo(dt(3, 2), [(60.0, dt(3, 2, 9)), (60.0, dt(3, 2, 9))], dt(3, 2, 9), self.parallel_center)
        self._refresh(keys=["mrp_value_added_minutes"])
        self.assertEqual(self._facts("mrp_value_added_minutes")[(MAR, self.parallel_center)], 60.0)

    def test_m85_mce_never_above_hundred_with_parallel_work_orders(self):
        # M85: MCE 60 / 60 = 100 % (the sum of the work orders would give 200 %), computed by a CMC user
        self._logged_mo(dt(3, 2), [(60.0, dt(3, 2, 9)), (60.0, dt(3, 2, 9))], dt(3, 2, 9), self.parallel_center)
        self._refresh(MAR, date(2026, 3, 31))
        lib = self._library()
        run = self._run(MAR, MAR, user=self.user, kpis=lib["mrp_value_added"] | lib["mrp_routed_lead_minutes"] | lib["mrp_mce"])
        mce = self._val(run, "mrp_mce", MAR).value
        self.assertLessEqual(mce, 100.0)
        self.assertAlmostEqual(mce, 100.0, places=4)

    def test_m85_partially_overlapping_work_orders_union(self):
        # M85: Cut 08:00-09:00 and Assemble 08:30-09:30, closed 09:30 (lead 90): union 90, MCE 100 % (not 133 %)
        self._logged_mo(dt(4, 1), [(60.0, dt(4, 1, 9)), (60.0, dt(4, 1, 9, 30))], dt(4, 1, 9, 30), self.parallel_center)
        self._refresh(APR, APR_END)
        self.assertEqual(self._facts("mrp_value_added_minutes")[(APR, self.parallel_center)], 90.0)
        lib = self._library()
        run = self._run(APR, APR, user=self.user, kpis=lib["mrp_value_added"] | lib["mrp_routed_lead_minutes"] | lib["mrp_mce"])
        self.assertAlmostEqual(self._val(run, "mrp_mce", APR).value, 100.0, places=4)

    def test_m85_sequential_work_orders_still_add_up(self):
        # M85 precision: Cut 08:00-08:30 then Assemble 09:00-09:30 do not overlap: 60 value-added minutes over a
        # 120-minute lead (closed 10:00) -> MCE 50 %, the idle half hour between them is not value added
        self._logged_mo(dt(4, 2), [(30.0, dt(4, 2, 8, 30)), (30.0, dt(4, 2, 9, 30))], dt(4, 2, 10), self.parallel_center)
        self._refresh(APR, APR_END, keys=["mrp_value_added_minutes"])
        self.assertEqual(self._facts("mrp_value_added_minutes")[(APR, self.parallel_center)], 60.0)

    def test_m85_fixture_mce_unchanged(self):
        # M85 regression: the fixture logs its operations one after the other, Jan 972 / 6,480 = 15 %, Feb 20 %
        self._refresh()
        self.assertEqual(self._by_month("mrp_value_added_minutes"), {JAN: 972.0, date(2026, 2, 1): 420.0})

    # ---- M86 ----------------------------------------------------------------------------------------------

    def test_m86_unbuild_does_not_shrink_the_cycle_time_denominator(self):
        # M86 / kpi_mrp 2: 4 routed units took 40 min; unbuilding 2 gives back units, not the 40 min spent on them:
        # cycle time 40 / 4 = 10 min per unit (net of the unbuild it would read 40 / 2 = 20)
        mo = self._done_mo(4.0, dt(3, 2), dt(3, 2, 20), (30.0, 10.0))
        with freeze_time(dt(3, 5)):
            unbuild = self.env["mrp.unbuild"].create(
                {"mo_id": mo.id, "product_id": self.gear.id, "bom_id": self.bom.id, "product_qty": 2.0}
            )
            unbuild.action_validate()
        self._refresh(MAR, date(2026, 3, 31))
        self.assertEqual(self._facts("mrp_wo_minutes")[(MAR, self.press)], 40.0)
        self.assertEqual(self._facts("mrp_routed_produced_qty")[(MAR, self.press)], 4.0)
        lib = self._library()
        run = self._run(MAR, MAR, user=self.user, kpis=lib["mrp_wo_minutes"] | lib["mrp_routed_produced"] | lib["mrp_cycle_time"])
        self.assertAlmostEqual(self._val(run, "mrp_cycle_time", MAR).value, 10.0, places=4)

    def test_m86_produced_quantity_stays_net_of_unbuilds(self):
        # M86 precision / AD-111 regression: the produced and rework measures keep netting the unbuild
        mo = self._done_mo(4.0, dt(3, 2), dt(3, 2, 20), (30.0, 10.0))
        with freeze_time(dt(3, 5)):
            unbuild = self.env["mrp.unbuild"].create(
                {"mo_id": mo.id, "product_id": self.gear.id, "bom_id": self.bom.id, "product_qty": 2.0}
            )
            unbuild.action_validate()
        self._refresh(MAR, date(2026, 3, 31))
        self.assertEqual(self._facts("mrp_produced_qty")[(MAR, self.press)], 2.0)

    def test_m86_rework_on_both_sides_of_the_cycle_time(self):
        # M86 regression: January cycle time = (808 press + 192 rework) / (20 press + 5 rework) = 40.0
        self._refresh()
        self.assertEqual(self._by_month("mrp_routed_produced_qty")[JAN], 25.0)
        self.assertEqual(self._by_month("mrp_wo_minutes")[JAN], 1000.0)

    # ---- M87 ----------------------------------------------------------------------------------------------

    def test_m87_fpy_states_its_rework_assumption(self):
        # M87 / kpi_mrp 3: the controller reading FPY learns that 1 reworked unit = 1 unit failed at the first pass
        fpy = self._library(user=self.manager)["mrp_fpy"].with_context(lang="en_US")
        self.assertTrue(fpy.description, "the shipped FPY KPI explains its definition")
        self.assertIn("rework", fpy.description.lower())
        self.assertIn("first pass", fpy.description.lower())

    # ---- M88 ----------------------------------------------------------------------------------------------

    def test_m88_loaded_library_has_no_target(self):
        # M88 / kpi_mrp 5: the library ships no target; it must say so instead of a meaningless traffic light
        lib = self._library(user=self.manager)
        self.assertFalse(any(kpi.has_target for kpi in lib.values()))

    def test_m88_library_kpi_without_target_is_target_missing(self):
        # M88: the cycle time of January is measured (40 min / unit) but has no target: "Target missing", no light
        self._refresh()
        run = self._run(JAN, JAN, user=self.user)
        self.assertRecordValues(self._val(run, "mrp_cycle_time", JAN), [
            {"value": 40.0, "computable": True, "status": "no_target", "score": 0.0},
        ])

    def test_m88_target_typed_by_the_manager_lights_the_kpi(self):
        # M88: once the manager types a target (45 min / unit, lower is better) the 40 of January is on target
        self._refresh()
        lib = self._library(user=self.manager)
        lib["mrp_cycle_time"].with_user(self.manager).write({"target_value": 45.0})
        self.assertTrue(lib["mrp_cycle_time"].has_target)
        run = self._run(JAN, JAN, user=self.user)
        self.assertEqual(self._val(run, "mrp_cycle_time", JAN).status, "green")

    # ---- T13 ----------------------------------------------------------------------------------------------

    def test_t13_kpi_codes_are_not_translatable_terms(self):
        # T13 / kpi_mrp 4: the Odoo extractor (the real producer of the .pot) must not export the codes, only names
        source = Path(file_path("cmc_kpi_mrp/models/cmc_kpi.py"))
        with source.open("rb") as handle:
            terms = {message for _lineno, message, *_rest in extract.extract(
                "odoo.tools.babel:extract_python", handle, keywords={"_": None, "_lt": None}, options={"encoding": "UTF-8"},
            )}
        codes = {row[0] for row in LIBRARY}
        self.assertEqual(sorted(terms & codes), [])
        self.assertIn("First-pass yield (%)", terms, "precondition: the KPI names stay translatable")

