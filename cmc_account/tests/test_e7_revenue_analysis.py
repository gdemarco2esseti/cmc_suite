"""Lot E7: revenue analysis by customer without an analytic account per customer, backfill, multi-company, query counts
(FS-0103 AC-11, FS-0108 US-04; AD-205; NFR of Lot E; I1).

Contract: docs/plans/2026-12-21-lotto-E7-contract.md §3, §6, §7.
- ``account.analytic.line._cmc_revenue_by_object(company, date_from, date_to, object_type)`` -> ``{record: (amount, quantity)}``
  of the revenue analytic lines (not excluded) of the window, grouped by the read rule of the ``cmc.cost.object.type``:
  partner -> ``partner_id``, salesperson -> ``cmc_salesperson_id``, partner_area -> ``cmc_state_id``, product -> ``product_id``,
  product_category -> category of the product. Gate as the readers (``group_cmc_user`` + company), one ``_read_group``.
- Backfill: ``_cmc_reclassify_diff`` / ``_cmc_reclassify_apply`` (wizard ``cmc.reclassify.wizard``) bring the routed lines of the
  open months in line with the setting of today (routing, revenue centre); closed months untouched (I1).
"""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import new_test_user, tagged

from .e7_common import E7Common
from .f2_01b_common import NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, OCT_END

NO_LIMIT = 1e9


@tagged("post_install", "-at_install")
class TestE7RevenueAnalysis(E7Common):
    def _object_type(self, object_type, company=None):
        # cmc_direct_costing (FS-0301 §6) may have given the company the type already
        Type = self.env["cmc.cost.object.type"].sudo()
        vals = {"company_id": (company or self.company).id, "object_type": object_type}
        return Type.search([(key, "=", value) for key, value in vals.items()]) or Type.create(vals)

    def _by(self, object_type, user=None, date_from=OCT, date_to=OCT_END, company=None):
        result = self.env["account.analytic.line"].with_user(user or self.analyst)._cmc_revenue_by_object(
            company or self.company, date_from, date_to, object_type,
        )
        return {record: (round(amount, 2), round(quantity, 2)) for record, (amount, quantity) in result.items()}

    # ---- 1. AC-11: by customer, without an analytic account per customer ------------------------------------------------

    def test_ac11_revenue_by_customer_without_customer_account(self):
        """FS-0103 AC-11: the Customer type reads the partner of the line; Rossi Spa shows 12,000.00 and no analytic account
        «Rossi Spa» exists in any plan."""
        self._routing()
        self._fv0412(partner=self.rossi_contact)
        self._invoice([(self.p2, 10.0, 50.0, None, None)], partner=self.bianchi)
        customer = self._object_type("customer")
        self.assertEqual(self._by(customer), {self.rossi: (12000.00, 100.0), self.bianchi: (500.00, 10.0)})
        accounts = self.env["account.analytic.account"].sudo().with_context(active_test=False).search([("name", "ilike", "Rossi")])
        self.assertFalse(accounts, "no analytic account per customer")

    def test_ac11_partial_distribution_counts_whole_revenue(self):
        """FS-0103 AC-11 / AD-205: 60 % distributed on COM + 40 % routed: the customer, the agent and the area see 12,000.00."""
        self._routing()
        self._fv0412(distribution=[(self.com, 60.0)])
        self.assertEqual(self._by(self._object_type("customer")), {self.rossi: (12000.00, 100.0)})
        self.assertEqual({k: v[0] for k, v in self._by(self._object_type("agent")).items()}, {self.conti: 12000.00})
        self.assertEqual({k: v[0] for k, v in self._by(self._object_type("area")).items()}, {self.state_mi: 12000.00})

    def test_ac09_revenue_by_product_and_family(self):
        """FS-0108 AC-09 / US-04: the same lines grouped by product (P1 12,000.00, 100 pcs) and by family (Valvole)."""
        self._routing()
        self._fv0412()
        self._invoice([(self.p2, 10.0, 50.0, None, None)])
        self.assertEqual(self._by(self._object_type("product")), {self.p1: (12000.00, 100.0), self.p2: (500.00, 10.0)})
        self.assertEqual({k: v[0] for k, v in self._by(self._object_type("product_family")).items()}, {self.valves: 12500.00})

    def test_ac10_credit_note_nets_on_the_customer(self):
        """FS-0108 AC-10: the November credit note of 600.00 lowers Rossi Spa in November only."""
        self._routing()
        invoice = self._fv0412()
        refund = invoice.with_user(self.accountant)._reverse_moves([{"date": NOV_DAY, "invoice_date": NOV_DAY}])
        refund.write({"invoice_line_ids": [Command.update(refund.invoice_line_ids.id, {"quantity": 5.0})]})
        refund.action_post()
        customer = self._object_type("customer")
        self.assertEqual(self._by(customer), {self.rossi: (12000.00, 100.0)}, "October does not change")
        self.assertEqual(self._by(customer, date_from=NOV, date_to=NOV_END), {self.rossi: (-600.00, -5.0)})

    def test_dl107_excluded_revenue_not_in_the_analysis(self):
        """DL-107: an excluded gain distributed on COM is not revenue of the customer."""
        self._routing()
        self._map(self.acc_gain, reason="extraordinary")
        self._fv0412()
        self._invoice([(None, 1.0, 1000.0, [(self.com, 100.0)], self.acc_gain)])
        self.assertEqual(self._by(self._object_type("customer")), {self.rossi: (12000.00, 100.0)})

    def test_rights_analysis_analyst_yes_outsider_no(self):
        """FS-0108 §3: the Analyst reads the analysis; a user without CdG groups is refused."""
        self._routing()
        self._fv0412()
        customer = self._object_type("customer")
        self.assertTrue(self._by(customer, user=self.analyst))
        with self.assertRaises(AccessError):
            self._by(customer, user=self.outsider)

    # ---- 2. backfill of the open months (reclassification) --------------------------------------------------------------

    def test_backfill_open_month_through_reclassification(self):
        """AD-205: invoices posted before the switch are routed by the reclassification of their open month (Controller)."""
        move = self._fv0412()
        self._routing()
        self.assertFalse(self._routed(move), "the switch alone writes nothing")
        rows = self.env["account.move.line"].sudo()._cmc_reclassify_diff(self.company, OCT, OCT_END)
        self.assertIn(self._gl_lines(move, self.acc_sales).id, [row["move_line_id"] for row in rows], "the preview lists the revenue")
        self._reclassify(OCT)
        self.assertRecordValues(self._routed(move), [{"account_id": self.ven.id, "amount": 12000.00, "cmc_salesperson_id": self.conti.id}])
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "passed")

    def test_backfill_nothing_to_do_when_routed_at_posting(self):
        """AD-205: a revenue routed at posting is what the engine says today: the preview does not list it."""
        self._routing()
        move = self._fv0412(distribution=[(self.com, 30.0)])
        rows = self.env["account.move.line"].sudo()._cmc_reclassify_diff(self.company, OCT, OCT_END)
        self.assertNotIn(self._gl_lines(move, self.acc_sales).id, [row["move_line_id"] for row in rows])

    def test_backfill_closed_month_untouched(self):
        """I1: October closed without routing; routing on and a reclassification over October..November route November only,
        and the revenue rows of the closed October do not move."""
        october = self._fv0412()
        self._close(OCT, threshold=NO_LIMIT)
        before = self._revenue_rows(self._statement(OCT, OCT_END))
        november = self._invoice([(self.p2, 10.0, 50.0, None, None)], day=NOV_DAY)
        self._routing()
        self.env["account.move.line"].sudo()._cmc_reclassify_apply(self.company, OCT, NOV_END)
        self.assertFalse(self._routed(october), "I1: closed October untouched")
        self.assertEqual(round(sum(self._routed(november).mapped("amount")), 2), 500.00, "November routed")
        self.assertEqual(self._revenue_rows(self._statement(OCT, OCT_END)), before, "the photograph of October holds")

    def test_backfill_new_revenue_center_moves_open_lines(self):
        """AD-205: the revenue centre changes; the reclassification of the open month moves the routed lines to the new one."""
        self._routing()
        move = self._fv0412()
        self._routing(center=self.ven2)
        self._reclassify(OCT)
        self.assertRecordValues(self._routed(move), [{"account_id": self.ven2.id, "amount": 12000.00}])

    def test_backfill_routing_switched_off_removes_open_lines(self):
        """AD-205: routing switched off; the reclassification of the open month removes its routed lines (QC-06 not applicable)."""
        self._routing()
        move = self._fv0412()
        self._routing(on=False)
        self._reclassify(OCT)
        self.assertFalse(self._routed(move))
        self.assertEqual(self._qc06(self._checks(self._period(OCT))).state, "not_applicable")

    # ---- 3. multi-company -------------------------------------------------------------------------------------------------

    def _other(self):
        data = self.setup_other_company(name="E7 other")
        other = data["company"]
        center = self.env["account.analytic.account"].create({
            "name": "E7 Ricavi altra", "code": "VENB", "cmc_center_type": "final", "plan_id": self.plan.id, "company_id": other.id,
        })
        return other, center

    def test_multi_company_routing_is_per_company(self):
        """FS-0111 / AD-205: routing on in Alfa does not route the other company; switched on there, it routes on its own centre."""
        other, center = self._other()
        self._routing()
        rows = [(self.p1, 1.0, 100.0, None, None)]
        off = self._invoice(rows, company=other, user=self.env.user, salesperson=self.env.user)
        self.assertFalse(off.sudo().line_ids.analytic_line_ids, "the other company does not route")
        self._routing(center=center, company=other)
        on = self._invoice(rows, company=other, user=self.env.user, salesperson=self.env.user)
        routed = on.sudo().line_ids.analytic_line_ids.filtered(lambda line: line.cmc_origin == "revenue")
        self.assertRecordValues(routed, [{"account_id": center.id, "company_id": other.id, "amount": 100.00}])

    def test_multi_company_analysis_isolated(self):
        """FS-0111: the Analyst of Alfa cannot read the analysis of the other company; Alfa's figures ignore its invoices."""
        other, center = self._other()
        self._routing()
        self._routing(center=center, company=other)
        self._fv0412()
        self._invoice([(self.p1, 1.0, 999.0, None, None)], company=other, user=self.env.user, salesperson=self.env.user)
        self.assertEqual(self._by(self._object_type("customer")), {self.rossi: (12000.00, 100.0)})
        with self.assertRaises(AccessError):
            self._by(self._object_type("customer", company=other), company=other)

    # ---- 4. query counts (unbounded: invoice lines, months) ---------------------------------------------------------------

    def _many(self, invoices, lines):
        partners = self.env["res.partner"].create([
            {"name": f"E7 Q{index}", "is_company": True, "country_id": self.italy.id, "state_id": self.state_mi.id} for index in range(invoices)
        ])
        for index, partner in enumerate(partners):
            self._invoice(
                [(self.p1 if line % 2 else self.p2, 1.0 + line, 10.0 + index, [(self.com, 50.0)] if line % 3 == 0 else None, None)
                 for line in range(lines)],
                partner=partner, salesperson=self.conti if index % 2 else self.ferri,
            )

    def test_query_count_posting_overhead_independent_of_lines(self):
        """NFR Lot E / AD-205: what the routing adds to a posting does not grow with the invoice lines (1 vs 30 lines)."""

        def post(lines):
            move = self._invoice([(self.p1, 1.0, 10.0 + line, None, None) for line in range(lines)], post=False)
            return self._count_queries(move.action_post)

        self._routing(on=False)
        post(1)  # warm the caches, as below
        off_1, off_30 = post(1), post(30)
        self._routing()
        post(1)
        on_1, on_30 = post(1), post(30)
        self.assertLessEqual(on_30 - off_30, (on_1 - off_1) + 3, f"routing overhead grows with lines: 1 line +{on_1 - off_1}, 30 lines +{on_30 - off_30}")

    def test_query_count_qc06_and_analysis_constant(self):
        """NFR Lot E: QC-06, the revenue totals and the analysis by customer cost the same queries for 2 or 60 invoice lines."""
        self._routing()
        customer = self._object_type("customer")
        Line = self.env["account.move.line"].with_user(self.analyst)

        period = self._period(OCT)
        Check = self.env["cmc.quality.check"].sudo()
        Check._cmc_ensure_catalog(self.company)

        def measure():
            return (
                self._count_queries(lambda: Check._cmc_qc_06(period)),
                self._count_queries(lambda: Line._cmc_revenue_totals(self.company, OCT, OCT_END)),
                self._count_queries(lambda: self._by(customer)),
            )

        self._many(1, 2)
        small = measure()
        self._many(10, 6)
        large = measure()
        for name, low, high in zip(("QC-06", "totals", "analysis"), small, large, strict=True):
            self.assertLessEqual(high, low + 2, f"{name} grows with the lines: {low} -> {high}")

    def test_query_count_backfill_preview_constant(self):
        """NFR Lot E: the preview of the reclassification reads the revenues in batch (2 vs 60 lines to route)."""
        Line = self.env["account.move.line"].sudo()
        self._many(1, 2)
        self._routing()
        small = self._count_queries(lambda: Line._cmc_reclassify_diff(self.company, OCT, OCT_END))
        self._routing(on=False)
        self._many(10, 6)
        self._routing()
        large = self._count_queries(lambda: Line._cmc_reclassify_diff(self.company, OCT, OCT_END))
        self.assertLessEqual(large, small + 3, f"the preview grows with the lines: {small} -> {large}")

    def test_ac11_volume_no_customer_accounts(self):
        """FS-0103 AC-11 at volume: 10 customers, no analytic account created for any of them."""
        before = self.env["account.analytic.account"].sudo().with_context(active_test=False).search_count([])
        self._routing()
        self._many(10, 3)
        self.assertEqual(len(self._by(self._object_type("customer"))), 10)
        self.assertEqual(self.env["account.analytic.account"].sudo().with_context(active_test=False).search_count([]), before)

    def test_salesperson_without_rights_is_a_dimension_only(self):
        """FS-0108 §3: the agent is a dimension, not a user of the CdG: a salesperson without any group still gets his revenue."""
        agent = new_test_user(self.env, login="e7_agent", name="E7 Agente", groups="base.group_user",
                              company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
        self._routing()
        self._invoice([(self.p1, 2.0, 100.0, None, None)], salesperson=agent, day=OCT_DAY)
        self.assertEqual({k: v[0] for k, v in self._by(self._object_type("agent")).items()}, {agent: 200.00})
