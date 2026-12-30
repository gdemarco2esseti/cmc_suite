"""FS-0311 - equipment replacement: relevant flows per year, sunk book value, NPV and indifference rate.

Contract: ``h3_common`` §3. Figures of §7 in thousands: old machine 400 of book value and 40 of salvage, 800 a year to run;
new one 600, 460 a year, two years; revenue 1,100 a year in both.
"""

from lxml import html as lxml_html

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .h3_common import DAY, YEAR_FROM, H3Case

BOOK_VALUE_MSG = "The net book value is a sunk cost: it is already recorded as an excluded item"
HORIZON_MSG = "The alternatives cover different horizons: align the lives or add the residual value at the end of the horizon"


@tagged("post_install", "-at_install")
class TestH3Fs0311(H3Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.cmc_discount_rate = 10.0

    def _flows(self, decision, alternative, *flows):
        return decision.env["cmc.decision.flow"].create([
            {"decision_id": decision.id, "alternative_id": alternative.id, "kind": kind, "year": year, "amount": amount}
            for kind, year, amount in flows
        ])

    def _replacement(self, keep=800, replace=460, book_value=400, **vals):
        decision = self._decision(
            "replace", alternatives=("Replace",), name="Replace press P-12", horizon_years=2, book_value=book_value, **vals,
        )
        self._flows(decision, self._current(decision), ("operating_cost", 1, keep), ("operating_cost", 2, keep))
        self._flows(
            decision, self._other(decision), ("investment", 0, 600), ("salvage", 0, 40),
            ("operating_cost", 1, replace), ("operating_cost", 2, replace),
        )
        return decision

    def _computed(self, **vals):
        decision = self._replacement(**vals)
        decision.action_compute()
        return decision

    # ---- acceptance criteria -----------------------------------------------------------

    def test_ac01_undiscounted_result(self):
        # FS-0311 AC-01 / §7: keep 1,600, replace 1,480, +120 = -560 +340 +340
        decision = self._computed()
        self.assertEqual((self._current(decision).relevant_cost, self._other(decision).relevant_cost), (1600.0, 1480.0))
        self.assertEqual(self._other(decision).differential, 120.0)
        self.assertRecordValues(decision, [{"current_total": -1600.0, "alternative_total": -1480.0, "differential": 120.0}])
        self.assertEqual([(row.year, row.amount) for row in decision.cash_flow_result_ids.sorted("year")], [(0, -560.0), (1, 340.0), (2, 340.0)])

    def test_ac02_book_value_is_sunk(self):
        # FS-0311 AC-02: 400 among the excluded items, the loss of 360 in the accounting information only
        decision = self._computed()
        self.assertEqual(decision._cmc_excluded_items(), [{"name": "Net book value", "classification": "sunk", "amount": 400.0}])
        self.assertEqual(decision.disposal_loss, 360.0)
        without = self._computed(book_value=0)
        self.assertEqual((decision.differential, decision.npv), (without.differential, without.npv))

    def test_ac03_book_value_refused_as_a_cost(self):
        # FS-0311 AC-03: with its sunk nature, or as a year-0 cost of the same amount
        decision = self._replacement()
        base = {"decision_id": decision.id, "alternative_id": self._other(decision).id, "year": 0, "kind": "other_cost", "amount": 400}
        for vals in ({"element_id": self.el_sunk.id}, {}):
            with self.subTest(vals=vals), self.assertRaisesRegex(ValidationError, BOOK_VALUE_MSG):
                decision.env["cmc.decision.flow"].create({**base, **vals})

    def test_ac04_npv_at_the_company_rate(self):
        # FS-0311 AC-04: 309.09 + 280.99 - 560 = +30.08 -> replace
        decision = self._computed()
        self.assertEqual(decision.discount_rate, 10.0)
        self.assertRecordValues(decision, [{"has_npv": True, "npv": 30.08, "verdict": "alternative", "verdict_label": "Replace"}])
        present = decision.cash_flow_result_ids.sorted("year").mapped("present_value")
        for value, expected in zip(present, (-560.0, 309.09, 280.99), strict=True):
            self.assertAlmostEqual(value, expected, places=2)

    def test_ac05_indifference_rate(self):
        # FS-0311 AC-05: 13.98%
        decision = self._computed()
        self.assertTrue(decision.has_irr)
        self.assertAlmostEqual(decision.irr, 13.98, places=2)

    def test_ac06_higher_rate_turns_the_outcome(self):
        # FS-0311 AC-06: at 15% the NPV is -7.26 -> keep, although the undiscounted result is still +120
        decision = self._computed()
        decision.action_reset_to_draft()
        decision.discount_rate = 15.0
        decision.action_compute()
        self.assertRecordValues(decision, [{"npv": -7.26, "differential": 120.0, "verdict": "current", "verdict_label": "Keep machine"}])
        # the amount next to the verdict is the one the verdict rests on, not the undiscounted +120
        self.assertAlmostEqual(decision.verdict_amount, 7.26, places=2)

    def test_ac07_different_horizons(self):
        # FS-0311 AC-07 / §7.2: 3 years to keep against 2 of the new machine: the warning, the figures stay
        decision = self._replacement()
        self._current(decision).horizon_years = 3
        decision.action_compute()
        self.assertIn(HORIZON_MSG, decision.horizon_note or "")
        self.assertRecordValues(decision, [{"state": "done", "differential": 120.0}])

    def test_ac08_printed_assumptions(self):
        # FS-0311 AC-08
        decision = self._approved(self._computed())
        expected = "Rate 10% (company default) · end-of-year flows · taxes not considered"
        self.assertEqual(decision.method_statement, expected)
        report = self._as(self.direction, self.env["ir.actions.report"])
        content = report._render_qweb_html("cmc_direct_costing.action_report_cmc_decision", decision.ids)[0]
        self.assertIn(expected, " ".join(lxml_html.fromstring(content.decode()).text_content().split()))

    # ---- rules of §11 and errors of §7.2 -----------------------------------------------

    def test_sensitivity_on_the_rate(self):
        # FS-0311 §7.1 step 4, read by the Direction: 72.20 at 5%, -7.26 at 15%, 0 at the indifference rate
        decision = self._computed()
        curve = self._as(self.direction, decision).cmc_npv_curve([5.0, 10.0, 15.0, decision.irr])
        self.assertEqual([point["rate"] for point in curve[:3]], [5.0, 10.0, 15.0])
        for point, expected in zip(curve, (72.20, 30.08, -7.26, 0.0), strict=True):
            self.assertAlmostEqual(point["npv"], expected, places=2)
        with self.assertRaises(AccessError):
            self._as(self.outsider, decision).cmc_npv_curve([5.0])

    def test_equal_revenue_is_shown_and_excluded(self):
        # FS-0311 §11: 1,100 a year in both alternatives changes no figure
        decision = self._replacement()
        rows = self._flows(decision, self._current(decision), ("revenue", 1, 1100), ("revenue", 2, 1100))
        rows |= self._flows(decision, self._other(decision), ("revenue", 1, 1100), ("revenue", 2, 1100))
        decision.action_compute()
        self.assertEqual(rows.mapped("relevant"), [False] * 4)
        self.assertEqual(self._current(decision).relevant_cost, 1600.0)
        self.assertRecordValues(decision, [{"differential": 120.0, "npv": 30.08}])

    def test_different_revenue_is_relevant(self):
        # FS-0311 §5.1 «revenue when different»: 100 more in year 1 -> +220, NPV 30.08 + 90.91
        decision = self._replacement()
        self._flows(decision, self._current(decision), ("revenue", 1, 1100))
        self._flows(decision, self._other(decision), ("revenue", 1, 1200))
        decision.action_compute()
        self.assertEqual(decision.differential, 220.0)
        self.assertAlmostEqual(decision.npv, 120.99, places=2)

    def test_mid_year_flows(self):
        # FS-0311 §5.1: the yearly flows half a year earlier: 590.08 x 1.1^0.5 - 560 = 58.88; indifference 22.03%
        decision = self._computed(flow_timing="mid")
        self.assertAlmostEqual(decision.npv, 58.88, places=2)
        self.assertAlmostEqual(decision.irr, 22.03, places=2)
        self.assertIn("mid-year flows", decision.method_statement)

    def test_no_rate_anywhere(self):
        # FS-0311 §7.2: undiscounted result only, and the warning
        self.company.cmc_discount_rate = 0.0
        decision = self._computed()
        self.assertRecordValues(decision, [{"differential": 120.0, "has_npv": False, "npv": 0.0, "verdict": "alternative"}])
        self.assertIn("Enter a rate for the NPV", decision.npv_note or "")

    def test_typed_rate_is_not_the_company_default(self):
        decision = self._computed(discount_rate=15.0)
        self.assertIn("15%", decision.method_statement)
        self.assertNotIn("company default", decision.method_statement)

    def test_no_change_of_sign(self):
        # FS-0311 §7.2: a new machine that saves nothing has no indifference rate
        decision = self._computed(replace=810)
        self.assertRecordValues(decision, [{"has_irr": False, "irr": 0.0, "verdict": "current"}])
        self.assertIn("not defined", decision.irr_note or "")

    def test_residual_value_aligns_the_horizons(self):
        # FS-0311 §7.2: the old machine lasts one year more, worth 100 at the end of the common horizon: 120 - 100
        decision = self._replacement()
        self._current(decision).horizon_years = 3
        self._flows(decision, self._current(decision), ("residual_value", 2, 100))
        decision.action_compute()
        self.assertEqual(decision.differential, 20.0)
        self.assertFalse(decision.horizon_note)

    def test_flow_after_the_horizon(self):
        # a flow of year 3 on a horizon of 2 is neither counted nor dropped in silence
        decision = self._replacement()
        with self.assertRaises(UserError):  # at the save or at the compute; ValidationError is a UserError
            self._flows(decision, self._current(decision), ("operating_cost", 3, 800))
            decision.action_compute()

    def test_new_machine_may_cost_the_book_value(self):
        # the check on the amount must not refuse an investment that happens to be 400
        decision = self._replacement()
        self._flows(decision, self._other(decision), ("investment", 0, 400))
        decision.action_compute()
        self.assertEqual(decision.differential, -280.0)

    def test_form_proposes_the_company_rate(self):
        # the type chosen on the form brings the rate of the company, as an import or an RPC call does
        with Form(self._as(self.analyst, self.env["cmc.decision"])) as form:
            form.name = "From the form"
            form.date = DAY
            form.decision_type = "replace"
            self.assertEqual(form.discount_rate, 10.0)
        self.assertEqual(form.record.discount_rate, 10.0)

    def test_company_rate_does_not_reach_the_investment_type(self):
        # an investment without a rate keeps reading 0, as before the company had one
        decision = self._decision("investment", alternatives=(), cash_flow_ids=[
            (0, 0, {"year": 0, "amount": -1000}), (0, 0, {"year": 1, "amount": 1200}),
        ])
        decision.action_compute()
        self.assertEqual(decision.npv, 200.0)

    def test_snapshot_keeps_the_excluded_book_value(self):
        # FS-0311 AC-02 on the signed document
        decision = self._submitted(self._computed())
        self.assertEqual(decision.snapshot["excluded"], [{"name": "Net book value", "classification": "sunk", "amount": 400.0}])
        with self.assertRaises(UserError):
            decision.flow_ids[:1].amount = 1.0

    def test_flows_by_role_and_company(self):
        # FS-0311 §3 = FS-0307 §3
        decision = self._computed()
        flows = decision.flow_ids
        self.assertEqual(self._as(self.direction, flows).mapped("amount"), flows.mapped("amount"))
        with self.assertRaises(AccessError):
            self._as(self.direction, flows[:1]).write({"amount": 1.0})
        with self.assertRaises(AccessError):
            self._as(self.outsider, flows[:1]).read(["amount"])
        self.assertFalse(self._as(self.analyst_b, flows.browse()).search([("id", "in", flows.ids)]))

    def test_compute_does_not_grow_with_the_years(self):
        def machine(years):
            decision = self._decision("replace", alternatives=("Replace",), horizon_years=years, horizon_start=YEAR_FROM)
            for alternative, amount in ((self._current(decision), 800), (self._other(decision), 460)):
                self._flows(decision, alternative, *(("operating_cost", year, amount) for year in range(1, years + 1)))
            self._flows(decision, self._other(decision), ("investment", 0, 600))
            return decision

        small, big = machine(2), machine(30)
        self._assert_flat(small.action_compute, big.action_compute)
