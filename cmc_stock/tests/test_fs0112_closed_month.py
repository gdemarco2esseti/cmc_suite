"""FS-0112: one rule for the system lines of closed months, warehouse side (AC-01, 02, 03, 10, 11, 14, 15, 19, 20; DL-227, DL-228).

The invariant under test: the lines of a document always add up to its current value; a line of a closed month never changes;
the difference enters the first open month with the original date as competence; the warehouse user never gets an error.
A cost is a negative analytic amount (AD-005): the 300.00 of the specification is -300.00 here.
"""

from datetime import date
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.tests.day_common import SUMMER, WINTER, CompanyDayMixin

from .e4_common import NO_LIMIT, E4Common

# core books a project pick one move at a time: it creates the line, then writes its amount and its quantity. The suite may read
# the periods twice at the creation (is the month closed? which is the first open one?) and once at each of the two writes
PERIOD_READS_PER_MOVE = 4


@tagged("post_install", "-at_install")
class TestFs0112ClosedMonth(CompanyDayMixin, E4Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.next_month = cls.month + relativedelta(months=1)
        cls.third_month = cls.month + relativedelta(months=2)

    # ---- helpers ------------------------------------------------------------------------------------------------------

    def _close_month(self, month=None):
        return self._close(month or self.month, threshold=NO_LIMIT)

    def _correct(self, picking, qty, user=None):
        """The done quantity of a validated transfer, corrected by the Warehouse user."""
        picking.move_line_ids.with_user(user or self.warehouse_user).quantity = qty
        self.env.flush_all()

    def _project_lines(self, product):
        """Every line of `product` on the job, whichever field links it to its move."""
        return self.env["account.analytic.line"].sudo().search(
            [("account_id", "=", self.c101.id), ("product_id", "=", product.id)], order="date, id",
        )

    def _project_transfer(self, lines, validate=True):
        """A pick for a project whose operation type books the analytic costs: core writes the line on the job."""
        if "analytic_costs" not in self.env["stock.picking.type"]._fields or "project_id" not in self.env["stock.picking"]._fields:
            self.skipTest("project_stock_account is not installed: core creates no analytic line for a picking")
        self.pick_type.sudo().analytic_costs = True
        project = self.env["project.project"].sudo().create(
            {"name": "FS0112 C-101", "account_id": self.c101.id, "company_id": self.company.id}
        )
        picking = self._transfer(lines, job=self.c101, validate=False)
        picking.sudo().project_id = project
        return self._validate(picking) if validate else picking

    def _corrected_after_close(self):
        """AC-01 up to its end: 300.00 on MAN, the month closed, the pick corrected to 30.00."""
        picking = self._transfer([(self.r1, 10)], center=self.man)
        self.assertRecordValues(self._lines(picking.move_ids), [{"amount": -300.00, "date": self.today}])
        period = self._close_month()
        self._correct(picking, 1)
        return picking, period

    # ---- acceptance criteria ------------------------------------------------------------------------------------------

    def test_ac01_pick_corrected_after_the_close(self):
        # FS-0112 AC-01: the closed month keeps 300.00, the first open month receives -270.00
        picking, _period = self._corrected_after_close()
        self.assertRecordValues(self._lines(picking.move_ids), [
            {"account_id": self.man.id, "amount": -300.00, "date": self.today, "cmc_competence_date": False},
            {"account_id": self.man.id, "amount": 270.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def test_ac02_second_correction_books_only_the_new_difference(self):
        # FS-0112 AC-02: the difference is computed on every line of the document, not on the last one
        picking, _period = self._corrected_after_close()
        first = self._lines(picking.move_ids)
        self._correct(picking, 2)
        lines = self._lines(picking.move_ids)
        self.assertRecordValues(lines - first, [{"amount": -30.00, "date": self.next_month, "cmc_competence_date": self.today}])
        self.assertEqual(first.mapped("amount"), [-300.00, 270.00])
        self.assertAlmostEqual(sum(lines.mapped("amount")), -60.00, places=2)

    def test_ac03_second_correction_after_another_close(self):
        # FS-0112 AC-03: the month of the first difference is closed too, the second one goes to the month after it
        picking, _period = self._corrected_after_close()
        first = self._lines(picking.move_ids)
        self._close_month(self.next_month)
        self._correct(picking, 2)
        lines = self._lines(picking.move_ids)
        self.assertRecordValues(first, [
            {"amount": -300.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 270.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        self.assertRecordValues(lines - first, [{"amount": -30.00, "date": self.third_month, "cmc_competence_date": self.today}])

    def test_ac10_project_pick_of_a_product_without_nature(self):
        # FS-0112 AC-10: the rule does not depend on the CdG configuration of the category
        self.assertFalse(self.categ_plain.with_company(self.company).cmc_consumption_element_id, "precondition: no nature")
        self._close_month()
        picking = self._project_transfer([(self.u1, 10)])
        lines = self._project_lines(self.u1)
        self.assertRecordValues(lines, [{"amount": -100.00, "date": self.next_month, "cmc_competence_date": self.today}])
        self.assertEqual(picking.move_ids.sudo().analytic_account_line_ids, lines, "the line stays linked to its move")

    def test_ac11_project_move_brought_to_zero(self):
        # FS-0112 AC-11: the closed line stays, an opposite line enters the first open month
        picking = self._project_transfer([(self.mr, 10)])
        original = self._project_lines(self.mr)
        self.assertRecordValues(original, [{"amount": -400.00, "date": self.today}])
        self._close_month()
        self._correct(picking, 0)
        self.assertAlmostEqual(picking.move_ids.sudo().value, 0.0, places=2)
        self.assertRecordValues(self._project_lines(self.mr), [
            {"amount": -400.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 400.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        self.assertEqual(self._project_lines(self.mr)[:1], original)

    def test_ac11_center_pick_brought_to_zero(self):
        # FS-0112 AC-11, on the lines the suite books itself: a pick for a cost center
        picking = self._transfer([(self.r1, 10)], center=self.man)
        self._close_month()
        self._correct(picking, 0)
        self.assertRecordValues(self._lines(picking.move_ids), [
            {"amount": -300.00, "date": self.today, "cmc_competence_date": False},
            {"amount": 300.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])

    def test_ac14_each_company_follows_its_own_periods(self):
        # FS-0112 AC-14: the month is closed in Alfa and open in Beta, a pick is corrected in both
        beta = self.setup_other_company(name="FS0112 Beta")["company"]
        beta_center = self.env["account.analytic.account"].create(
            {"name": "FS0112 Beta MAN", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        beta_nature = self.env["cmc.cost.element"].create({"name": "FS0112 Beta", "code": "N.MAT.03", "company_id": beta.id})
        self.categ_spare.sudo().with_company(beta).write({
            "cmc_consumption_element_id": beta_nature.id, "cmc_consumption_timing": "pick",
            "property_cost_method": "standard", "property_valuation": "periodic",
        })
        self.r1.with_company(beta).standard_price = 30.0
        warehouse = self._e4_warehouse(beta)
        self._e4_stock(self.r1, 100.0, location=warehouse.lot_stock_id)
        location = self.env["stock.location"].sudo().create(
            {"name": "FS0112 Beta consumption", "usage": "production", "company_id": beta.id}
        )
        beta_type = self.env["stock.picking.type"].sudo().create({
            "name": "FS0112 Beta pick", "code": "internal", "sequence_code": "FSBP", "company_id": beta.id,
            "warehouse_id": warehouse.id, "default_location_src_id": warehouse.lot_stock_id.id,
            "default_location_dest_id": location.id, "cmc_center_pick": True,
        })
        beta_user = new_test_user(
            self.env, login="fs0112_beta_warehouse", name="FS0112 Beta warehouse", groups="base.group_user,stock.group_stock_user",
            company_id=beta.id, company_ids=[Command.set(beta.ids)],
        )
        alfa_pick = self._transfer([(self.r1, 10)], center=self.man)
        beta_pick = self._transfer([(self.r1, 10)], picking_type=beta_type, center=beta_center, user=beta_user)
        self._close_month()
        self._correct(alfa_pick, 1)
        self._correct(beta_pick, 1, user=beta_user)
        self.assertRecordValues(self._lines(alfa_pick.move_ids), [
            {"company_id": self.company.id, "amount": -300.00, "date": self.today, "cmc_competence_date": False},
            {"company_id": self.company.id, "amount": 270.00, "date": self.next_month, "cmc_competence_date": self.today},
        ])
        beta_lines = self._lines(beta_pick.move_ids)
        self.assertEqual(beta_lines.company_id, beta)
        self.assertAlmostEqual(sum(beta_lines.mapped("amount")), -30.00, places=2)
        self.assertEqual(set(beta_lines.mapped("date")), {self.today}, "Beta is open: its cost stays in the month")
        self.assertFalse(any(beta_lines.mapped("cmc_competence_date")))

    def test_ac15_correction_after_the_reopening(self):
        # FS-0112 AC-15: what already entered the open month stays there, the new difference follows the open-month rule
        picking, period = self._corrected_after_close()
        first = self._lines(picking.move_ids)
        period.with_user(self.controller).action_reopen("FS-0112 AC-15")
        self._correct(picking, 3)
        lines = self._lines(picking.move_ids)
        self.assertAlmostEqual(sum(lines.mapped("amount")), -90.00, places=2)
        self.assertRecordValues(first[1], [{"amount": 270.00, "date": self.next_month, "cmc_competence_date": self.today}])
        in_month = lines.filtered(lambda line: line.date <= self.month_end)
        self.assertAlmostEqual(sum(in_month.mapped("amount")), -360.00, places=2)

    def _check_ac19(self, make_pick, read_lines, amounts):
        with freeze_time("2026-10-15 12:00:00"):
            picking = make_pick()
            self.env.flush_all()
        self.assertRecordValues(read_lines(picking), [{"amount": amounts[0], "date": date(2026, 10, 15)}])
        self._close_month(date(2026, 10, 1))
        with freeze_time("2026-12-04 12:00:00"):
            self._correct(picking, 1)
        self.assertRecordValues(read_lines(picking), [
            {"amount": amounts[0], "date": date(2026, 10, 15), "cmc_competence_date": False},
            {"amount": amounts[1], "date": date(2026, 11, 1), "cmc_competence_date": date(2026, 10, 15)},
        ])

    def test_ac19_pick_corrected_two_months_later(self):
        # FS-0112 AC-19: October is closed, November open, the correction comes in December: the difference enters November
        self._check_ac19(
            lambda: self._transfer([(self.r1, 10)], center=self.man), lambda picking: self._lines(picking.move_ids), (-300.00, 270.00),
        )

    def test_ac19_project_pick_corrected_two_months_later(self):
        # FS-0112 AC-19, on the line core books for a project
        self._check_ac19(
            lambda: self._project_transfer([(self.mr, 10)]), lambda picking: self._project_lines(self.mr), (-400.00, 360.00),
        )

    def test_ac20_project_pick_corrected_after_the_reopening(self):
        # FS-0112 AC-20: 400.00 in the month and 100.00 in the next one, the month is reopened, the value goes to 300.00
        picking = self._project_transfer([(self.mr, 10)])
        period = self._close_month()
        # why the manager: it takes 2.5 pieces more, the stock is there
        self._correct(picking, 12.5, user=self.stock_manager)
        lines = self._project_lines(self.mr)
        placed = [
            {"id": lines[0].id, "date": self.today, "cmc_competence_date": False},
            {"id": lines[1:].id, "date": self.next_month, "cmc_competence_date": self.today},
        ]
        self.assertRecordValues(lines, [{**vals, "amount": amount} for vals, amount in zip(placed, (-400.00, -100.00), strict=True)])
        period.with_user(self.controller).action_reopen("FS-0112 AC-20")
        self._correct(picking, 7.5)
        self.assertEqual(lines.exists(), lines, "no line is deleted")
        self.assertRecordValues(lines, placed)
        self.assertAlmostEqual(sum(self._project_lines(self.mr).mapped("amount")), -300.00, places=2)

    def _check_center_changed(self, closed):
        picking = self._transfer([(self.r1, 10)], center=self.man)
        if closed:
            self._close_month()
        # why the manager on the server: the form locks the center of a done transfer, an import or a list edit does not
        picking.with_user(self.stock_manager).cmc_center_id = self.mon
        self._correct(picking, 1)
        lines = self._lines(picking.move_ids)
        self.assertEqual(lines.account_id, self.man, "the difference goes to the original center")
        self.assertAlmostEqual(sum(lines.mapped("amount")), -30.00, places=2)

    def test_center_changed_on_a_done_pick_open_month(self):
        # FS-0112 section 7.2: the cost stays on the original center and the corrections follow it
        self._check_center_changed(closed=False)

    def test_center_changed_on_a_done_pick_closed_month(self):
        # FS-0112 section 7.2, after the close
        self._check_center_changed(closed=True)

    def _check_delivery_after_the_configuration_changed(self, vals, closed):
        self.m1.sudo().with_company(self.company).standard_price = 30.0
        picking = self._deliver(self.m1, 10, self.bianchi)
        original = self._lines(picking.move_ids)
        booked = {"account_id": self.com.id, "cmc_cost_element_id": self.n_goods.id, "cmc_stock_source": "delivery"}
        self.assertRecordValues(original, [{**booked, "amount": -300.00, "date": self.today}])
        if closed:
            self._close_month()
        self.categ_goods.with_user(self.controller).with_company(self.company).write(vals)
        self._correct(picking, 1)
        lines = self._lines(picking.move_ids)
        self.assertRecordValues(original, [{**booked, "amount": -300.00, "date": self.today}])
        self.assertRecordValues(lines - original, [{
            **booked, "amount": 270.00, "date": self.next_month if closed else self.today,
            "cmc_competence_date": self.today if closed else False,
        }])

    def test_rn143_delivery_after_the_timing_changed_open_month(self):
        # RN-143 / FS-0112 section 11: account, nature and source are those of the original line, whatever the configuration is
        self._check_delivery_after_the_configuration_changed({"cmc_consumption_timing": "pick"}, closed=False)

    def test_rn143_delivery_after_the_timing_changed_closed_month(self):
        # RN-143, after the close
        self._check_delivery_after_the_configuration_changed({"cmc_consumption_timing": "pick"}, closed=True)

    def test_rn143_delivery_after_the_nature_cleared_open_month(self):
        # RN-143, the category has no consumption nature any more
        self._check_delivery_after_the_configuration_changed({"cmc_consumption_element_id": False}, closed=False)

    def test_rn143_delivery_after_the_nature_cleared_closed_month(self):
        # RN-143, no nature and after the close
        self._check_delivery_after_the_configuration_changed({"cmc_consumption_element_id": False}, closed=True)

    def test_delivery_scrap_and_inventory_follow_the_rule(self):
        # FS-0112 section 2, first row: the other warehouse sources, corrected after the close
        moves = (
            self._deliver(self.m1, 5, self.bianchi).move_ids | self._scrap(self.k1, 2).move_ids | self._inventory(self.mr, 990.0)
        )
        before = {move: self._lines(move) for move in moves}
        self.assertEqual([sum(lines.mapped("amount")) for lines in before.values()], [-100.00, -100.00, -400.00])
        self._close_month()
        for move, unit_cost in zip(moves, (20.0, 50.0, 40.0), strict=True):
            move.move_line_ids.with_user(self.stock_manager).quantity = 1
            closed, lines = before[move], self._lines(move)
            total = sum(closed.mapped("amount"))
            self.assertRecordValues(lines, [
                {"amount": total, "date": self.today, "cmc_competence_date": False},
                {"amount": -unit_cost - total, "date": self.next_month, "cmc_competence_date": self.today},
            ])

    # ---- cost of access -----------------------------------------------------------------------------------------------

    def _bulk_products(self, count):
        # why one product per move: core merges the moves of the same product
        products = self.env["product.product"].sudo().create([
            {"name": "FS0112 Q%s-%s" % (count, index), "is_storable": True, "categ_id": self.categ_raw.id} for index in range(count)
        ])
        for product in products:
            product.with_company(self.company).standard_price = 10.0
            self._e4_stock(product, 50.0)
        return products

    def _rule_queries(self, count):
        """Queries on the control periods while the Warehouse user validates a project pick of `count` products in a closed month
        (products with a nature: this measure does not depend on AC-10)."""
        products = self._bulk_products(count)
        picking = self._project_transfer([(product, 5) for product in products], validate=False).with_user(self.warehouse_user)
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = 5
        # why `picked` is left out: core would book the estimate now, outside the measure
        self.assertFalse(picking.move_ids.sudo().analytic_account_line_ids, "precondition: nothing booked yet")
        self.env.flush_all()
        self.env.invalidate_all()
        with self._capture_queries() as queries:
            picking.button_validate()
        self.assertEqual(picking.state, "done")
        for product in products:
            self.assertRecordValues(self._project_lines(product), [{"amount": -50.00, "date": self.next_month}])
        return [query for query in map(str, queries) if "cmc_control_period" in query]

    def test_query_count_of_the_project_picks(self):
        # FS-0112 section 11: the suite adds nothing per move beyond the reads of what core does move by move
        self._close_month()
        self._rule_queries(1)  # warm-up
        small, large = len(self._rule_queries(1)), len(self._rule_queries(10))
        self.assertLessEqual(large, small + 9 * PERIOD_READS_PER_MOVE, "period reads: %s for 1 move, %s for 10" % (small, large))

    def test_query_count_of_the_center_picks(self):
        # FS-0112 section 11: the suite books the center picks in batch, so the bound is strict (+2 noise)
        picks = {
            key: self._transfer([(product, 5) for product in self._bulk_products(count)], center=self.man).move_ids.sudo()
            for key, count in (("warm-up", 1), ("one", 1), ("ten", 10))
        }
        self._close_month()
        counts = {}
        for key, moves in picks.items():
            before = self._lines(moves)
            # why written: the correction of a quantity goes move by move in core; here only the work of the suite is measured
            moves.write({"value": 80.0})
            self.env.flush_all()
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                moves._cmc_create_consumption_lines()
            counts[key] = len(queries)
            self.assertEqual((self._lines(moves) - before).mapped("amount"), [-30.00] * len(moves), "precondition: one difference per move")
        self.assertLessEqual(counts["ten"], counts["one"] + 2, "the queries grow with the moves: %s" % counts)

    # ---- the day of the company ----------------------------------------------------------------------------------------

    def _transfer_at(self, moment, project=False, center=None):
        with freeze_time(moment), patch.object(self.env.cr, "now", fields.Datetime.now):
            picking = self._project_transfer([(self.r1, 1)]) if project else self._transfer([(self.r1, 1)], center=center)
        self.assertEqual(picking.move_ids.date, moment, "precondition: the instant of the transfer")
        return picking

    def test_consumption_after_midnight_has_the_day_of_the_company(self):
        # DL-547: 00:30 of the first of the month in Italy, whoever validates the pick
        self._set_company_zone(self.company)
        for moment, day in (WINTER, SUMMER):
            for env in self._callers(self.warehouse_user):
                self.env = env(user=self.env.uid)
                picking = self._transfer_at(moment, center=self.man)
                self.assertEqual(self._lines(picking.move_ids).mapped("date"), [day])

    def test_consumption_line_of_core_has_the_day_of_the_company(self):
        # DL-547: the line core books for a project and the bridge adopts
        self._set_company_zone(self.company)
        for env in self._callers(self.warehouse_user):
            self.env = env(user=self.env.uid)
            picking = self._transfer_at(WINTER[0], project=True)
            self.assertEqual(self._lines(picking.move_ids).mapped("date"), [WINTER[1]])
