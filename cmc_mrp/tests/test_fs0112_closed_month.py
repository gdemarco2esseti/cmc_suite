"""FS-0112: one rule for the system lines of closed months, production side (AC-04 to AC-09b, AC-16 to AC-19, AC-21, AC-22; DL-227 to DL-229).

The invariant under test: the lines of a document always add up to its current value; a line of a closed month never changes;
the difference enters the first open month with the original date as competence; the operator never gets an error.
A cost is a negative analytic amount (AD-005): the 500.00 of the specification is -500.00 here.
"""

from datetime import date, datetime, timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.tests.common import tagged

from .fs0112_common import FROZEN, NOV, OCT, OCT_20, OCT_END, Fs0112MrpCommon


@tagged("post_install", "-at_install")
class TestFs0112ClosedMonth(Fs0112MrpCommon):
    # ---- acceptance criteria: materials -------------------------------------------------------------------------------

    def test_ac04_materials_of_an_order_finished_in_a_closed_month(self):
        # FS-0112 AC-04: the operator concludes the order, the cost enters the first open month
        mo = self._material_mo(finished_on=OCT_20)
        self._close_month(OCT)
        self._consume(mo)
        self._finish(mo)
        self.assertRecordValues(self._material_lines(), [
            {"amount": -500.00, "date": NOV, "cmc_competence_date": OCT_20, "cmc_mrp_move_id": mo.move_raw_ids.id},
        ])

    def _october_order(self):
        mo = self._material_mo(finished_on=OCT_20)
        self._consume(mo)
        self._finish(mo)
        self.assertRecordValues(self._material_lines(), [{"amount": -500.00, "date": OCT_20, "cmc_competence_date": False}])
        return mo

    def test_ac05_materials_corrected_after_the_close(self):
        # FS-0112 AC-05: the closed month keeps 500.00, the difference of 120.00 enters the first open month
        mo = self._october_order()
        original = self._material_lines()
        self._close_month(OCT)
        self._correct_material(mo, 31)
        lines = self._material_lines()
        self.assertRecordValues(lines, [
            {"amount": -500.00, "date": OCT_20, "cmc_competence_date": False},
            {"amount": -120.00, "date": NOV, "cmc_competence_date": OCT_20},
        ])
        self.assertEqual(lines[:1], original)
        self.assertEqual(lines.cmc_cost_element_id, original.cmc_cost_element_id, "the nature of the original line")
        self.assertEqual(lines.cmc_mrp_move_id, mo.move_raw_ids, "the difference is linked to the same document")

    def test_ac06_materials_corrected_in_an_open_month(self):
        # FS-0112 AC-06: the cost follows the correction, in its own month
        mo = self._october_order()
        self._correct_material(mo, 31)
        lines = self._material_lines()
        self.assertAlmostEqual(sum(lines.mapped("amount")), -620.00, places=2)
        self.assertTrue(all(OCT <= line.date <= OCT_END for line in lines), "the month of the cost is open: nothing moves")
        self.assertFalse(any(lines.mapped("cmc_competence_date")))

    def test_ac07_materials_already_booked_by_core_on_the_center(self):
        # FS-0112 AC-07: core booked the material on the center of the order when it was picked; the month is then closed
        project = self._project(self.mon)
        mo = self._material_mo()
        mo.sudo().project_id = project
        self._consume(mo)
        self.env.flush_all()
        core = self._material_lines()
        self.assertRecordValues(core, [{"amount": -500.00, "date": self.today}])
        self._close_month(self.month)
        before = core.read(FROZEN)
        self._finish(mo)
        self.assertEqual(core.read(FROZEN), before, "a line of a closed month does not change, its classification included")
        self.assertAlmostEqual(sum(self._material_lines().mapped("amount")), -500.00, places=2, msg="the cost is counted once")

    # ---- acceptance criteria: work orders -----------------------------------------------------------------------------

    def test_ac08_workorder_cancelled_after_the_close(self):
        # FS-0112 AC-08: the closed month keeps 100.00, an opposite line enters the first open month
        mo = self._mo([(self.wc_plain, 60.0)], center=False)
        workorder = mo.workorder_ids.with_user(self.production_user)
        workorder.duration = 60.0
        self.env.flush_all()
        original = self._account_lines(self.man)
        self.assertRecordValues(original, [{"amount": -100.00, "date": self.today}])
        self._close_month(self.month)
        mo.with_user(self.production_user).action_cancel()
        self.env.flush_all()
        self.assertEqual(workorder.state, "cancel")
        lines = self._account_lines(self.man)
        self.assertRecordValues(lines, [
            {"amount": -100.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 100.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        self.assertEqual(lines[:1], original)
        self.assertEqual(workorder.sudo().wc_analytic_account_line_ids, lines, "both lines are linked to the work order")

    def test_ac08_cancelled_workorder_of_a_project(self):
        # FS-0112 AC-08, on the line core books on the project of the order
        workorder = self._project_workorder(self.wc_bare)
        self._close_month(self.month)
        workorder.production_id.with_user(self.production_user).action_cancel()
        self.env.flush_all()
        self.assertRecordValues(self._account_lines(self.c101), [
            {"amount": -100.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 100.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def _check_ac09(self, workcenter):
        workorder = self._project_workorder(workcenter)
        original = self._account_lines(self.c101)
        self.assertRecordValues(original, [{"amount": -100.00, "date": self.today}])
        self._close_month(self.month)
        workorder.duration = 90.0
        self.env.flush_all()
        lines = self._account_lines(self.c101)
        self.assertRecordValues(lines, [
            {"amount": -100.00, "date": self.today, "cmc_competence_date": False},
            {"amount": -50.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        self.assertEqual(lines[:1], original)

    def test_ac09_hours_on_the_project_of_the_order(self):
        # FS-0112 AC-09: the hours go from 60 to 90 minutes, the project receives 50.00 in the first open month
        self._check_ac09(self.wc_bare)

    def test_ac09_hours_on_the_project_and_on_the_work_center(self):
        # FS-0112 AC-09: same, with a work center that has its own distribution (core books two lines)
        self._check_ac09(self.wc_plain)
        self.assertRecordValues(self._account_lines(self.man), [
            {"amount": -100.00, "date": self.today, "cmc_competence_date": False},
            {"amount": -50.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def _paired_project_order(self):
        """A done MO of the project C-101 whose processing was transferred by a pair (FS-0108), 60 minutes at 45.00."""
        project = self._project(self.c101)
        mo = self._mo([(self.wc_line, 60.0)])
        mo.sudo().project_id = project
        self._complete(mo, [60.0])
        self.env.flush_all()
        self.assertTrue(mo.workorder_ids.sudo().cmc_has_pair, "precondition: the pair exists")
        self.assertRecordValues(self._account_lines(self.c101), [{"amount": -45.00, "date": self.today}])
        return mo

    def test_ac09b_hours_of_an_order_with_a_pair(self):
        # FS-0112 AC-09b / DL-228: no line of the closed month changes, the ones the pair replaces included
        mo = self._paired_project_order()
        self._close_month(self.month)
        lines, base = self._month_lines(self.month), self._cost_base(self.month)
        self.assertEqual(base, [("MON", 45.00, self.today), ("PRD", -45.00, self.today)], "precondition: the pair only")
        before = lines.read(FROZEN)
        mo.workorder_ids.with_user(self.production_user).duration = 120.0
        self.env.flush_all()
        self.assertEqual(self._month_lines(self.month), lines, "no line is added to the closed month or deleted from it")
        self.assertEqual(lines.read(FROZEN), before)
        self.assertEqual(self._cost_base(self.month), base)
        self.assertEqual(self._cost_base(self.next_month), [("MON", 45.00, self.next_month), ("PRD", -45.00, self.next_month)])
        project_lines = self._account_lines(self.c101)
        self.assertAlmostEqual(sum(project_lines.mapped("amount")), -90.00, places=2)
        self.assertFalse(self._in_cost_base(project_lines), "the pair replaces the line of the project")

    def test_project_line_of_an_order_with_a_pair_is_out_of_the_cost_base(self):
        # FS-0112 section 7.0: the pair replaces the line of the project too
        self._paired_project_order()
        self.assertFalse(self._in_cost_base(self._account_lines(self.c101)))

    def test_project_line_is_not_a_work_center_line(self):
        # FS-0112 AC-09 / AD-204: the line of the project is not the line of the work center, so the rewriting of the
        # latter on a new duration may not touch it
        workorder = self._project_workorder(self.wc_plain).sudo()
        project_line, center_line = self._account_lines(self.c101), self._account_lines(self.man)
        self.assertRecordValues(project_line | center_line, [{"amount": -100.00}, {"amount": -100.00}])
        self.assertEqual(workorder.mo_analytic_account_line_ids, project_line)
        self.assertEqual(workorder.wc_analytic_account_line_ids, center_line)

    # ---- acceptance criteria: unbuild, deletion, order done later -----------------------------------------------------

    def test_ac16_unbuild_in_a_closed_month(self):
        # FS-0112 AC-16: the operator takes the product apart, the materials given back enter the first open month
        mo = self._material_mo()
        self._consume(mo)
        self._finish(mo)
        original = self._material_lines()
        self.assertRecordValues(original, [{"amount": -500.00, "date": self.today}])
        self._close_month(self.month)
        self.env["mrp.unbuild"].with_user(self.production_user).create({
            "mo_id": mo.id, "product_id": mo.product_id.id, "bom_id": mo.bom_id.id, "product_qty": 1.0,
        }).action_unbuild()
        self.env.flush_all()
        lines = self._material_lines()
        self.assertRecordValues(lines, [
            {"amount": -500.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 500.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        self.assertEqual(lines[:1], original)

    def test_ac17_workorder_deleted_after_the_close(self):
        # FS-0112 AC-17: same as a cancellation, the closed month keeps 100.00
        mo = self._mo([(self.wc_plain, 60.0)], center=False)
        mo.workorder_ids.with_user(self.production_user).duration = 60.0
        self.env.flush_all()
        self.assertRecordValues(self._account_lines(self.man), [{"amount": -100.00, "date": self.today}])
        self._close_month(self.month)
        mo.workorder_ids.with_user(self.production_user).unlink()
        self.env.flush_all()
        self.assertFalse(mo.workorder_ids)
        self.assertRecordValues(self._account_lines(self.man), [
            {"amount": -100.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 100.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def _order_done_after_the_close(self, project=None):
        """One hour at 100.00 logged in a month then closed; the order is done in the next month, where the pair is born."""
        workcenter = self.wc_plain.copy({"name": "FS0112 paired", "analytic_distribution": {str(self.mon.id): 100}})
        workcenter.cmc_center_id = self.mon
        mo = self._mo([(workcenter, 60.0)])
        if project:
            mo.sudo().project_id = project
        mo.workorder_ids.with_user(self.production_user).duration = 60.0
        self.env.flush_all()
        self._close_month(self.month)
        noon = datetime.combine(self.next_month, datetime.min.time()).replace(hour=12)
        before = self._cost_base(self.month)
        # why the clock and not the dates of the MO: finishing a work order sets them to now
        with freeze_time(noon):
            self._consume(mo)
            self._finish(mo)
        self.assertEqual(mo.date_finished.date(), self.next_month, "precondition: done in the open month")
        self.assertTrue(mo.workorder_ids.sudo().cmc_has_pair, "precondition: the pair exists")
        self.assertEqual(self._legs(mo.workorder_ids).mapped("date"), [self.next_month] * 2, "precondition: the pair is in the open month")
        return mo, before

    def _check_linked(self, lines):
        # DL-229: whoever reads the lines of the order (standard cost variances) finds its current hours and cost, once
        self.assertAlmostEqual(sum(lines.mapped("amount")), -100.00, places=2)
        self.assertAlmostEqual(sum(lines.mapped("unit_amount")), 1.0, places=2)

    def test_ac18_order_done_after_the_close_of_its_hours(self):
        # FS-0112 AC-18: the pair replaces the line of the work center from the open month on, not in the closed one
        mo, before = self._order_done_after_the_close()
        self.assertEqual(before, [("MON", -100.00, self.today)], "precondition")
        self.assertEqual(self._cost_base(self.month), before)
        self.assertEqual(self._cost_base(self.next_month), [
            ("MON", 100.00, self.next_month), ("MON", 100.00, self.next_month), ("PRD", -100.00, self.next_month),
        ], "the opposite line and the pair")
        self._check_linked(mo.workorder_ids.sudo().wc_analytic_account_line_ids)

    def test_ac18_order_of_a_project_done_after_the_close_of_its_hours(self):
        # FS-0112 AC-18, with the line of the project, which the pair replaces too (section 7.0)
        mo, before = self._order_done_after_the_close(project=self._project(self.c101))
        self.assertEqual(before, [("C-101", -100.00, self.today), ("MON", -100.00, self.today)], "precondition")
        self.assertEqual(self._cost_base(self.month), before)
        self.assertEqual(self._cost_base(self.next_month), [
            ("C-101", 100.00, self.next_month), ("MON", 100.00, self.next_month), ("MON", 100.00, self.next_month),
            ("PRD", -100.00, self.next_month),
        ])
        self._check_linked(mo.workorder_ids.sudo().wc_analytic_account_line_ids)
        self._check_linked(mo.workorder_ids.sudo().mo_analytic_account_line_ids)

    # ---- acceptance criteria: two months later, center assigned or changed later, variances ---------------------------

    def test_ac19_hours_corrected_two_months_later(self):
        # FS-0112 AC-19 / section 7.0 point 3, on the hours: the first open month after the cost, not the one of the correction
        mo = self._mo([(self.wc_plain, 60.0)], center=False)
        workorder = mo.workorder_ids.with_user(self.production_user)
        with freeze_time("2026-10-15 12:00:00"):
            workorder.duration = 60.0
            self.env.flush_all()
        self.assertRecordValues(self._account_lines(self.man), [{"amount": -100.00, "date": date(2026, 10, 15)}])
        self._close_month(OCT)
        with freeze_time("2026-12-04 12:00:00"):
            workorder.duration = 90.0
            self.env.flush_all()
        self.assertRecordValues(self._account_lines(self.man), [
            {"amount": -100.00, "date": date(2026, 10, 15), "cmc_competence_date": False},
            {"amount": -50.00, "date": NOV, "cmc_competence_date": date(2026, 10, 15)},
        ])

    def test_ac21_center_assigned_after_the_close(self):
        # FS-0112 AC-21: the center of the MO is given late, then the hours change: no error, the closed lines do not change
        mo = self._mo([(self.wc_plain, 60.0)], center=False)
        mo.workorder_ids.with_user(self.production_user).duration = 60.0
        self.env.flush_all()
        original = self._account_lines(self.man)
        self._close_month(self.month)
        before = original.read(FROZEN)
        mo.with_user(self.production_user).cmc_center_id = self.prd
        self.env.flush_all()
        self.assertEqual(original.read(FROZEN), before)
        mo.workorder_ids.with_user(self.production_user).duration = 90.0
        self.env.flush_all()
        self.assertEqual(original.read(FROZEN), before)
        self.assertRecordValues(self._account_lines(self.man) - original, [
            {"amount": -50.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def test_ac22_standard_variance_of_an_order_done_after_the_close(self):
        # FS-0112 AC-22 / DL-229: the hours and the labour cost of the order are read once
        if "cmc.standard.variance.run" not in self.env:
            self.skipTest("cmc_standard_cost is not installed")
        mo, _before = self._order_done_after_the_close()
        year = self.next_month.year
        version = self.env["cmc.plan.version"].sudo().create({
            "name": "FS0112 standard", "version_type": "standard", "company_id": self.company.id,
            "date_from": date(year, 1, 1), "date_to": date(year, 12, 31),
        })
        self.env["cmc.standard.rate"].sudo().create({
            "version_id": version.id, "center_id": self.mon.id, "rate_kind": "labour", "capacity_basis": "manual", "variable_rate": 80.0,
        })
        version.action_cmc_std_rollup(mo.product_id)
        version.with_user(self.controller).action_approve()
        # why: the engine reads the orders as the user who computes; the Analyst of cmc_standard_cost has the MRP rights too
        self.analyst.sudo().group_ids += self.env.ref("mrp.group_mrp_user")
        run = self.env["cmc.standard.variance.run"].with_user(self.analyst).create({
            "name": "FS0112", "company_id": self.company.id, "version_id": version.id,
            "date_from": self.next_month, "date_to": self.next_month + relativedelta(months=1, days=-1),
        })
        run.action_compute()
        labour = run.line_ids.filtered(lambda line: line.line_type == "labour")
        self.assertRecordValues(labour, [{
            "production_id": mo.id, "center_id": self.mon.id, "std_qty": 1.0, "std_amount": -80.00, "actual_qty": 1.0, "actual_amount": -100.00,
        }])

    def _check_center_changed(self, closed):
        mo = self._october_order()
        if closed:
            self._close_month(OCT)
        mo.with_user(self.production_user).cmc_center_id = self.prd
        self._correct_material(mo, 31)
        self.assertAlmostEqual(sum(self._material_lines().mapped("amount")), -620.00, places=2, msg="the original center")
        self.assertFalse(self._account_lines(self.prd, product_id=self.material.id), "nothing on the new center")

    def test_center_changed_on_a_done_order_open_month(self):
        # FS-0112 section 7.2: the cost stays on the original center and the corrections follow it
        self._check_center_changed(closed=False)

    def test_center_changed_on_a_done_order_closed_month(self):
        # FS-0112 section 7.2, after the close
        self._check_center_changed(closed=True)

    # ---- cancellation with a running timer ----------------------------------------------------------------------------

    def _check_stopped_while_running(self, closed, stop):
        """60 minutes logged, a timer started by the operator and still running 30 minutes later, when `stop` ends the work order."""
        noon = datetime.combine(self.today, datetime.min.time()).replace(hour=12)
        mo = self._mo([(self.wc_plain, 60.0)], center=False)
        workorder = mo.workorder_ids.with_user(self.production_user)
        # why one clock for the whole flow: core counts the running timer up to the time of the transaction at every recomputation
        with freeze_time(noon) as clock, patch.object(self.env.cr, "now", fields.Datetime.now):
            workorder.duration = 60.0
            workorder.button_start()
            if not workorder.time_ids.filtered(lambda time: not time.date_end):
                # why: mrp_workorder (Enterprise) switches the timer of the button off; this is the one core starts
                self.env["mrp.workcenter.productivity"].with_user(self.production_user).create(
                    workorder._prepare_timeline_vals(workorder.duration, noon)
                )
            self.env.flush_all()
            self.assertTrue(workorder.time_ids.filtered(lambda time: not time.date_end), "precondition: a timer is running")
            original = self._account_lines(self.man)
            self.assertRecordValues(original, [{"amount": -100.00, "date": self.today}])
            if closed:
                self._close_month(self.month)
            clock.move_to(noon + timedelta(minutes=30))
            stop(workorder)
            self.env.flush_all()
        # why by account: the links of the lines go with a deleted work order
        lines = self._account_lines(self.man)
        self.assertAlmostEqual(sum(lines.mapped("amount")), 0.0, places=2, msg="lines: %s" % [(str(line.date), line.amount) for line in lines])
        return original, lines

    def _cancel(self, workorder):
        workorder.production_id.action_cancel()
        self.assertEqual(workorder.state, "cancel")
        self.assertFalse(workorder.time_ids.filtered(lambda time: not time.date_end), "the timer is closed")

    def test_cancelled_with_a_running_timer_open_month(self):
        # FS-0112 section 7.2, cancelled document: closing the timer does not book the hours again
        self._check_stopped_while_running(False, self._cancel)

    def test_cancelled_with_a_running_timer_closed_month(self):
        # FS-0112 AC-08 with a running timer: the closed month keeps 100.00, the open one takes back 100.00 and no more
        original, lines = self._check_stopped_while_running(True, self._cancel)
        self.assertRecordValues(original, [{"amount": -100.00, "date": self.today}])
        self.assertAlmostEqual(sum((lines - original).mapped("amount")), 100.00, places=2)

    def test_rn142_deleted_with_a_running_timer_open_month(self):
        # RN-142 / FS-0112 AC-17 and AC-23: the deletion of a running work order leaves no cost
        self._check_stopped_while_running(False, lambda workorder: workorder.unlink())

    def test_rn142_deleted_with_a_running_timer_closed_month(self):
        # RN-142, after the close: the closed month keeps 100.00, the open one takes them back
        original, lines = self._check_stopped_while_running(True, lambda workorder: workorder.unlink())
        self.assertRecordValues(original, [{"amount": -100.00, "date": self.today}])
        self.assertAlmostEqual(sum((lines - original).mapped("amount")), 100.00, places=2)

    # ---- RN-141: the order keeps the center of its first material booking ---------------------------------------------

    def _product_lines(self, product):
        """The lines of a component on every account."""
        return self.env["account.analytic.line"].sudo().search(
            [("company_id", "=", self.company.id), ("product_id", "=", product.id)], order="date, id",
        )

    def _set_center(self, mo, center):
        mo.with_user(self.production_user).cmc_center_id = center
        self.env.flush_all()

    def _check_unbuilt_on_the_booked_center(self, mo, center):
        original = self._product_lines(self.material)
        self.assertRecordValues(original, [{"account_id": self.mon.id, "amount": -500.00}])
        self._set_center(mo, center)
        self.env["mrp.unbuild"].with_user(self.production_user).create({
            "mo_id": mo.id, "product_id": mo.product_id.id, "bom_id": mo.bom_id.id, "product_qty": 1.0,
        }).action_unbuild()
        self.env.flush_all()
        self.assertRecordValues(self._product_lines(self.material) - original, [{"account_id": self.mon.id, "amount": 500.00}])
        self.assertRecordValues(original, [{"account_id": self.mon.id, "amount": -500.00}])

    def test_rn141_unbuild_after_the_center_changed(self):
        # RN-141 a / FS-0112 section 7.2: the materials given back leave the center that bore them
        self._check_unbuilt_on_the_booked_center(self._october_order(), self.prd)

    def test_rn141_unbuild_after_the_center_cleared(self):
        # RN-141 a, with no center left on the order
        self._check_unbuilt_on_the_booked_center(self._october_order(), False)

    def _forget_center(self, mo):
        """An order booked before the upgrade: whatever field remembers its center is empty. Found by its type, not by its name."""
        for record in (mo, mo.move_raw_ids):
            for fname, field in record._fields.items():
                if (fname.startswith("cmc_") and fname != "cmc_center_id" and field.store and field.type == "many2one"
                        and field.comodel_name == "account.analytic.account"):
                    self.env.cr.execute("UPDATE %s SET %s = NULL WHERE id = ANY(%%s)" % (record._table, fname), (record.ids,))
        self.env.invalidate_all()

    def test_rn141_unbuild_of_an_order_booked_before_the_upgrade(self):
        # RN-141 d: no center remembered, the booked lines say it
        for center in (self.prd, self.env["account.analytic.account"]):
            with self.subTest(center=center.code or "cleared"), self.env.cr.savepoint() as savepoint:
                mo = self._october_order()
                self.env.flush_all()
                self._forget_center(mo)
                self._check_unbuilt_on_the_booked_center(mo, center)
                savepoint.rollback()
                self.env.invalidate_all()

    def _order_booked_by_core(self, mo):
        """AC-07: core books the materials on MON through the project, the month is closed, the order is done."""
        mo.sudo().project_id = self._project(self.mon)
        self._consume(mo)
        self.env.flush_all()
        self._close_month(self.month)
        self._finish(mo)

    def test_rn141_core_line_of_a_closed_month_then_center_changed(self):
        # RN-141 b: the line of core is not adopted, the order still knows that its materials are on MON
        mo = self._material_mo()
        self._order_booked_by_core(mo)
        self.assertRecordValues(self._product_lines(self.material), [{"account_id": self.mon.id, "amount": -500.00}])
        self._set_center(mo, self.prd)
        self._correct_material(mo, 31)
        lines = self._product_lines(self.material)
        self.assertEqual(lines.account_id, self.mon, "lines: %s" % [(line.account_id.code, line.amount) for line in lines])
        self.assertAlmostEqual(sum(lines.mapped("amount")), -620.00, places=2)

    def _check_other_component(self, book):
        other = self.env["product.product"].sudo().create(
            {"name": "FS0112 other material", "is_storable": True, "categ_id": self.material.categ_id.id}
        )
        other.with_company(self.company).standard_price = 10.0
        self.env["stock.quant"].sudo()._update_available_quantity(other, self.warehouse.lot_stock_id, 1000.0)
        mo = self._material_mo()
        # why before the order starts: a second component of the same order, 5 pieces at 10.00
        self.env["stock.move"].sudo().create(mo._get_move_raw_values(other, 5.0, other.uom_id))._action_confirm()
        book(mo)
        untouched = self._product_lines(other)
        self.assertRecordValues(untouched, [{"account_id": self.mon.id, "amount": -50.00}])
        before = untouched.read(FROZEN)
        self._set_center(mo, self.prd)
        mo.move_raw_ids.filtered(lambda move: move.product_id == self.material).with_user(self.production_user).quantity = 31
        self.env.flush_all()
        added = self._product_lines(other) - untouched
        self.assertFalse(added, "nothing is added for the other component: %s" % [(line.account_id.code, line.amount) for line in added])
        self.assertEqual(untouched.read(FROZEN), before)
        corrected = self._product_lines(self.material)
        self.assertEqual(corrected.account_id, self.mon)
        self.assertAlmostEqual(sum(corrected.mapped("amount")), -620.00, places=2)

    def test_rn141_other_component_does_not_move(self):
        # RN-141 c: the correction of a component does not touch the others of the order
        def book(mo):
            self._consume(mo)
            self._finish(mo)

        self._check_other_component(book)

    def test_rn141_other_component_booked_by_core_does_not_move(self):
        # RN-141 b and c together: both components booked by core in a month then closed
        self._check_other_component(self._order_booked_by_core)

    # ---- cost of access: the suite works in batch, so the bound is strict (+2 noise) ----------------------------------

    def _queries(self, operation):
        self.env.flush_all()
        self.env.invalidate_all()
        with self._capture_queries() as queries:
            operation()
        return [str(query) for query in queries]

    def _check_batch(self, measure):
        measure(1)  # warm-up
        small, large = len(measure(1)), len(measure(10))
        self.assertGreater(small, 0, "precondition: something is measured")
        self.assertLessEqual(large, small + 2, "the queries grow with the documents: %s -> %s" % (small, large))

    def test_query_count_of_the_cancellation(self):
        # FS-0112 section 11: queries on the analytic lines and the periods while an order is cancelled, its hours in a closed
        # month. The opposite lines are asserted by AC-08 only, so this one measures the growth alone
        def measure(count):
            workcenter = self.wc_plain.copy({"name": "FS0112 Q%s" % count, "analytic_distribution": {str(self.ver.id): 100}})
            mo = self._mo([(workcenter, 60.0)] * count, center=False)
            for workorder in mo.workorder_ids.with_user(self.production_user):
                workorder.duration = 60.0
            self.env.flush_all()
            period = self._close_month(self.month)
            queries = self._queries(mo.with_user(self.production_user).action_cancel)
            period.with_user(self.controller).action_reopen("FS-0112 next measure")
            # why sudo: nobody deletes a period; the next measure closes the same month again
            period.sudo().unlink()
            return [query for query in queries if "account_analytic_line" in query or "cmc_control_period" in query]

        self._check_batch(measure)

    def test_query_count_of_the_materials(self):
        # FS-0112 section 11: the materials of many orders are booked in one batch (open month: independent of AC-04)
        def measure(count):
            orders = self.env["mrp.production"]
            for _index in range(count):
                mo = self._material_mo(finished_on=OCT_20)
                self._consume(mo)
                self._finish(mo)
                orders |= mo
            self._material_lines().filtered(lambda line: line.cmc_mrp_move_id in orders.move_raw_ids).unlink()
            queries = self._queries(orders.sudo()._cmc_create_material_lines)
            self.assertEqual(len(orders.move_raw_ids.sudo().cmc_mrp_analytic_line_ids), count)
            return queries

        self._check_batch(measure)

    def test_query_count_of_the_pairs(self):
        # FS-0112 section 11: the pairs of many work orders of a closed month are aligned in one batch
        orders = {}
        for key, count in (("warm-up", 1), ("one", 1), ("ten", 10)):
            orders[key] = self._done_mo([(self.wc_line, 60.0)] * count, [60.0] * count).workorder_ids.sudo()
        self._close_month(self.month)
        counts = {}
        for key, workorders in orders.items():
            workorders.costs_hour = 90.0
            counts[key] = len(self._queries(workorders._cmc_sync_processing_pair))
            legs = self._legs(workorders).filtered(lambda line: line.date == self.next_month)
            self.assertEqual(len(legs), 2 * len(workorders), "precondition: one difference pair per work order")
        self.assertLessEqual(counts["ten"], counts["one"] + 2, "the queries grow with the work orders: %s" % counts)
