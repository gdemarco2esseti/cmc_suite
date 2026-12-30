"""The costs of an order closed just after midnight belong to the day the company lives, not to the UTC one (DL-546).

Italy is one hour ahead of UTC in winter and two in summer: at 00:30 of the first of the month the UTC date is still the last
day of the month before, and the cost would land in a month that may already be closed.
"""

from datetime import date, datetime, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.tests import tagged

from .fs0112_common import Fs0112MrpCommon

# (UTC instant, day in Italy): 00:30 of the first of the month, then the last minute before midnight
WINTER = (datetime(2026, 1, 31, 23, 30), date(2026, 2, 1))
SUMMER = (datetime(2026, 6, 30, 22, 30), date(2026, 7, 1))
BEFORE_MIDNIGHT = (datetime(2026, 6, 30, 21, 59), date(2026, 6, 30))


@tagged("post_install", "-at_install")
class TestCostDay(Fs0112MrpCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.partner_id.tz = "Asia/Tokyo"
        # why: whoever closes the order must not decide its day
        cls.env = cls.env(context={**cls.env.context, "tz": "America/New_York"})

    def _finished_at(self, moment, mo):
        with freeze_time(moment), patch.object(self.env.cr, "now", fields.Datetime.now):
            for workorder in mo.workorder_ids.with_user(self.production_user):
                workorder.duration = 60.0
            self._consume(mo)
            self._finish(mo)
        self.assertEqual(mo.date_finished, moment, "precondition: the instant of the closing")
        return mo

    def _material_day(self, moment):
        mo = self._finished_at(moment, self._material_mo())
        lines = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertEqual(len(lines), 1)
        return lines.date

    def test_order_closed_late_or_early(self):
        """DL-551: the costs are of the day of the closing, not of the planned end."""
        closing = datetime(2026, 12, 30, 10)
        for planned in (datetime(2026, 11, 20, 8), datetime(2027, 2, 10, 8)):
            for workcenters in ([], [(self.wc_line, 60.0)]):
                with self.subTest(planned=planned, workcenters=len(workcenters)):
                    mo = self._mo(workcenters) if workcenters else self._material_mo()
                    mo.sudo().write({"date_start": planned, "date_finished": planned + timedelta(hours=2)})
                    self._finished_at(closing, mo)
                    lines = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids | self._legs(mo.workorder_ids)
                    self.assertTrue(lines)
                    self.assertEqual(set(lines.mapped("date")), {date(2026, 12, 30)})

    def test_order_closed_in_part(self):
        """DL-551: the part produced costs on the day it is closed; the backorder waits for its own closing."""
        mo = self._material_mo(qty=3.0)
        mo.sudo().write({"date_start": datetime(2026, 11, 20, 8), "date_finished": datetime(2026, 11, 20, 10)})
        with freeze_time(datetime(2026, 12, 30, 10)):
            production = mo.with_user(self.production_user)
            production.qty_producing = 1.0
            production._set_qty_producing()
            production.with_context(skip_consumption=True, skip_backorder=True, mo_ids_to_backorder=mo.ids).button_mark_done()
            self.env.flush_all()
        backorder = mo.production_group_id.production_ids - mo
        self.assertTrue(backorder, "precondition: two pieces are left")
        self.assertRecordValues(mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids, [{"date": date(2026, 12, 30), "amount": -500.0}])
        self.assertFalse(backorder.sudo().move_raw_ids.cmc_mrp_analytic_line_ids)

    def _add_component(self, mo):
        move = self.env["stock.move"].sudo().create({
            "product_id": self.material.id, "product_uom_qty": 2.0, "quantity": 2.0, "picked": True, "state": "done",
            "raw_material_production_id": mo.id, "company_id": self.company.id,
            "location_id": mo.location_src_id.id, "location_dest_id": mo.production_location_id.id,
        })
        self.env.flush_all()
        return move

    def test_component_added_after_the_closing(self):
        """A component added to a done order belongs to the day the order was closed, not to the day it is added."""
        mo = self._finished_at(datetime(2026, 11, 20, 10), self._material_mo())
        with freeze_time(datetime(2026, 12, 2, 10)):
            move = self._add_component(mo)
        self.assertRecordValues(move.cmc_mrp_analytic_line_ids, [{"date": date(2026, 11, 20), "amount": -40.0}])

    def test_work_orders_ended_before_the_closing(self):
        """The costs of an order with work orders are of the day the last one ended, not of the closing (DL-551, DL-552)."""
        self.comp.sudo().with_company(self.company).standard_price = 20.0
        mo = self._mo([(self.wc_line, 60.0)])
        with freeze_time(datetime(2026, 11, 30, 10)):
            workorder = mo.workorder_ids.with_user(self.production_user)
            workorder.duration = 60.0
            workorder.button_finish()
            self.env.flush_all()
        with freeze_time(datetime(2026, 12, 2, 10)):
            self._consume(mo)
            self._finish(mo)
        materials = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertTrue(materials, "precondition: the component costs")
        self.assertEqual(set((materials | self._legs(mo.workorder_ids)).mapped("date")), {date(2026, 11, 30)})

    def _closed_after(self, steps, count=1, planned=datetime(2026, 11, 20, 8), plan=False):
        """An order of `count` work orders closed on 30 December after `steps`: (moment, position, "end", "cancel" or "move")."""
        self.comp.sudo().with_company(self.company).standard_price = 20.0
        with freeze_time(datetime(2026, 11, 10, 8)):
            mo = self._mo([(self.wc_line, 60.0)] * count)
            mo.sudo().date_start = planned
            if plan:
                mo.sudo().button_plan()
            self.env.flush_all()
        workorders = mo.workorder_ids.sorted("id")
        for moment, position, step in steps:
            with freeze_time(moment):
                workorder = workorders[position].with_user(self.production_user)
                if step == "cancel":
                    workorder.sudo().action_cancel()
                elif step == "move":
                    workorder.write({"date_start": datetime(2027, 2, 10, 8), "date_finished": datetime(2027, 2, 10, 9)})
                else:
                    workorder.duration = 60.0
                    workorder.button_finish()
                self.env.flush_all()
        with freeze_time(datetime(2026, 12, 30, 10)):
            self._consume(mo)
            self._finish(mo)
        return mo

    def _cost_days(self, mo):
        materials = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertTrue(materials, "precondition: the component costs")
        return set((materials | self._legs(mo.workorder_ids)).mapped("date"))

    def test_only_work_order_cancelled(self):
        """DL-552: no work order was done, so the costs are of the closing, whatever the plan said."""
        cancelled = [(datetime(2026, 11, 12, 10), 0, "cancel")]
        for planned, plan in ((datetime(2026, 11, 20, 8), False), (datetime(2027, 2, 10, 8), True)):
            with self.subTest(planned=planned, plan=plan):
                self.assertEqual(self._cost_days(self._closed_after(cancelled, planned=planned, plan=plan)), {date(2026, 12, 30)})

    def test_last_work_order_cancelled(self):
        """DL-552: the costs are of the day the work ended, also when the last work order of the list was cancelled."""
        ended, cancelled = (datetime(2026, 12, 28, 10), 0, "end"), (datetime(2026, 12, 29, 10), 1, "cancel")
        for steps in ([ended, cancelled], [(datetime(2026, 12, 27, 10), 1, "cancel"), ended]):
            for planned, plan in ((datetime(2026, 11, 20, 8), False), (datetime(2027, 2, 10, 8), True)):
                with self.subTest(first=steps[0][2], plan=plan):
                    self.assertEqual(self._cost_days(self._closed_after(steps, count=2, planned=planned, plan=plan)), {date(2026, 12, 28)})

    def test_work_orders_ended_out_of_sequence(self):
        """DL-552: the last end counts, not the end of the last one of the list."""
        steps = [(datetime(2026, 11, 25, 10), 1, "end"), (datetime(2026, 12, 29, 10), 0, "end")]
        self.assertEqual(self._cost_days(self._closed_after(steps, count=2)), {date(2026, 12, 29)})

    def test_work_order_done_then_moved_in_the_calendar(self):
        """DL-552: the end of a work order done can still be moved to the future, the costs never go past the closing."""
        for position in (0, 1):
            with self.subTest(position=position):
                steps = [(datetime(2026, 11, 29, 10), 0, "end"), (datetime(2026, 11, 30, 10), 1, "end"), (datetime(2026, 12, 1, 10), position, "move")]
                self.assertEqual(self._cost_days(self._closed_after(steps, count=2)), {date(2026, 12, 30)})

    def test_component_added_after_the_closing_with_work_orders(self):
        """DL-552: a component added later joins the other materials of its order."""
        mo = self._closed_after([(datetime(2026, 11, 30, 10), 0, "end")])
        with freeze_time(datetime(2027, 1, 5, 10)):
            self._add_component(mo)
        self.assertEqual(self._cost_days(mo), {date(2026, 11, 30)})

    def test_order_planned_on_its_work_centers(self):
        """DL-551: a planned order keeps its slot in the calendar; the costs follow the closing all the same."""
        closing = datetime(2026, 12, 30, 10)
        mo = self._mo([(self.wc_line, 60.0)])
        mo.sudo().date_start = datetime(2027, 2, 10, 8)
        mo.sudo().button_plan()
        self._finished_at(closing, mo)
        lines = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids | self._legs(mo.workorder_ids)
        self.assertTrue(lines)
        self.assertEqual(set(lines.mapped("date")), {date(2026, 12, 30)})

    def test_material_line_winter(self):
        self.assertEqual(self._material_day(WINTER[0]), WINTER[1])

    def test_material_line_summer(self):
        self.assertEqual(self._material_day(SUMMER[0]), SUMMER[1])

    def test_material_line_before_midnight(self):
        self.assertEqual(self._material_day(BEFORE_MIDNIGHT[0]), BEFORE_MIDNIGHT[1])

    def test_work_order_pair_winter_and_summer(self):
        for moment, day in (WINTER, SUMMER):
            with self.subTest(moment=moment):
                mo = self._finished_at(moment, self._mo([(self.wc_line, 60.0)]))
                self.assertEqual(self._legs(mo.workorder_ids).mapped("date"), [day] * 2)

    def test_missing_center_anomaly(self):
        mo = self._finished_at(WINTER[0], self._mo([(self.wc_bare, 60.0)]))
        anomaly = self.env["cmc.operational.anomaly"].sudo().search([
            ("res_model", "=", "mrp.workorder"), ("res_id", "=", mo.workorder_ids.id),
        ])
        self.assertEqual(anomaly.date, WINTER[1])

    def test_material_line_of_core_adopted(self):
        """With a project whose account is the center, core books the material and the bridge adopts the line."""
        mo = self._material_mo()
        mo.sudo().project_id = self._project(self.mon)
        self._finished_at(WINTER[0], mo)
        lines = mo.sudo().move_raw_ids.analytic_account_line_ids
        self.assertRecordValues(lines, [{"date": WINTER[1], "cmc_mrp_move_id": mo.move_raw_ids.id}])

    def test_work_center_line_of_core_without_a_pair(self):
        for moment, day in (WINTER, SUMMER):
            with self.subTest(moment=moment):
                mo = self._finished_at(moment, self._mo([(self.wc_plain, 60.0)]))
                self.assertFalse(self._legs(mo.workorder_ids), "precondition: no pair")
                self.assertEqual(mo.workorder_ids.sudo().wc_analytic_account_line_ids.mapped("date"), [day])

    def test_employee_line_of_enterprise(self):
        if "employee_analytic_account_line_ids" not in self.env["mrp.workorder"]._fields or not hasattr(
            self.env["mrp.workcenter.productivity"], "_create_analytic_entry"
        ):
            self.skipTest("project_mrp_workorder_account is not installed: no cost line per employee")
        employee = self.env["hr.employee"].sudo().create(
            {"name": "Night shift", "hourly_cost": 30.0, "company_id": self.company.id}
        )
        mo = self._mo([(self.wc_plain, 60.0)])
        mo.sudo().project_id = self._project(self.mon)
        with freeze_time(WINTER[0]), patch.object(self.env.cr, "now", fields.Datetime.now):
            self.env["mrp.workcenter.productivity"].sudo().create({
                "workorder_id": mo.workorder_ids.id, "workcenter_id": self.wc_plain.id, "employee_id": employee.id,
                "date_start": WINTER[0] - timedelta(hours=1), "date_end": WINTER[0], "company_id": self.company.id,
                "loss_id": self.env.ref("mrp.block_reason7").id,
            })
            self.env.flush_all()
        lines = mo.workorder_ids.sudo().employee_analytic_account_line_ids
        self.assertTrue(lines, "precondition: Enterprise booked the hours of the employee")
        self.assertEqual(set(lines.mapped("date")), {WINTER[1]})

    def test_unbuild_winter_and_summer(self):
        for closed_on, (moment, day) in ((datetime(2026, 1, 15, 12), WINTER), (datetime(2026, 6, 15, 12), SUMMER)):
            with self.subTest(moment=moment):
                mo = self._finished_at(closed_on, self._material_mo())
                with freeze_time(moment), patch.object(self.env.cr, "now", fields.Datetime.now):
                    self.env["mrp.unbuild"].with_user(self.production_user).create({
                        "mo_id": mo.id, "product_id": mo.product_id.id, "product_qty": 1.0, "company_id": self.company.id,
                    }).action_unbuild()
                    self.env.flush_all()
                lines = mo.sudo().unbuild_ids.produce_line_ids.cmc_mrp_analytic_line_ids
                self.assertEqual(lines.mapped("date"), [day])

    def test_timezone_of_the_address_without_a_calendar(self):
        self.company.resource_calendar_id = False
        # 15:30 UTC is 00:30 of the day after in Tokyo, 16:30 of the same day in Italy
        self.assertEqual(self._material_day(datetime(2026, 1, 31, 15, 30)), date(2026, 2, 1))

    def test_booked_line_keeps_its_day(self):
        """A line booked before the fix is not moved by a later correction of the order: only its amount follows."""
        mo = self._finished_at(WINTER[0], self._material_mo())
        line = mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids
        line.date = date(2026, 1, 31)
        self._correct_material(mo, 30.0)
        self.assertRecordValues(mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids, [{"date": date(2026, 1, 31), "amount": -600.0}])

    def test_quantity_in_the_month_of_the_cost(self):
        """DL-547: cost and produced quantity of one order never split over two months, whoever collects."""
        Measure = self.env["cmc.measure.quantity"].sudo()
        for moment, day in (WINTER, SUMMER):
            mo = self._finished_at(moment, self._material_mo())
            before = (day - timedelta(days=1)).replace(day=1)
            for tz in ("America/New_York", False):
                for month in (before, day):
                    Measure.with_context(tz=tz)._cmc_refresh_feeders(month, month, company=self.company, keys=["mrp_produced_qty"])
                facts = Measure.search([
                    ("feeder_key", "=", "mrp_produced_qty"), ("company_id", "=", self.company.id), ("date", "in", [before, day]),
                    ("cost_object_id.res_id", "=", mo.product_id.id)])
                self.assertEqual(facts.mapped("date"), [day])
                self.assertEqual(facts.date, mo.sudo().move_raw_ids.cmc_mrp_analytic_line_ids.date)
