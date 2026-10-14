"""C4 fix delivery (pre-course anomalies) - cmc_budget.

Sources: video-guide/cmc/corso/ADR_fix.md (F16, M04, M15, M33-M39, AD-124, AD-126, AD-127) and DISPATCH_fix.md §1
(K3, K4, K5, K10) / §3 C4; scheda cmc_budget "Dubbi" A-2..A-12.

CONTRACT (names fixed here for the C4 model-dev; the shared ones come from §1)
- F16: ``action_split_annual()`` keeps the ``version_type`` of the source (a forecast splits into forecasts), copies
  ``alert_threshold`` and ``seasonality_id`` to every child; UserError when the version is neither budget nor
  forecast, and UserError when it was already split (an annual child of it exists). A rolling forecast copied from
  the version (also ``parent_id`` = version) is NOT a split and does not block it.
- M15: ``_cmc_budget_add(vals, total, seasonality=None, weights=None)``: ``weights`` = ``{month (first day): float}``
  (e.g. the planned volumes of a SOURCE version, ABB) shapes variable cost and revenue lines when no seasonality is
  given; fixed lines stay flat (1/12). The ABB caller (cmc_abb) passes the source volumes: not in this lane.
- M33 / K3: BvA (``cmc.budget.bva``) and ``_cmc_rolling_forecast`` read the actual cost of a center on ANY plan
  column (like ``_cmc_cost_groups``) and only inside the cost base ``_cmc_cost_base_domain()`` (a positive
  unclassified line is revenue, not a cost reduction).
- M34 / K5: ``cmc.budget.variance.line.practical_qty`` = ``prorate(capacity_practical, analysis span, run period,
  "months")`` of the MOST SPECIFIC analysis (shortest span covering the run) of center x driver, never a sum.
- M35: ``cmc.budget.line.figure`` < 0 -> ValidationError; the inverse of ``amount`` keeps the sign (a cost line
  written with a positive ``amount`` is refused, not silently flipped).
- M36: a closing with ``allocation_basis = "dual_rate"`` and ``method`` step_down / reciprocal -> UserError
  (ValidationError accepted) instead of a silent fallback to the actual basis.
- M37: ``cmc.budget.variance.run``: one result line per center x element x DRIVER of the budget; the actual cost of
  the element is not duplicated across the driver lines (sum of ``actual_amount`` = actual cost).
- M38: centers of the company with actual cost in the period and no budget line get a line (budget 0, spending =
  actual).
- M39: a revenue plan line with a center is compared with the posted revenue of that analytic account
  (``account.move.line._cmc_revenue_by_analytic``): one BvA row (version, month, revenue, center); the revenue left
  on the center-less row is the rest, so the revenue actual of the month is never counted twice.
- M04 / K10: the GPK variable charge reads only the ``cmc.center.service`` valid in the closing period
  (``_cmc_period_domain``).
- AD-126 / K4: ``_cmc_semi_variable_context`` is removed; the rolling forecast splits with
  ``cmc.cost.function._cmc_split_semi_variable`` (see test_budget_forecast_split.py, step rule changed on purpose).
"""

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from .common import Y, CmcBudgetCase, CmcBudgetCommon, d

MARCH = {"date_from": d(3), "date_to": d(3, 31)}


@tagged("post_install", "-at_install")
class TestFixCourseC4Budget(CmcBudgetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="bud_c4_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        cls.Run = cls.env["cmc.budget.variance.run"]
        # a root plan whose column is not account_id: the center of M33 lives there
        cls.alt_plan = cls.env["account.analytic.plan"].create({"name": "BUD C4 alt plan"})
        cls.alt_col = cls.alt_plan._column_name()

    # ---- helpers ------------------------------------------------------------------------------------

    def _alt_center(self, name):
        return self.AA.create({"name": name, "plan_id": self.alt_plan.id, "cmc_center_type": "final", "company_id": self.company.id})

    def _alt_cost(self, center, amount, day, element=None):
        return self.AL.create({
            "name": "BUD alt actual", self.alt_col: center.id, "amount": -amount, "date": day,
            "cmc_cost_element_id": (element or self.rent).id, "cmc_behavior": "fixed",
        })

    def _variance(self, version, **vals):
        run = self.Run.with_user(self.manager).create({"name": "BUD C4 variance", "version_id": version.id, **MARCH, **vals})
        run.action_compute()
        return run.sudo()

    def _bva(self, version, **domain):
        self.env.flush_all()
        return self.env["cmc.budget.bva"].search(
            [("version_id", "=", version.id)] + [(name, "=", value) for name, value in domain.items()]
        )

    def _multi_year(self, version_type="budget"):
        version = self._version(name=f"BUD C4 {version_type} 2033-34", date_to=d(12, 31, year=Y + 1), version_type=version_type)
        for year in (Y, Y + 1):
            self.Line.create({"version_id": version.id, "center_id": self._center(f"BUD C4 sp {version_type} {year}").id,
                              "element_id": self.rent.id, "date": d(3, year=year), "figure": 100.0})
        return version

    # ---- F16: split of annual values ------------------------------------------------------------------

    def test_f16_split_of_forecast_stays_forecast(self):
        # F16: a forecast split into annual versions gives forecasts, not budgets
        children = self._multi_year("forecast").with_user(self.user).action_split_annual()
        self.assertEqual(len(children), 2)
        self.assertEqual(set(children.mapped("version_type")), {"forecast"})

    def test_f16_split_copies_threshold_and_seasonality(self):
        # F16: the annual children keep the alert threshold and the default seasonality of the source
        seasonality = self.env["cmc.budget.seasonality"].create({
            "name": "BUD C4 season", "company_id": self.company.id,
            "line_ids": [Command.create({"month": month, "weight": 1.0}) for month in range(1, 13)],
        })
        version = self._multi_year()
        version.write({"alert_threshold": 25.0, "seasonality_id": seasonality.id})
        children = version.with_user(self.user).action_split_annual()
        self.assertRecordValues(children, [{"alert_threshold": 25.0, "seasonality_id": seasonality.id}] * 2)

    def test_f16_second_split_refused(self):
        # F16: a double click must not create duplicate annual versions
        version = self._multi_year()
        version.with_user(self.user).action_split_annual()
        with self.assertRaises(UserError):
            version.with_user(self.user).action_split_annual()
        self.assertEqual(self.Version.search_count([("parent_id", "=", version.id)]), 2)

    def test_f16_rolling_forecast_does_not_block_split(self):
        # F16: a rolling forecast copied from the version is not an annual split
        version = self._multi_year()
        version.with_user(self.manager)._cmc_rolling_forecast(d(1, 31))
        children = version.with_user(self.user).action_split_annual()
        self.assertEqual(len(children), 2)

    def test_f16_split_refused_on_standard_version(self):
        # F16: splitting annual values is a budget / forecast feature only
        version = self.Version.create({
            "name": "BUD C4 std", "version_type": "standard", "company_id": self.company.id,
            "date_from": d(1), "date_to": d(12, 31, year=Y + 1),
        })
        with self.assertRaises(UserError):
            version.with_user(self.user).action_split_annual()

    # ---- M15: variable lines phased on source volumes -------------------------------------------------

    def test_m15_variable_line_follows_source_volumes(self):
        # M15: the variable cost follows the planned volumes of the source (Jan 3 : Jul 1), not a flat 1/12
        center = self._center("BUD C4 m15")
        version = self._version(name="BUD C4 m15")
        lines = version.with_user(self.user)._cmc_budget_add(
            {"center_id": center.id, "element_id": self.energy.id, "behavior": "variable", "driver_id": self.mh.id},
            1200.0, weights={d(1): 3.0, d(7): 1.0},
        )
        self.assertEqual({line.date: line.figure for line in lines if line.figure}, {d(1): 900.0, d(7): 300.0})
        self.assertAlmostEqual(sum(lines.mapped("figure")), 1200.0)

    def test_m15_fixed_line_stays_flat_with_volumes(self):
        # M15: a fixed cost is a cost of time, 1/12 per month whatever the volumes
        center = self._center("BUD C4 m15 fixed")
        version = self._version(name="BUD C4 m15 fixed")
        lines = version.with_user(self.user)._cmc_budget_add(
            {"center_id": center.id, "element_id": self.rent.id, "behavior": "fixed"}, 1200.0, weights={d(1): 3.0, d(7): 1.0},
        )
        self.assertEqual(set(lines.mapped("figure")), {100.0})

    # ---- M33 / K3: plan-aware actuals and cost base ---------------------------------------------------

    def test_m33_bva_reads_center_on_secondary_plan(self):
        # M33: a center on a secondary plan has its actual in the BvA (it was 0: only account_id was joined)
        center = self._alt_center("BUD C4 alt bva")
        version = self._version(name="BUD C4 m33 bva")
        self._line(version, center, 3, 1000.0)
        self._alt_cost(center, 900.0, d(3, 10))
        self._approve(version)
        self.assertRecordValues(self._bva(version, center_id=center.id, kind="cost"), [{"plan_amount": 1000.0, "actual_amount": 900.0}])

    def test_m33_bva_excludes_positive_unclassified_line(self):
        # M33 / AD-124: a positive line without behavior is revenue, it does not lower the actual cost
        center = self._center("BUD C4 base bva")
        version = self._version(name="BUD C4 base bva")
        self._line(version, center, 3, 1000.0)
        self._cost(center, 900.0, d(3, 10))
        self.AL.create({"name": "BUD C4 invoice-like", "account_id": center.id, "amount": 300.0, "date": d(3, 12)})
        self._approve(version)
        self.assertRecordValues(self._bva(version, center_id=center.id, kind="cost"), [{"actual_amount": 900.0}])

    def test_m33_rolling_forecast_reads_center_on_secondary_plan(self):
        # M33: the actual month of a rolling forecast carries the cost of a center on a secondary plan
        center = self._alt_center("BUD C4 alt fc")
        version = self._version(name="BUD C4 m33 fc")
        self._line(version, center, 1, 1000.0)
        self._alt_cost(center, 700.0, d(1, 10))
        forecast = version.with_user(self.manager)._cmc_rolling_forecast(d(1, 31)).sudo()
        january = forecast.budget_line_ids.filtered(lambda line: line.center_id == center and line.date == d(1))
        self.assertAlmostEqual(sum(january.mapped("figure")), 700.0)

    def test_m33_rolling_forecast_uses_cost_base(self):
        # M33 / AD-124: the forecast actual is the cost base: a positive unclassified line is not a negative cost
        center = self._center("BUD C4 base fc")
        version = self._version(name="BUD C4 base fc")
        self._line(version, center, 1, 1000.0)
        self._cost(center, 500.0, d(1, 10))
        self.AL.create({"name": "BUD C4 invoice-like", "account_id": center.id, "amount": 200.0, "date": d(1, 12)})
        forecast = version.with_user(self.manager)._cmc_rolling_forecast(d(1, 31)).sudo()
        january = forecast.budget_line_ids.filtered(lambda line: line.center_id == center and line.date == d(1))
        self.assertAlmostEqual(sum(january.mapped("figure")), 500.0)

    def test_ad126_semi_variable_context_removed(self):
        # AD-126 / K4: one split rule for the suite; the private budget copy is gone (refactor guard)
        self.assertFalse(hasattr(self.Version, "_cmc_semi_variable_context"))

    # ---- M34 / K5: capacity pro-rata ------------------------------------------------------------------

    def _capacity_case(self, name):
        center = self._center(name)
        version = self._version(name=name)
        self._line(version, center, 3, 3000.0, element=self.rent, driver_id=self.mh.id)
        self._qty(self.mh, center, 3, 1000.0, version=version)
        self._qty(self.mh, center, 3, 900.0)
        self._approve(version)
        return center, version

    def _capacity(self, center, date_from, date_to, practical):
        return self.env["cmc.capacity.analysis"].create({
            "center_id": center.id, "driver_id": self.mh.id, "company_id": self.company.id,
            "date_from": date_from, "date_to": date_to, "capacity_practical": practical,
        })

    def test_m34_annual_capacity_on_monthly_run(self):
        # M34 / AD-127: a yearly analysis (14,400) read by a March run is 1,200 (months 1/12): rate 3,000 / 1,200
        center, version = self._capacity_case("BUD C4 cap year")
        self._capacity(center, d(1), d(12, 31), 14400.0)
        line = self._variance(version).line_ids.filtered(lambda line: line.center_id == center)
        self.assertRecordValues(line, [{"practical_qty": 1200.0, "capacity_rate": 2.5}])

    def test_m34_overlapping_analyses_not_summed(self):
        # M34: with a yearly and a quarterly analysis the most specific one (Q1, 3,300 -> 1,100) is used, no sum
        center, version = self._capacity_case("BUD C4 cap overlap")
        self._capacity(center, d(1), d(12, 31), 14400.0)
        self._capacity(center, d(1), d(3, 31), 3300.0)
        line = self._variance(version).line_ids.filtered(lambda line: line.center_id == center)
        self.assertAlmostEqual(line.practical_qty, 1100.0)

    # ---- M35: positive figure -------------------------------------------------------------------------

    def test_m35_negative_figure_refused(self):
        # M35: the Value is always positive (a negative one would flip the sign of the line)
        center = self._center("BUD C4 m35")
        version = self._version(name="BUD C4 m35")
        with self.assertRaises(ValidationError):
            self.Line.with_user(self.user).create({
                "version_id": version.id, "center_id": center.id, "element_id": self.rent.id, "date": d(3), "figure": -100.0,
            })

    def test_m35_inverse_keeps_the_sign(self):
        # M35: a cost line written with a positive natural amount is refused, not silently turned into a cost
        center = self._center("BUD C4 m35 inv")
        line = self._line(self._version(name="BUD C4 m35 inv"), center, 3, 100.0).with_user(self.user)
        line.amount = -250.0
        self.assertAlmostEqual(line.figure, 250.0)
        with self.assertRaises(ValidationError):
            line.amount = 250.0
            line.flush_recordset()

    def test_m35_annual_wizard_negative_refused(self):
        # M35: the annual wizard does not accept a negative annual figure either
        center = self._center("BUD C4 m35 wiz")
        version = self._version(name="BUD C4 m35 wiz")
        wizard = self.env["cmc.budget.annual.wizard"].with_user(self.user).create({
            "version_id": version.id, "center_id": center.id, "element_id": self.rent.id, "amount": -1200.0,
        })
        with self.assertRaises(ValidationError):
            wizard.action_apply()
        self.assertFalse(version.budget_line_ids)

    # ---- M37 / M38: variance lines --------------------------------------------------------------------

    def test_m37_one_line_per_driver(self):
        # M37: rent pooled on machine hours (6,000) and labour hours (4,000): two lines, each with its own rate,
        # never "the first driver found"; the actual of the element is not counted twice
        center = self._center("BUD C4 m37")
        version = self._version(name="BUD C4 m37")
        self._line(version, center, 3, 6000.0, element=self.rent, driver_id=self.mh.id)
        self._line(version, center, 3, 4000.0, element=self.rent, driver_id=self.lh.id)
        self._qty(self.mh, center, 3, 1000.0, version=version)
        self._qty(self.lh, center, 3, 500.0, version=version)
        self._qty(self.mh, center, 3, 1000.0)
        self._qty(self.lh, center, 3, 500.0)
        self._cost(center, 10000.0, d(3, 10), element=self.rent)
        self._approve(version)
        lines = self._variance(version).line_ids.filtered(lambda line: line.center_id == center)
        self.assertEqual({line.driver_id: line.budget_fixed for line in lines}, {self.mh: -6000.0, self.lh: -4000.0})
        self.assertAlmostEqual(sum(lines.mapped("actual_amount")), -10000.0)

    def test_m38_actual_only_center_included(self):
        # M38: a cost on a center without budget lines appears (budget 0, spending = actual), as in the BvA
        planned = self._center("BUD C4 m38 planned")
        orphan = self._center("BUD C4 m38 orphan")
        version = self._version(name="BUD C4 m38")
        self._line(version, planned, 3, 1000.0)
        self._cost(orphan, 700.0, d(3, 10))
        self._approve(version)
        line = self._variance(version).line_ids.filtered(lambda line: line.center_id == orphan)
        self.assertRecordValues(line, [{
            "element_id": self.rent.id, "budget_fixed": 0.0, "budget_variable": 0.0, "flexible_amount": 0.0,
            "actual_amount": -700.0, "spending_variance": -700.0,
        }])

    # ---- M36 / M04: GPK closing -----------------------------------------------------------------------

    def _gpk_case(self, name, code):
        maint = self.env["cmc.cost.driver"].create({"name": f"{name} hours", "code": code, "company_id": self.company.id})
        provider = self._center(f"{name} P", "auxiliary")
        r1, r2 = self._center(f"{name} R1"), self._center(f"{name} R2")
        version = self._version(name=name)
        self._line(version, provider, 3, 6000.0, element=self.rent, driver_id=maint.id)
        self._line(version, provider, 3, 4000.0, element=self.energy, behavior="variable", driver_id=maint.id)
        self._qty(maint, r1, 3, 300.0, version=version)
        self._qty(maint, r2, 3, 100.0, version=version)
        self._cost(provider, 7000.0, d(3, 10))
        self._approve(version)
        return maint, provider, r1, r2, version

    def _service(self, provider, receiver, driver, qty, **validity):
        return self.env["cmc.center.service"].create(
            {"provider_id": provider.id, "receiver_id": receiver.id, "driver_id": driver.id, "quantity": qty, **validity}
        )

    def test_m36_dual_rate_with_reciprocal_refused(self):
        # M36: the dual rate works on the direct method only; a reciprocal closing must not fall back in silence
        maint, provider, r1, _r2, version = self._gpk_case("BUD C4 m36", "BUDC4M36")
        self._service(provider, r1, maint, 400.0)
        run = self.env["cmc.closing.run"].with_user(self.manager).create({
            "name": "BUD C4 m36", "method": "reciprocal", **MARCH, "allocation_basis": "dual_rate", "gpk_version_id": version.id,
        })
        with self.assertRaises(UserError):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_m04_gpk_ignores_service_not_valid_in_period(self):
        # M04 / K10: a service that expired in 2032 gives no variable charge in March 2033:
        # R1 = 6,000 x 300/400 = 4,500 (no 10/h x 400), R2 = 1,500 + 10 x 100 = 2,500 -> distributed 7,000
        maint, provider, r1, r2, version = self._gpk_case("BUD C4 m04", "BUDC4M04")
        self._service(provider, r1, maint, 400.0, date_from=d(1, year=Y - 1), date_to=d(12, 31, year=Y - 1))
        self._service(provider, r2, maint, 100.0)
        run = self.env["cmc.closing.run"].with_user(self.manager).create({
            "name": "BUD C4 m04", "method": "direct", **MARCH, "allocation_basis": "dual_rate", "gpk_version_id": version.id,
        })
        run.action_compute()
        line = run.sudo().line_ids.filtered(lambda line: line.center_id == provider)
        self.assertAlmostEqual(line.cost_distributed, 7000.0)


@tagged("post_install", "-at_install")
class TestFixCourseC4BudgetRevenue(CmcBudgetCommon, AccountTestInvoicingCommon):
    """M39: a revenue plan line with a center meets the revenue posted on that analytic account."""

    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; budget and readers are CMC-gated
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cmc_budget_setup(company=cls.company_data["company"])
        cls.shop = cls._center("BUD C4 m39 shop")
        cls.version = cls._version(name="BUD C4 m39")
        cls._line(cls.version, cls.shop, 3, 10000.0, kind="revenue", behavior="variable")
        cls._line(cls.version, False, 3, 2000.0, kind="revenue", behavior="variable")
        cls._invoice(8000.0, {str(cls.shop.id): 100})
        cls._invoice(3000.0, None)
        cls.version.with_user(cls.manager).action_approve()

    @classmethod
    def _invoice(cls, amount, distribution):
        move = cls.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cls.partner_a.id, "invoice_date": d(3, 10), "date": d(3, 10),
            "journal_id": cls.company_data["default_journal_sale"].id,
            "invoice_line_ids": [Command.create({
                "name": "BUD C4 sale", "product_id": cls.product_a.id, "quantity": 1.0, "price_unit": amount,
                "account_id": cls.company_data["default_account_revenue"].id, "tax_ids": [Command.clear()],
                "analytic_distribution": distribution,
            })],
        })
        move.action_post()
        return move

    def _rows(self, **domain):
        self.env.flush_all()
        return self.env["cmc.budget.bva"].search(
            [("version_id", "=", self.version.id), ("date", "=", d(3))] + [(name, "=", value) for name, value in domain.items()]
        )

    def test_m39_revenue_with_center_has_its_actual(self):
        # M39: one row for the shop: plan 10,000 against the 8,000 posted on its analytic account
        self.assertRecordValues(self._rows(kind="revenue", center_id=self.shop.id), [{"plan_amount": 10000.0, "actual_amount": 8000.0}])

    def test_m39_revenue_not_counted_twice(self):
        # M39: the center-less row keeps the rest (3,000); the month total is the GL revenue (11,000)
        self.assertRecordValues(self._rows(kind="revenue", center_id=False), [{"plan_amount": 2000.0, "actual_amount": 3000.0}])
        self.assertAlmostEqual(sum(self._rows(kind="revenue").mapped("actual_amount")), 11000.0)

    def test_m39_revenue_is_no_cost_of_the_center(self):
        # M39 / AD-124: the analytic line of the invoice on the shop is revenue, not a negative cost
        self.assertFalse(self._rows(kind="cost", center_id=self.shop.id).filtered("actual_amount"))
