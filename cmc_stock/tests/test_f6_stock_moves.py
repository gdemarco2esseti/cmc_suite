"""Lot F6: the driver «Stock moves» (STOCK_MOVES) and its collection (FS-0104 §6, §7.1 step 1; RF-BAS-020).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F6: shared driver ``cmc_stock.cmc_measure_stock_moves``,
feeder key ``stock_moves``; number of ``stock.move`` in state done, by ``date``, one figure per company and month (no center, no
object); every done move counts once, returns included. The moves are done by the warehouse users, the collection is run by the Analyst.
The months are relative to today: a stock move is done today.
"""

from datetime import datetime, time

from dateutil.relativedelta import relativedelta

from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .e4_common import NO_LIMIT, E4Common

DRIVER = "cmc_stock.cmc_measure_stock_moves"
KEY = "stock_moves"


@tagged("post_install", "-at_install")
class TestF6StockMoves(E4Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.previous = cls.month - relativedelta(months=1)

    # ---- helpers ----------------------------------------------------------------------------------------------------

    def _collect(self, date_from=None, date_to=None, company=None, user=None, keys=(KEY,)):
        self.env["cmc.measure.quantity"].with_user(user or self.analyst)._cmc_refresh_feeders(
            date_from or self.month, date_to or self.month_end, company=company or self.company, keys=keys and list(keys),
        )

    def _facts(self, company=None):
        # why sudo: the measures are checked as they are stored, whoever reads them
        return self.env["cmc.measure.quantity"].sudo().search(
            [("feeder_key", "=", KEY), ("company_id", "=", (company or self.company).id)], order="date, id",
        )

    def _counts(self, company=None):
        """{month: moves}: one figure per month."""
        facts = self._facts(company)
        counts = {fact.date: fact.quantity for fact in facts}
        self.assertEqual(len(counts), len(facts), "one measure per month")
        return counts

    def _pick(self, *products, day=None):
        """A pick for MAN with one move of 10 pcs per product; ``day`` backdates the done transfer, as the Stock manager may."""
        picking = self._transfer([(product, 10.0) for product in products or (self.r1,)], center=self.man)
        if day:
            # noon, so that no time zone moves the month
            picking.sudo().date_done = datetime.combine(day, time(12))
            self.assertEqual({move.date.date() for move in picking.move_ids}, {day}, "precondition: the moves are backdated")
        return picking

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - before

    # ---- driver -----------------------------------------------------------------------------------------------------

    def test_driver_is_shared_and_fed(self):
        """RF-BAS-020: the driver exists, shared by the companies, collected by the bridge, kept by an upgrade (noupdate)."""
        driver = self.env.ref(DRIVER, raise_if_not_found=False)
        self.assertTrue(driver, "the driver %s is missing" % DRIVER)
        self.assertRecordValues(driver, [{
            "code": "STOCK_MOVES", "name": "Stock moves", "company_id": False, "measure_kind": "statistical", "measure_type": "transaction",
            "source": "feeder", "feeder_key": KEY,
        }])
        module, name = DRIVER.split(".")
        self.assertTrue(self.env["ir.model.data"].sudo().search([("module", "=", module), ("name", "=", name)]).noupdate)

    # ---- counts -----------------------------------------------------------------------------------------------------

    def test_every_done_move_counts_once(self):
        """FS-0104 §6: a pick of two products, a delivery, its return, a scrap and an inventory adjustment are 6 moves, whatever their
        quantity: one measure of the month, without center and object."""
        self._pick(self.r1, self.k1)
        self._return(self._deliver(self.m1, 50.0, self.bianchi), 20.0)
        self._scrap(self.r1, 5.0)
        self._inventory(self.m1, 900.0)
        self._collect()
        self.assertEqual(self._counts(), {self.month: 6.0})
        self.assertRecordValues(self._facts(), [{
            "driver_id": self.env.ref(DRIVER).id, "date": self.month, "center_id": False, "cost_object_id": False, "version_id": False,
            "origin": "automatic", "author_id": self.analyst.id,
        }])

    def test_moves_not_done_do_not_count(self):
        """Contract F6: only state done: a draft, a confirmed and a cancelled transfer are out."""
        self._pick()
        draft = self._transfer([(self.r1, 1.0)], center=self.man, validate=False)
        confirmed = self._transfer([(self.r1, 1.0)], center=self.man, validate=False)
        confirmed.action_confirm()
        cancelled = self._transfer([(self.r1, 1.0)], center=self.man, validate=False)
        cancelled.action_cancel()
        self.assertEqual(draft.move_ids.state, "draft", "precondition")
        self.assertIn(confirmed.move_ids.state, ("confirmed", "assigned"), "precondition")
        self.assertEqual(cancelled.move_ids.state, "cancel", "precondition")
        self._collect()
        self.assertEqual(self._counts(), {self.month: 1.0})

    def test_month_of_the_move_date(self):
        """Contract F6: the month is that of the date of the move."""
        self._pick()
        self._pick(self.r1, self.k1, day=self.previous)
        self._collect()
        self.assertEqual(self._counts(), {self.month: 1.0})
        self._collect(self.previous, self.month_end)
        self.assertEqual(self._counts(), {self.previous: 2.0, self.month: 1.0})

    # ---- companies, closed months, who collects, twice ----------------------------------------------------------------

    def test_company_isolation(self):
        """Contract: each company counts its own moves."""
        other = self.setup_other_company(name="F6 other")["company"]
        moves = self.env["stock.move"].sudo().with_company(other).create([{
            "product_id": self.r1.id, "product_uom_qty": 1.0, "company_id": other.id,
            "location_id": self.env.ref("stock.stock_location_suppliers").id, "location_dest_id": self._e4_warehouse(other).lot_stock_id.id,
        } for _i in range(3)])
        moves._action_confirm(merge=False)
        moves.write({"quantity": 1.0, "picked": True})
        moves._action_done()
        self.assertEqual((len(moves), set(moves.mapped("state"))), (3, {"done"}), "precondition: three receipts of the other company")
        self._pick()
        self._collect()
        self.assertFalse(self._facts(other), "the collection of a company writes nothing on another one")
        self._collect(company=other, user=self.env.user)
        self.assertEqual((self._counts(), self._counts(other)), ({self.month: 1.0}, {self.month: 3.0}))

    def test_i1_closed_month_keeps_its_measure(self):
        """I1: the previous month collected and closed, then two more moves dated in it: it keeps its figure, the current one is collected."""
        self._pick(day=self.previous)
        self._collect(self.previous, month_end(self.previous))
        closed = self._facts()
        self.assertEqual(closed.mapped("quantity"), [1.0], "precondition: the previous month is collected")
        self._close(self.previous, threshold=NO_LIMIT)
        self._pick(self.r1, self.k1, day=self.previous)
        self._pick()
        self._collect(self.previous, self.month_end)
        self.assertEqual(self._counts(), {self.previous: 1.0, self.month: 1.0})
        self.assertFalse(closed.history_ids)

    def test_i1_month_closed_before_the_first_collection(self):
        """I1: a month closed without the measure does not get it later, the open one does."""
        self._pick(day=self.previous)
        self._pick()
        self._close(self.previous, threshold=NO_LIMIT)
        self._collect(self.previous, self.month_end)
        self.assertEqual(self._counts(), {self.month: 1.0})

    def test_analyst_without_stock_rights_collects(self):
        """FS-0104 US-02: the Analyst has no stock group (the bridge lets him read a move, no more) and runs the whole collection, as the
        engines do (no key given)."""
        self.assertFalse(self.analyst.has_group("stock.group_stock_user"), "precondition")
        self.assertFalse(self.env["stock.move"].with_user(self.analyst).has_access("write"), "precondition")
        self._pick()
        self._collect(keys=None)
        self.assertEqual(self._counts(), {self.month: 1.0})
        seen = self._facts().with_user(self.analyst)
        self.assertEqual((seen.quantity, seen.author_id), (1.0, self.analyst))

    def test_second_collection_gives_the_same_figures(self):
        """AD-209: the same measure, no history."""
        self._pick(self.r1, self.k1)
        self._collect()
        facts = self._facts()
        self.assertEqual(self._counts(), {self.month: 2.0})
        self._collect()
        self.assertEqual((self._facts(), self._counts()), (facts, {self.month: 2.0}))
        self.assertFalse(facts.history_ids)

    def test_query_count_independent_of_the_moves(self):
        """NFR (AD-209): a collection over 1 more move or over 40 more costs the same queries."""
        self._pick()
        self._collect()
        self._pick()
        few = self._count_queries(self._collect)
        # one transfer each: the core merges the moves of the same product of a transfer
        for _i in range(20):
            self._pick(self.r1, self.k1)
        many = self._count_queries(self._collect)
        self.assertEqual(self._counts(), {self.month: 42.0})
        self.assertLessEqual(many, few + 3, "40 more moves must cost the queries of 1")
