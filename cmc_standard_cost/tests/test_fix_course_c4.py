"""C4 fix delivery (pre-course anomalies) - cmc_standard_cost.

Sources: video-guide/cmc/corso/ADR_fix.md (F17, F18, M114-M121, AD-123, AD-126, AD-127) and DISPATCH_fix.md §1
(K1, K4, K5, K8) / §3 C4. Fixture: common.py (StdCase); the fixture budget is now APPROVED (M118).

CONTRACT (names fixed here for the C4 model-dev; the shared ones come from §1)
- F18: ``action_cmc_std_push_prices()`` on a version with ``std_push_date`` set -> UserError ("already pushed on
  <date>: create a new version"), with or without ``cmc_std_push_confirmed``; ``std_push_date`` is not overwritten.
- M115: the price of a sub-assembly card line follows the child card (``price`` = ``child_card_id.unit_cost``,
  depends), so ``amount`` re-sums to the parent ``unit_cost`` after a manual change of the child.
- M117: the actual labour of a work order is keyed by the CMC center of the analytic line on ANY plan column
  (plan-aware, same rule as the roll-up ``_cmc_std_centers``), not by ``account_id`` (root plan) only.
- M118: ``action_cmc_std_prefill_rates(budget_version)`` raises UserError unless ``budget_version`` is an
  APPROVED budget/forecast version (the wizard domain is not enough).
- M119 / K5: absorption share = ``prorate(x, version span, run period, "days")``: a run from 16 Jan to 15 Feb
  weighs 31 days / days of the year, not 2 months / 12.
- M120 / K4: indirect rows with ``cmc_behavior`` semi_variable OR missing go through
  ``cmc.cost.function._cmc_split_semi_variable`` (variable = v x actual Q of the driver on the center).
  ``cmc.standard.variance.run.compute_warning`` (Text, readonly, in ``_cmc_output_fields``, reset -> False)
  carries the K4 ``warning`` (rows without a function, treated as fixed, naming the center).
- M121 / K1: the dashboard card reads ``_cmc_dashboard_period_run``: the latest DONE run that intersects the period,
  else the latest one with ``scope = "out_of_period"``; the ``standard_cost.skipped`` alert only from a run with
  ``scope == "period"``.
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .common import P_FROM, Y, Y_FROM, Y_TO, StdCase


@tagged("post_install", "-at_install")
class TestFixCourseC4Standard(StdCase):
    # ---- F18: push once ---------------------------------------------------------------------------------

    def test_f18_second_push_refused(self):
        # F18: a second push would overwrite "Pushed on" and lose the first evidence: a new version is needed
        version = self._std_version()
        version.with_user(self.manager).with_context(cmc_std_push_confirmed=True).action_cmc_std_push_prices()
        first = version.std_push_date
        self.assertTrue(first, "precondition: pushed")
        with self.assertRaises(UserError):
            version.with_user(self.manager).with_context(cmc_std_push_confirmed=True).action_cmc_std_push_prices()
        self.assertEqual(version.std_push_date, first)

    def test_f18_preview_refused_after_push(self):
        # F18: the manager is told before the preview, not after confirming it
        version = self._std_version()
        version.with_user(self.manager).with_context(cmc_std_push_confirmed=True).action_cmc_std_push_prices()
        with self.assertRaises(UserError):
            version.with_user(self.manager).action_cmc_std_push_prices()

    # ---- M115: sub-assembly line follows the child card -------------------------------------------------

    def test_m115_subassembly_line_price_follows_child_card(self):
        # M115: after a manual change of F's card, the F line of G is priced at the new F unit cost (34), and the
        # Amount column re-sums to G's unit cost (40), as the element totals already do
        version = self._std_version(approve=False)
        line_a = self._card(version, self.f).line_ids.filtered(lambda line: line.product_id == self.a)
        line_a.with_user(self.user).price = 5.0
        card_f, card_g = self._card(version, self.f), self._card(version, self.g)
        self.assertAlmostEqual(card_f.unit_cost, 34.0, msg="precondition: F = 2 x 5 + 3 x 2 + 10 + 8")
        f_line = card_g.line_ids.filtered(lambda line: line.child_card_id == card_f)
        self.assertRecordValues(f_line, [{"price": 34.0, "amount": 34.0}])
        self.assertAlmostEqual(sum(card_g.line_ids.mapped("amount")), card_g.unit_cost)
        self.assertAlmostEqual(card_g.unit_cost, 40.0)

    # ---- M117: labour actual plan-aware -----------------------------------------------------------------

    def test_m117_labour_actual_on_secondary_plan_center(self):
        # M117: a work center whose CMC center is on a secondary plan: standard and actual labour meet on the
        # same center row (before: actual keyed by account_id = root plan -> two rows, all in variance)
        alt_plan = self.env["account.analytic.plan"].create({"name": "STD C4 alt plan"})
        center_q = self.AA.create({"name": "STD Q alt", "plan_id": alt_plan.id, "cmc_center_type": "final", "company_id": self.company.id})
        wc_q = self._workcenter("STD WCQ", center_q, 25.0)
        product = self._product("STD P alt")
        bom = self._bom(product, [(self.a, 1)], [(wc_q, 60.0)])
        version = self._std_version(approve=False, products=self.env["product.product"])
        self.env["cmc.standard.rate"].create({
            "version_id": version.id, "center_id": center_q.id, "rate_kind": "labour", "driver_id": self.hours.id,
            "capacity_basis": "manual", "fixed_rate": 0.0, "variable_rate": 20.0,
        })
        version.action_cmc_std_rollup(product)
        version.with_user(self.manager).action_approve()
        # why the MO on Z: cmc_mrp wants the MO center on the root plan; only the work center hours sit on Q (alt plan)
        mo = self._done_mo(product, bom, 1.0, duration=60.0)
        wc_lines = mo.workorder_ids.wc_analytic_account_line_ids
        self.assertEqual(wc_lines[alt_plan._column_name()], center_q, "precondition: the hours sit on the alt plan column")
        run = self._run(version)
        self.assertRecordValues(self._vline(run, mo, "labour"), [{
            "center_id": center_q.id, "std_qty": 1.0, "actual_qty": 1.0, "std_amount": -20.0, "actual_amount": -25.0,
        }])

    # ---- M118: approved budget only ---------------------------------------------------------------------

    def test_m118_prefill_from_draft_budget_refused(self):
        # M118: the method itself checks the budget is approved (the wizard domain alone can be bypassed)
        draft = self.Version.create(
            {"name": "STD draft budget", "version_type": "budget", "company_id": self.company.id, "date_from": Y_FROM, "date_to": Y_TO}
        )
        self._budget_line(self.z, self.rent, "fixed", 1200, version=draft)
        version = self.Version.with_user(self.user).create(
            {"name": "STD M118", "version_type": "standard", "company_id": self.company.id, "date_from": Y_FROM, "date_to": Y_TO}
        )
        with self.assertRaises(UserError):
            version.action_cmc_std_prefill_rates(draft)
        self.assertFalse(version.std_rate_ids)

    def test_m118_prefill_from_approved_budget_allowed(self):
        # M118: the Utente prefills from the approved budget as before
        version = self.Version.with_user(self.user).create(
            {"name": "STD M118 ok", "version_type": "standard", "company_id": self.company.id, "date_from": Y_FROM, "date_to": Y_TO}
        )
        version.action_cmc_std_prefill_rates(self.budget.with_user(self.user))
        self.assertTrue(version.std_rate_ids)

    # ---- M119 / K5: absorption pro-rata by days ---------------------------------------------------------

    def test_m119_absorption_share_by_days(self):
        # M119 / AD-127: a run 16 Jan - 15 Feb is 31 days of the year, not two whole months (2/12)
        run = self._run(self._std_version(), date_from=date(Y, 1, 16), date_to=date(Y, 2, 15))
        share = 31.0 / ((Y_TO - Y_FROM).days + 1)
        line = run.absorption_ids.filtered(lambda absorption: absorption.center_id == self.z)
        self.assertAlmostEqual(line.budget_fixed, -1200.0 * share, places=2)
        self.assertAlmostEqual(line.capacity_qty, 120.0 * share, places=4)

    def test_m119_whole_month_by_days_too(self):
        # M119 / AD-127 ("assorbimento -> giorni"): a whole month weighs its days of the year, not a flat 1/12
        run = self._run(self._std_version())
        days = (P_FROM.replace(month=P_FROM.month % 12 + 1, year=Y + (P_FROM.month == 12)) - P_FROM).days
        share = days / ((Y_TO - Y_FROM).days + 1)
        line = run.absorption_ids.filtered(lambda absorption: absorption.center_id == self.z)
        self.assertAlmostEqual(line.budget_fixed, -1200.0 * share, places=2)

    # ---- M120 / K4: semi-variable and missing behavior --------------------------------------------------

    def _z_quantity(self):
        facts = self.env["cmc.measure.quantity"].search([
            ("version_id", "=", False), ("center_id", "=", self.z.id), ("driver_id", "=", self.hours.id), ("date", "=", P_FROM),
        ])
        return sum(facts.mapped("quantity"))

    def test_m120_semi_variable_indirect_split_with_function(self):
        # M120 / AD-126: a semi-variable overhead of Z (100) with function v = 2 on hours: variable = 2 x Q, fixed = rest
        self.env["cmc.cost.function"].create({
            "name": "STD fn Z", "company_id": self.company.id, "center_id": self.z.id, "driver_id": self.hours.id,
            "behavior": "semi_variable", "fixed_amount": 0.0, "variable_rate": 2.0,
        })
        self.env["cmc.measure.quantity"].create({
            "driver_id": self.hours.id, "center_id": self.z.id, "date": P_FROM, "quantity": 10.0, "company_id": self.company.id,
        })
        self._indirect(self.z, 100, "semi_variable")
        variable = 2.0 * self._z_quantity()
        run = self._run(self._std_version())
        line = run.absorption_ids.filtered(lambda absorption: absorption.center_id == self.z)
        self.assertAlmostEqual(line.actual_variable, -40.0 - variable)
        self.assertAlmostEqual(line.actual_fixed, -105.0 - (100.0 - variable))
        self.assertFalse(run.compute_warning)

    def test_m120_missing_behavior_without_function_warns(self):
        # M120 / AD-126: an unclassified overhead without cost function stays fixed, and the user is told so
        self._indirect(self.z, 50, False)
        run = self._run(self._std_version(), user=self.user)
        line = run.absorption_ids.filtered(lambda absorption: absorption.center_id == self.z)
        self.assertAlmostEqual(line.actual_fixed, -155.0)
        self.assertAlmostEqual(line.actual_variable, -40.0)
        self.assertTrue(run.compute_warning, "a cost treated as fixed by default must be told to the user")
        self.assertIn(self.z.name, run.compute_warning)

    def test_m120_warning_cleared_on_reset(self):
        # M120 / AD-125: the warning is an output of the run
        self._indirect(self.z, 50, "semi_variable")
        run = self._run(self._std_version())
        self.assertTrue(run.compute_warning)
        run.action_reset_to_draft()
        self.assertFalse(run.compute_warning)

    def test_m120_classified_overhead_no_warning(self):
        # M120: fixed / variable rows never raise the semi-variable warning
        self.assertFalse(self._run(self._std_version()).compute_warning)


@tagged("post_install", "-at_install")
class TestFixCourseC4StandardDashboard(TransactionCase):
    """M121 / K1: the standard variance card follows the selected period (same fixture style as test_dashboard)."""

    # why: the running period is capped at today; a fixed clock keeps the 2026 fixtures full-calendar
    freeze_time = _freeze_time("2026-12-31 12:00:00")
    PERIOD = {"kind": "year", "ref": "2026-06-15"}
    CARD = "standard_cost.variance"
    ALERT = "standard_cost.skipped"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "CMC C4 Dash Standard"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="cmc_c4_dash_std_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        cls.version = cls.env["cmc.plan.version"].create({
            "name": "C4 DASH STD", "version_type": "standard", "company_id": cls.company.id,
            "date_from": date(2025, 1, 1), "date_to": date(2027, 12, 31),
        })
        cls.version.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})

    def _make_run(self, date_from, date_to, **outputs):
        run = self.env["cmc.standard.variance.run"].create({
            "name": "C4 VAR %s" % date_to, "company_id": self.company.id, "version_id": self.version.id,
            "date_from": date_from, "date_to": date_to,
        })
        run.with_context(cmc_run_state=CMC_RUN_STATE).write({**outputs, "state": "done"})
        return run

    def _data(self):
        return self.env["cmc.cockpit"].with_user(self.user).with_context(allowed_company_ids=[self.company.id]).get_dashboard_data(self.PERIOD)

    @staticmethod
    def _item(items, key):
        return next((item for item in items if item["key"] == key), None)

    def test_m121_card_prefers_run_of_the_period(self):
        # M121 / AD-123: a newer run of 2027 does not hide the 2026 run when 2026 is selected
        self._make_run(date(2026, 7, 1), date(2026, 12, 31), variance_total=-10.0)
        self._make_run(date(2027, 1, 1), date(2027, 3, 31), variance_total=-99.0)
        card = self._item(self._data()["cards"], self.CARD)
        self.assertEqual(card["scope"], "period")
        self.assertEqual((card["run_date_from"], card["run_date_to"]), ("2026-07-01", "2026-12-31"))
        raws = [figure["raw"] for figure in card["figures"]]
        self.assertIn(-10.0, raws)

    def test_m121_out_of_period_run_raises_no_alert(self):
        # M121 / AD-123: only a run outside the period -> card marked out of period, its skipped MOs no alert
        self._make_run(date(2027, 1, 1), date(2027, 3, 31), variance_total=-99.0, skipped_count=3)
        data = self._data()
        self.assertEqual(self._item(data["cards"], self.CARD)["scope"], "out_of_period")
        self.assertIsNone(self._item(data["alerts"], self.ALERT))

    def test_m121_alert_reads_the_period_run(self):
        # M121 / AD-123: the alert follows the run of the period (0 skipped), not the newest one (5 skipped)
        self._make_run(date(2026, 7, 1), date(2026, 12, 31), skipped_count=0)
        self._make_run(date(2027, 1, 1), date(2027, 3, 31), skipped_count=5)
        self.assertIsNone(self._item(self._data()["alerts"], self.ALERT))
