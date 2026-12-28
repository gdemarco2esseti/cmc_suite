"""Lot E7: revenue routing (FS-0108 AC-09, AC-10, §7.2, §11; AD-205; DL-107).

Contract: docs/plans/2026-12-21-lotto-E7-contract.md §1-§3.
- ``res.company.cmc_revenue_routing`` (Boolean, default False) + ``cmc_revenue_center_id`` (M2o analytic account, check_company),
  related in the settings. Routing on without centre -> ValidationError.
- At posting, the share of a revenue line nobody distributed on any plan (DL-219) becomes one
  analytic line on the revenue centre, ``cmc_origin`` = ``revenue``, with ``general_account_id``, ``move_line_id``, the nature
  of the mapping of the date, amount = share of the revenue, ``unit_amount`` = share of the signed quantity.
- Dimensions on every revenue analytic line of an invoice line (routed and distributed): ``product_id``, ``partner_id``
  (commercial partner), ``cmc_salesperson_id`` (``invoice_user_id``), ``cmc_state_id`` / ``cmc_country_id`` (commercial partner).
- Credit note: dimensions of the origin line (``reversed_entry_id``, same product) if found, else its own.
- An approved exclusion (DL-107) is never routed. A routed line is never cost (E3).
"""

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .e7_common import E7Common
from .f2_01b_common import NOV, NOV_DAY, OCT, OCT_28, OCT_DAY

NO_LIMIT = 1e9


@tagged("post_install", "-at_install")
class TestE7RevenueRouting(E7Common):
    # ---- 1. configuration ---------------------------------------------------------------------------------------------

    def test_ad205_routing_off_by_default(self):
        """AD-205 / DL-102: a company that does not route its revenues keeps today's behaviour: no routed line."""
        self.assertFalse(self.company.cmc_revenue_routing, "routing is off by default")
        move = self._fv0412()
        self.assertFalse(self._revenue_lines(move), "no analytic line for a revenue nobody distributed")

    def test_ad205_routing_needs_a_revenue_center(self):
        """AD-205: the core needs an analytic account on a line, so routing on without the revenue centre is refused."""
        with self.assertRaises(ValidationError):
            self.company.sudo().write({"cmc_revenue_routing": True, "cmc_revenue_center_id": False})

    def test_ad205_revenue_center_of_another_company_refused(self):
        """AD-205 / multi-company: the revenue centre belongs to the company it routes for."""
        other = self.setup_other_company(name="E7 other")["company"]
        with self.assertRaises(UserError):
            other.sudo().write({"cmc_revenue_routing": True, "cmc_revenue_center_id": self.ven.id})

    def test_ad205_settings_expose_routing(self):
        """AD-205: the Controller finds the switch and the centre in the Controlling settings."""
        fields_ = self.env["res.config.settings"]._fields
        self.assertIn("cmc_revenue_routing", fields_)
        self.assertIn("cmc_revenue_center_id", fields_)

    # ---- 2. AC-09: invoice without distribution -----------------------------------------------------------------------

    def test_ac09_invoice_without_distribution_routed_with_dimensions(self):
        """FS-0108 AC-09: FV/2026/0412 (100 pcs P1 at 120.00, Rossi Spa MI, agent G. Conti) -> one revenue of 12,000.00, quantity
        100, product P1, family Valvole, customer Rossi Spa, area MI, agent G. Conti, on the revenue centre."""
        self._map(self.acc_sales, self.n_revenue)
        self._routing()
        move = self._fv0412(partner=self.rossi_contact)
        routed = self._routed(move)
        self.assertRecordValues(routed, [{
            "account_id": self.ven.id, "amount": 12000.00, "unit_amount": 100.0, "product_id": self.p1.id,
            "partner_id": self.rossi.id, "cmc_salesperson_id": self.conti.id, "cmc_state_id": self.state_mi.id,
            "cmc_country_id": self.italy.id, "general_account_id": self.acc_sales.id, "date": OCT_DAY,
            "cmc_cost_element_id": self.n_revenue.id, "cmc_excluded": False,
        }])
        self.assertEqual(routed.product_category, self.valves, "the family is read from the product")
        self.assertEqual(routed.move_line_id, self._gl_lines(move, self.acc_sales), "the line opens the invoice line")

    def test_ac09_area_is_the_commercial_partner_one(self):
        """FS-0108 §5.4 / contract: the area of an invoice to a contact (Torino) is the one of the customer (Milano)."""
        self._routing()
        routed = self._routed(self._fv0412(partner=self.rossi_contact))
        self.assertEqual((routed.partner_id, routed.cmc_state_id), (self.rossi, self.state_mi))

    def test_ac09_unmapped_revenue_routed_without_nature(self):
        """AD-205: the routing does not wait for a mapping: the revenue is routed, the nature stays empty."""
        self._routing()
        routed = self._routed(self._fv0412())
        self.assertRecordValues(routed, [{"account_id": self.ven.id, "amount": 12000.00, "cmc_cost_element_id": False}])

    def test_routing_off_creates_nothing(self):
        """DL-102: with routing off a revenue without distribution has no analytic line (QC-06 is then not applicable)."""
        self._routing(on=False)
        self.assertFalse(self._revenue_lines(self._fv0412()))

    def test_revenue_without_product_routed_with_empty_product(self):
        """FS-0108 §7.2: a descriptive invoice line with an amount -> revenue with empty product (QC-16 warns)."""
        self._routing()
        move = self._invoice([(None, 1.0, 300.0, None, None)])
        self.assertRecordValues(self._routed(move), [{"amount": 300.00, "product_id": False, "partner_id": self.rossi.id}])

    def test_several_lines_one_routed_line_each(self):
        """AD-205: each invoice line nobody distributed gets its routed line, with its own product and quantity."""
        self._routing()
        move = self._invoice([(self.p1, 10.0, 120.0, None, None), (self.p2, 4.0, 50.0, None, None)])
        routed = self._routed(move).sorted(lambda line: line.product_id.default_code)
        self.assertRecordValues(routed, [
            {"product_id": self.p1.id, "amount": 1200.00, "unit_amount": 10.0},
            {"product_id": self.p2.id, "amount": 200.00, "unit_amount": 4.0},
        ])

    # ---- 3. partial distribution, exclusion, cost base -------------------------------------------------------------------

    def test_partial_distribution_routes_only_the_rest(self):
        """AD-205: 60 % distributed on COM by the accountant -> 7,200.00 on COM, only 4,800.00 (40 pcs) routed."""
        self._routing()
        move = self._fv0412(distribution=[(self.com, 60.0)])
        self.assertRecordValues(self._routed(move), [{"account_id": self.ven.id, "amount": 4800.00, "unit_amount": 40.0}])
        self.assertEqual(round(sum(self._distributed(move).mapped("amount")), 2), 7200.00, "the distribution stays as typed")

    def test_full_distribution_not_routed(self):
        """AD-205: a revenue distributed 100 % on a centre is not routed."""
        self._routing()
        self.assertFalse(self._routed(self._fv0412(distribution=[(self.com, 100.0)])))

    def test_distributed_lines_carry_the_dimensions(self):
        """FS-0103 AC-11 / contract §2: the share the accountant distributed carries agent and area too (the analysis reads both)."""
        self._routing()
        distributed = self._distributed(self._fv0412(distribution=[(self.com, 60.0)]))
        self.assertRecordValues(distributed, [{
            "cmc_salesperson_id": self.conti.id, "cmc_state_id": self.state_mi.id, "cmc_country_id": self.italy.id, "partner_id": self.rossi.id,
        }])

    def test_dl107_excluded_revenue_not_routed(self):
        """DL-107: a gain on an account excluded as extraordinary is never routed, with or without distribution."""
        self._routing()
        self._map(self.acc_gain, reason="extraordinary")
        bare = self._invoice([(None, 1.0, 1000.0, None, self.acc_gain)])
        distributed = self._invoice([(None, 1.0, 500.0, [(self.com, 100.0)], self.acc_gain)])
        self.assertFalse(self._routed(bare | distributed, self.acc_gain), "an excluded revenue is not routed")
        self.assertEqual(set(self._distributed(distributed, self.acc_gain).mapped("cmc_excluded")), {True}, "DL-107 flag kept")

    def test_e3_routed_revenue_never_in_the_cost_base(self):
        """E3 (DL-048): a routed revenue is never cost, whatever its sign."""
        self._routing()
        routed = self._routed(self._fv0412())
        Analytic = self.env["account.analytic.line"].sudo()
        self.assertFalse(Analytic.search([("id", "in", routed.ids)] + Analytic._cmc_cost_base_domain()))

    # ---- 4. AC-10: credit notes ------------------------------------------------------------------------------------------

    def _credit_note(self, invoice, quantity, day=NOV_DAY, salesperson=None, product=None):
        refund = invoice.with_user(self.accountant)._reverse_moves([{"date": day, "invoice_date": day}])
        line = refund.invoice_line_ids
        vals = {"quantity": quantity}
        if product:
            vals["product_id"] = product.id
            vals["price_unit"] = 120.0
        refund.write({"invoice_line_ids": [Command.update(line.id, vals)], **({"invoice_user_id": salesperson.id} if salesperson else {})})
        refund.action_post()
        return refund

    def test_ac10_credit_note_mirrors_the_invoice(self):
        """FS-0108 AC-10: NC/2026/0031 in November for 5 pcs of P1 -> -600.00 and -5 pcs with the dimensions of FV/2026/0412,
        in November, even if the customer moved to Torino and the credit note names another salesperson; October does not change."""
        self._routing()
        invoice = self._fv0412()
        october = self._routed(invoice)
        october_values = october.read(["amount", "unit_amount", "date"])
        self.rossi.state_id = self.state_to
        refund = self._credit_note(invoice, 5.0, salesperson=self.ferri)
        self.assertRecordValues(self._routed(refund), [{
            "account_id": self.ven.id, "amount": -600.00, "unit_amount": -5.0, "date": NOV_DAY, "product_id": self.p1.id,
            "partner_id": self.rossi.id, "cmc_salesperson_id": self.conti.id, "cmc_state_id": self.state_mi.id,
        }])
        self.assertEqual(self._routed(invoice), october, "October keeps its line")
        self.assertEqual(october.read(["amount", "unit_amount", "date"]), october_values, "October does not change")

    def test_ac10_credit_note_without_origin_takes_its_own_dimensions(self):
        """FS-0108 §11: without the link to the origin invoice the dimensions come from the credit note line itself."""
        self._routing()
        self.rossi.state_id = self.state_to
        refund = self._invoice([(self.p1, 5.0, 120.0, None, None)], move_type="out_refund", salesperson=self.ferri, day=NOV_DAY)
        self.assertRecordValues(self._routed(refund), [{
            "amount": -600.00, "unit_amount": -5.0, "cmc_salesperson_id": self.ferri.id, "cmc_state_id": self.state_to.id,
        }])

    def test_ac10_credit_note_line_not_in_origin_takes_its_own_dimensions(self):
        """AD-205 invariant: the origin is known at move level only; a product the invoice did not have finds no origin line."""
        self._routing()
        invoice = self._fv0412()
        refund = self._credit_note(invoice, 2.0, salesperson=self.ferri, product=self.p2)
        # the new product moves the line to its own income account
        self.assertRecordValues(self._routed(refund, refund.sudo().invoice_line_ids.account_id), [{"product_id": self.p2.id, "cmc_salesperson_id": self.ferri.id, "unit_amount": -2.0}])

    # ---- 5. rights: the accountant never gets a controlling error ---------------------------------------------------------

    def test_rights_accountant_posts_and_routing_runs(self):
        """FS-0108 §3 / AD-205: the accountant without CdG groups posts; the routing runs in his posting, he sees no error."""
        self.assertFalse(self.accountant.has_group("cmc_base.group_cmc_user"), "precondition: no CdG group")
        self._routing()
        move = self._fv0412(distribution=[(self.com, 50.0)])
        self.assertEqual(move.state, "posted")
        self.assertEqual(round(sum(self._routed(move).mapped("amount")), 2), 6000.00)

    def test_rights_late_invoice_in_closed_month_lands_in_first_open(self):
        """AD-205 / I1 / DL-083: an invoice of 28/10 posted after October closed: no error for the accountant, the routed line is
        born on 01/11 with competence 28/10; nothing is written in October."""
        self._routing()
        self._close(OCT, threshold=NO_LIMIT)
        move = self._invoice([(self.p1, 1.0, 900.0, None, None)], day=OCT_28)
        self.assertEqual(move.state, "posted")
        self.assertRecordValues(self._routed(move), [{"date": NOV, "cmc_competence_date": OCT_28, "amount": 900.00}])
