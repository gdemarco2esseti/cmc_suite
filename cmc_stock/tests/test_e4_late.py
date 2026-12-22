"""Lot E4: operational sources never block operations (AD-206, DL-008 extended; invariant contract «stock.move» and
«account.analytic.line» ownership).

A consumption dated in a closed month moves to the first open month and keeps its date as competence
(``cmc_competence_date``); the warehouse user never sees a controlling error. A core analytic line of a stock move
(project_stock_account) is adopted, never duplicated, and only in an open month.
"""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.tests.common import tagged

from .e4_common import NO_LIMIT, E4Common

OCT = date(2026, 10, 1)
OCT_20 = date(2026, 10, 20)
NOV = date(2026, 11, 1)


@tagged("post_install", "-at_install")
class TestE4Late(E4Common):
    def _close_month(self, month):
        self._close(month, threshold=NO_LIMIT)

    def _next_month(self):
        return self.month + relativedelta(months=1)

    def test_ad206_pick_in_closed_month_moves_to_first_open_month(self):
        """AD-206: the current month is closed; the Warehouse user validates a pick for MAN: no error, the line lands on the
        first day of the next month with competence today."""
        self._close_month(self.month)
        move = self._transfer([(self.r1, 10)], center=self.man, user=self.warehouse_user).move_ids
        self.assertRecordValues(self._lines(move), [{
            "account_id": self.man.id, "amount": -300.00, "date": self._next_month(), "cmc_competence_date": self.today,
        }])

    def test_ad206_backdated_inventory_moves_to_first_open_month(self):
        """AD-206 / invariant «stock.move»: an inventory with accounting date 20/10/2026 (October closed) books 800.00 on MAG
        in November, competence 20/10/2026; the Stock manager gets no error."""
        self._close_month(OCT)
        move = self._inventory(self.m1, 960.0, accounting_date=OCT_20, user=self.stock_manager)
        self.assertRecordValues(self._lines(move), [{
            "account_id": self.mag.id, "amount": -800.00, "date": NOV, "cmc_competence_date": OCT_20,
        }])

    def test_backdated_inventory_in_open_month_keeps_its_date(self):
        """Contract §2: the date of a consumption is the accounting date of the valuation (core ``force_period_date``) when
        given, else the done date of the move: an open October keeps the line in October, without competence."""
        move = self._inventory(self.m1, 960.0, accounting_date=OCT_20)
        self.assertRecordValues(self._lines(move), [{"date": OCT_20, "cmc_competence_date": False}])

    def test_ad206_closed_month_does_not_touch_its_lines(self):
        """I1: a return validated after the close of the pick's month books the return in the open month; the line of the
        closed month is unchanged."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        original = self._lines(picking.move_ids)
        before = original.read(["date", "amount", "account_id"])
        self._close_month(self.month)
        back = self._return(picking, 4)
        self.assertEqual(original.read(["date", "amount", "account_id"]), before, "the closed month is frozen")
        self.assertRecordValues(self._lines(back.move_ids), [{"amount": 120.00, "date": self._next_month()}])

    # ---- core analytic lines of a stock move (project_stock_account) --------------------------------------------------

    def _project_pick_type(self):
        if "analytic_costs" not in self.env["stock.picking.type"]._fields or "project_id" not in self.env["stock.picking"]._fields:
            self.skipTest("project_stock_account is not installed: core creates no analytic line for a picking")
        self.pick_type.sudo().analytic_costs = True
        return self.env["project.project"].sudo().create({"name": "E4 C-101", "account_id": self.c101.id, "company_id": self.company.id})

    def _project_transfer(self, project, product, qty):
        picking = self._transfer([(product, qty)], job=self.c101, validate=False)
        picking.sudo().project_id = project
        return self._validate(picking)

    def test_core_line_adopted_not_duplicated(self):
        """Invariant contract: a pick with a project whose type books analytic costs: core books the line on C-101; the bridge
        adopts it (link, nature, source) and creates no second line."""
        project = self._project_pick_type()
        move = self._project_transfer(project, self.mr, 100).move_ids
        lines = self._lines(move)
        self.assertEqual(lines, move.sudo().analytic_account_line_ids, "the consumption line is the core one")
        self.assertRecordValues(lines, [{
            "account_id": self.c101.id, "amount": -4000.00, "cmc_cost_element_id": self.n_mat.id, "cmc_stock_source": "pick",
        }])
        all_lines = self.env["account.analytic.line"].sudo().search([("account_id", "=", self.c101.id), ("product_id", "=", self.mr.id)])
        self.assertEqual(all_lines, lines, "C-101 receives 4,000.00 once")

    def test_core_line_in_closed_month_never_blocks_the_warehouse(self):
        """Invariant contract + AD-206: the current month is closed; the Warehouse user validates a project pick: no error,
        one line for the move, in the first open month."""
        project = self._project_pick_type()
        self._close_month(self.month)
        move = self._project_transfer(project, self.mr, 10).move_ids
        self.assertRecordValues(self._lines(move), [{"amount": -400.00, "date": self._next_month()}])
        self.assertEqual(len(move.sudo().analytic_account_line_ids | self._lines(move)), 1, "no duplicate")

    # ---- RN-107: a core estimate of a closed month is never rewritten ---------------------------------------------------

    def _estimated_pick(self, qty):
        """A project pick of MR picked but not validated: core has estimated the cost on C-101."""
        project = self._project_pick_type()
        picking = self._transfer([(self.mr, qty)], job=self.c101, validate=False)
        picking.sudo().project_id = project
        picking = picking.with_user(self.warehouse_user)
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = qty
            move.picked = True
        return picking

    def _row_h(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        return round(sum(statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == "H").mapped("amount")), 2)

    def test_rn107_estimate_of_a_closed_month_is_not_rewritten(self):
        """RN-107 / AD-206: MR picked (estimate -400.00 at 40.00), the month is closed, the cost rises to 50.00 and the Warehouse
        user validates: no error, the estimate stays, the difference -100.00 is a new line in the first open month."""
        picking = self._estimated_pick(10)
        move = picking.move_ids
        estimate = self._lines(move)
        self.assertRecordValues(estimate, [{"amount": -400.00, "date": self.today}])
        self.assertEqual(self._row_h(), 0.0, "an estimate is not a booked consumption")
        self._close_month(self.month)
        self.mr.sudo().with_company(self.company).standard_price = 50.0
        self._validate(picking)
        lines = self._lines(move)
        self.assertEqual(lines[0], estimate)
        self.assertRecordValues(lines, [
            {"amount": -400.00, "date": self.today, "cmc_competence_date": False, "cmc_stock_source": False},
            {"amount": -100.00, "date": self._next_month(), "cmc_competence_date": self.today, "cmc_stock_source": "pick"},
        ])
        self.assertEqual(self._row_h(), 0.0, "the closed month keeps only its estimate, which is not counted")

    def test_rn107_estimate_of_a_cancelled_transfer_is_not_in_h(self):
        """RN-107: a picked transfer that is cancelled leaves its estimate out of row H."""
        picking = self._estimated_pick(10)
        self.assertTrue(self._lines(picking.move_ids))
        picking.action_cancel()
        self.assertEqual(self._row_h(), 0.0)

    def test_rn107_estimate_of_a_closed_month_with_the_same_cost_books_nothing_twice(self):
        """RN-107: the validation finds the cost it estimated: no second line, no error."""
        picking = self._estimated_pick(10)
        self._close_month(self.month)
        self._validate(picking)
        self.assertRecordValues(self._lines(picking.move_ids), [{"amount": -400.00}])

    # ---- RN-108: corrections after the validation -------------------------------------------------------------------------

    def _booked(self, moves):
        return sum(self._lines(moves).mapped("amount"))

    def test_rn108_quantity_corrected_after_validation_follows(self):
        """RN-108: a pick of 10 R1 (-300.00) corrected to 1 by the Stock manager: the bridge holds -30.00 as the move."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        move = picking.move_ids
        picking.move_line_ids.with_user(self.stock_manager).quantity = 1
        self.assertEqual(move.sudo().value, 30.0)
        self.assertEqual(self._booked(move), -30.00)
        self.assertEqual(len(self._lines(move)), 2, "the original line stays, the difference is a new one")

    def test_rn108_move_added_to_a_done_transfer_is_booked(self):
        """RN-108: 4 K1 added to a done pick for MAN: a consumption line of -200.00 is born."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        manager_picking = picking.with_user(self.stock_manager)
        manager_picking.write({"move_ids": [Command.create({
            "product_id": self.k1.id, "product_uom_qty": 4, "location_id": picking.location_id.id,
            "location_dest_id": picking.location_dest_id.id,
        })]})
        new_move = picking.move_ids.filtered(lambda move: move.product_id == self.k1).with_user(self.stock_manager)
        new_move.quantity = 4
        new_move.picked = True
        self.assertEqual(new_move.state, "done")
        self.assertRecordValues(self._lines(new_move), [{"account_id": self.man.id, "amount": -200.00}])

    def test_rn108_correction_after_the_close_is_a_difference_in_the_first_open_month(self):
        """RN-108 / AD-206: the pick's month is closed, the quantity is corrected 10 to 1: the line of the month stays at
        -300.00, +270.00 enters the first open month."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        move = picking.move_ids
        original = self._lines(move)
        self._close_month(self.month)
        picking.move_line_ids.with_user(self.stock_manager).quantity = 1
        lines = self._lines(move)
        self.assertEqual(lines[0], original)
        self.assertRecordValues(lines, [
            {"amount": -300.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 270.00, "date": self._next_month(), "cmc_competence_date": self.today},
        ])
