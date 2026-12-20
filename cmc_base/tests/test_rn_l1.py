"""Regression tests for the accepted ronin objections on lot L1 (17/12/2026), FS-0207.

CONTRACT RN-001 (``cmc.capacity.analysis.closing_run_id``, same rules as
``cmc.process.run._cmc_check_closing`` and ``cmc.costing.run._check_period_within_closing``):
- (a) the linked closing run must be of the same company, in state ``done`` and must have the SAME period as
  the analysis (changed on purpose: AD-130, L2 - «covers the period» was enough in L1; a quarterly closing
  poured a quarter of cost received into a monthly pool). Otherwise create / write raise ``UserError``
  (``ValidationError`` is accepted: it subclasses it), naming the center.
- (b) on create without ``closing_run_id``: when exactly ONE done closing run of the same company has the same
  period, it is proposed (set); with zero or two+ candidates the field stays empty (AD-130: same period).
- (c) a closing run linked to a capacity analysis cannot be reset to draft: ``action_reset_to_draft`` raises
  ``UserError`` (the run mixin's ``_cmc_check_no_dependents`` contract, AD-002; the analysis is not a run, so
  the dev-lead chooses between a ``cmc.run.usage`` row and a closing-side override of the check).
- (d) migration helper ``cmc.capacity.analysis._cmc_link_closing_runs()`` (recordset method, called by
  ``cmc_base/migrations/19.0.1.8.0/post-migrate.py`` on the analyses without closing): links each analysis to
  its single done closing run of the same company and SAME period (AD-130); with two+ candidates it leaves it
  empty; an analysis already linked is not touched.

CONTRACT RN-003 (AD-130 helper ``_cmc_fixed_variable_pools``, read through ``fixed_cost`` / ``total_cost``): CV =
only the cost lines with behaviour ``variable``; a cost line without ``cmc_behavior`` (unclassified) or
semi-variable joins the fixed pool, like full costing.
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

JAN = {"date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31)}
FEB = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}
Q1 = {"date_from": date(2027, 1, 1), "date_to": date(2027, 3, 31)}
DAY = date(2027, 1, 15)


@tagged("post_install", "-at_install")
class TestRnL1(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        eur = cls.env.ref("base.EUR")
        eur.active = True
        # dedicated companies: closings aggregate the whole company, demo data must not leak in
        cls.company = cls.env["res.company"].create({"name": "RN L1 Co", "currency_id": eur.id})
        cls.other_company = cls.env["res.company"].create({"name": "RN L1 Other Co", "currency_id": eur.id})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.CA = cls.env["cmc.capacity.analysis"]
        cls.Closing = cls.env["cmc.closing.run"]
        cls.center = cls._center("RN L1 F", cls.company)
        cls._cost(cls.center, 1000.0, "fixed")

    @classmethod
    def _center(cls, name, company, ctype="final"):
        return cls.env["account.analytic.account"].create(
            {"name": name, "plan_id": cls.plan.id, "cmc_center_type": ctype, "company_id": company.id}
        )

    @classmethod
    def _cost(cls, center, amount, behavior):
        # Odoo natural sign: a cost is a negative analytic amount
        return cls.env["account.analytic.line"].create({
            "name": "RN L1 %s" % (behavior or "unclassified"), "account_id": center.id, "amount": -amount,
            "date": DAY, "company_id": center.company_id.id, "cmc_behavior": behavior,
        })

    def _closing(self, period, company=None, compute=True):
        closing = self.Closing.create({**period, "company_id": (company or self.company).id, "method": "direct"})
        if compute:
            closing.action_compute()
        return closing

    def _analysis(self, period=JAN, center=None, **vals):
        center = center or self.center
        return self.CA.create({
            **period, "company_id": center.company_id.id, "center_id": center.id,
            "capacity_practical": 100.0, "capacity_actual": 60.0, **vals,
        })

    # ------------------------------------------------------------------ RN-001 (a) checks at write

    def test_rn001_closing_not_covering_period_refused(self):
        """RN-001 ronin L1, 17/12/2026: a January closing on a quarterly analysis, or a February closing on a
        January analysis, would pour the cost received of another period into the fixed pool: refused."""
        jan_closing = self._closing(JAN)
        feb_closing = self._closing(FEB)
        quarterly = self._analysis(Q1, closing_run_id=False)
        with self.assertRaises(UserError):
            quarterly.write({"closing_run_id": jan_closing.id})
        january = self._analysis(JAN, closing_run_id=False)
        with self.assertRaises(UserError):
            january.write({"closing_run_id": feb_closing.id})
        with self.assertRaises(UserError):
            self._analysis(Q1, center=self._center("RN L1 F2", self.company), closing_run_id=jan_closing.id)

    def test_ad130_closing_of_longer_period_refused(self):
        """Changed on purpose: AD-130 (L2, was RN-001 «a quarterly closing covers a January analysis»). The
        quarterly closing's cost received is a quarter's: in a January pool it triples the fixed cost. Only a
        closing of the same period is accepted; the message names the center."""
        q1_closing = self._closing(Q1)
        jan_closing = self._closing(JAN)
        january = self._analysis(JAN, closing_run_id=False)
        with self.assertRaisesRegex(UserError, "RN L1 F"):
            january.write({"closing_run_id": q1_closing.id})
        january.write({"closing_run_id": jan_closing.id})
        self.assertEqual(january.closing_run_id, jan_closing)
        # moving the analysis out of the closing period is refused too
        with self.assertRaises(UserError):
            january.write({"date_to": date(2027, 1, 15)})

    def test_rn001_draft_closing_refused(self):
        """RN-001 ronin L1, 17/12/2026: a draft closing has no reliable cost received (same rule as full
        costing `_cmc_compute`): linking it is refused."""
        draft = self._closing(JAN, compute=False)
        self.assertEqual(draft.state, "draft")
        january = self._analysis(JAN, closing_run_id=False)
        with self.assertRaises(UserError):
            january.write({"closing_run_id": draft.id})

    def test_rn001_closing_of_other_company_refused(self):
        """RN-001 ronin L1, 17/12/2026: the closing of another company is refused (multi-company guard;
        `check_company` may already cover it — kept as a regression guard)."""
        self._center("RN L1 other F", self.other_company)
        other = self._closing(JAN, company=self.other_company)
        january = self._analysis(JAN, closing_run_id=False)
        with self.assertRaises(UserError):
            january.write({"closing_run_id": other.id})

    # ------------------------------------------------------------------ RN-001 (b) proposal on create

    def test_rn001_single_covering_closing_proposed_on_create(self):
        """RN-001 ronin L1, 17/12/2026, changed on purpose by AD-130 (L2): with exactly one done closing of the
        SAME period, the analysis created without closing gets it; a quarterly closing that only covers January
        is no longer a candidate."""
        self._closing(Q1)  # covers January, other period: not a candidate since AD-130
        closing = self._closing(JAN)
        self._closing(FEB, compute=False)  # draft: not a candidate
        self._center("RN L1 other F2", self.other_company)
        self._closing(JAN, company=self.other_company)  # other company: not a candidate
        ca = self._analysis(JAN)
        self.assertEqual(ca.closing_run_id, closing)

    def test_ad130_only_longer_closing_none_proposed(self):
        """AD-130 (L2): only a quarterly closing exists - nothing is proposed for a January analysis."""
        self._closing(Q1)
        ca = self._analysis(JAN)
        self.assertFalse(ca.closing_run_id)

    def test_rn001_two_candidates_none_proposed(self):
        """RN-001 ronin L1, 17/12/2026 (candidates per AD-130): two done closings of January (two methods, as when
        comparing): the choice is the user's, nothing is proposed."""
        self._closing(JAN)
        self._closing(JAN)
        ca = self._analysis(JAN)
        self.assertFalse(ca.closing_run_id)

    # ------------------------------------------------------------------ RN-001 (c) reset protection

    def test_rn001_linked_closing_cannot_be_reset(self):
        """RN-001 ronin L1, 17/12/2026: resetting a closing read by a capacity analysis would silently drop the
        cost received from its fixed pool (AD-002): refused while linked; free again once unlinked."""
        closing = self._closing(JAN)
        ca = self._analysis(JAN, closing_run_id=closing.id)
        self.assertEqual(ca.closing_run_id, closing)
        with self.assertRaises(UserError):
            closing.action_reset_to_draft()
        self.assertEqual(closing.state, "done")
        ca.closing_run_id = False
        closing.action_reset_to_draft()
        self.assertEqual(closing.state, "draft")

    # ------------------------------------------------------------------ RN-001 (d) migration helper

    def test_rn001_migration_helper_links_single_candidate(self):
        """RN-001 ronin L1, 17/12/2026, candidates per AD-130 (L2): the migration links the existing analyses to
        their single done closing of the SAME period; a closing that only covers the period, two candidates or an
        analysis already linked are left alone."""
        self.assertTrue(hasattr(self.CA, "_cmc_link_closing_runs"),
                        "contract: cmc.capacity.analysis._cmc_link_closing_runs() is missing")
        center_b = self._center("RN L1 FB", self.company)
        center_c = self._center("RN L1 FC", self.company)
        # analyses existing before any closing (as in the databases before 19.0.1.8.0)
        ca_jan = self._analysis(JAN)
        ca_feb = self._analysis(FEB, center=center_b)
        ca_q1 = self._analysis(Q1, center=center_c)
        q1_closing = self._closing(Q1)
        feb_closing = self._closing(FEB)
        self.assertFalse((ca_jan | ca_feb | ca_q1).closing_run_id, "precondition: no closing linked yet")
        # ca_feb is already linked by the user: the helper must not touch it
        ca_feb.closing_run_id = feb_closing
        (ca_jan | ca_feb | ca_q1)._cmc_link_closing_runs()
        self.assertFalse(ca_jan.closing_run_id)  # Q1 only covers January: not a candidate (AD-130)
        self.assertEqual(ca_feb.closing_run_id, feb_closing)
        self.assertEqual(ca_q1.closing_run_id, q1_closing)
        # two January closings: an unlinked January analysis has two candidates
        self._closing(JAN)
        self._closing(JAN)
        ca_jan2 = self._analysis(JAN, center=self._center("RN L1 FD", self.company))
        ca_jan2.closing_run_id = False
        ca_jan2._cmc_link_closing_runs()
        self.assertFalse(ca_jan2.closing_run_id)

    # ------------------------------------------------------------------ RN-003 unclassified cost

    def test_rn003_unclassified_cost_joins_fixed_pool(self):
        """RN-003 ronin L1, 17/12/2026: fixed 1.000 + unclassified 500 + variable 300 -> CF 1.500, CV 300,
        as in full costing. Practical 200 h, actual 100 h: coefficient 1.500/200 + 300/100 = 10,50 €/h
        (today CF 1.000, CV 800 -> 13,00); unused 1.500 x 100/200 = 750,00 (today 500,00)."""
        center = self._center("RN003 F", self.company)
        self._cost(center, 1000.0, "fixed")
        unclassified = self._cost(center, 500.0, False)
        self._cost(center, 300.0, "variable")
        self.assertFalse(unclassified.cmc_behavior, "precondition: the line stays unclassified")
        ca = self._analysis(JAN, center=center, capacity_practical=200.0, capacity_actual=100.0, closing_run_id=False)
        # AD-130: read through the stored figures (the private _cost_pools gives way to the shared helper)
        self.assertAlmostEqual(ca.fixed_cost, 1500.0, places=2)
        self.assertAlmostEqual(ca.total_cost, 1800.0, places=2)
        self.assertAlmostEqual(ca.coefficient_practical, 10.5, places=4)
        self.assertAlmostEqual(ca.unused_capacity_cost, 750.0, places=2)

    def test_rn003_semi_variable_cost_joins_fixed_pool(self):
        """RN-003 / AD-129 (L2): fixed 1.000 + semi-variable 400 + variable 300 -> CF 1.400, CV 300: the
        semi-variable line has no split rule in this engine, so it is fixed in both engines (same CF)."""
        center = self._center("RN003 semi F", self.company)
        self._cost(center, 1000.0, "fixed")
        self._cost(center, 400.0, "semi_variable")
        self._cost(center, 300.0, "variable")
        ca = self._analysis(JAN, center=center, capacity_practical=200.0, capacity_actual=100.0, closing_run_id=False)
        self.assertAlmostEqual(ca.fixed_cost, 1400.0, places=2)
        self.assertAlmostEqual(ca.total_cost - ca.fixed_cost, 300.0, places=2)
        self.assertAlmostEqual(ca.coefficient_practical, 1400.0 / 200 + 3.0, places=4)
