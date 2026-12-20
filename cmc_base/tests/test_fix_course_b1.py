"""Fix pre-course, lane B1 - cmc_base dashboard and run lifecycle (DISPATCH_fix.md section 3 "B1").

CONTRACT (DISPATCH_fix.md section 1, K1/K2/K10; ADR_fix.md AD-123, AD-125)
- K1 ``cmc.cockpit._cmc_dashboard_period_run(period, Model, fields, date_fields=("date_from", "date_to"),
  domain=None) -> dict | None``: last DONE run of the company that intersects the period (``<to> desc, id desc``),
  else the last one overall; the row carries ``"scope"`` in ``period`` / ``out_of_period`` / ``unlinked``;
  ``kind == "all"`` -> ``period``; at most 2 ``search_read(limit=1)``, memoized per period.
- ``_cmc_dashboard_card(..., scope=None)``: the card carries ``"scope"`` (None when empty); ``in_period`` =
  ``scope != "out_of_period"``; subtitles "Outside the selected period" / "Not tied to the period".
- F02 ``_cmc_dashboard_run_status``: reference = end of the last closed month when the period contains today.
- F01: residual figure and "Residual costs not allocated" alert ignore closing lines of final centers.
- F03: ``cmc.run.mixin.unlink()`` refuses a computed record ("Reset it to draft before deleting it").
- F15: the "Budget & Scenarios" tab is open to ``group_cmc_responsible``.
- M02: the Cost Centers action lists period centers too.
- M03: an allocation needs an amount > 0 and targets other than its common center.
- M06: Recompute of a capacity analysis refreshes total cost and level coefficients too.
- M09: invested capital = average over the months of the period; a missing month raises a warning
  (``capital_warning`` key of ``_cmc_responsibility_summary`` and field of the summary line).
- M10: the denominator of the allocated share is the indirect cost of the cost base (a revenue line is out).
- M16: ``cmc.run.mixin._cmc_not_computed_message()`` feeds ``_cmc_record_usage``; the plan version says
  "is not approved" (override of lane B2: red until B2 is merged).
- T08: the labels of ``_selection_cost_object`` are lazy translated (``_lt``); "Product Template".
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval
from odoo.tools.translate import LazyGettext

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .test_dashboard_contract import ALL, YEAR, DashboardCase, by_key


def _plan(env):
    return env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
        lambda p: p._column_name() == "account_id"
    )[:1]


# ======================================================================================================== K1


@tagged("post_install", "-at_install")
class TestFixB1PeriodRun(DashboardCase):
    """K1 / AD-123: one rule picks the run of the period for every dashboard card (clock 2026-12-31)."""

    def _done_allocation(self, day, amount=100.0):
        target = self._center(f"K1 target {day}", self.company)
        driver = self.env["cmc.cost.driver"].create(
            {"name": f"K1 driver {day}", "code": f"K1D{day:%Y%m%d}", "company_id": self.company.id}
        )
        alloc = self.env["cmc.allocation"].create({
            "name": f"K1 alloc {day}", "company_id": self.company.id, "source_account_id": self.center.id,
            "driver_id": driver.id, "amount": amount, "date": day,
            "line_ids": [(0, 0, {"target_account_id": target.id, "quantity": 1.0})],
        })
        alloc.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        return alloc

    def _period_run(self, period, model="cmc.closing.run", fields=("name",), **kw):
        cockpit = self._cockpit()
        return cockpit._cmc_dashboard_period_run(period, cockpit.env[model], list(fields), **kw)

    def test_k1_run_in_period_wins_over_newer_out_of_period(self):
        # K1: a run of the period beats a later one (higher id, later date_to) outside the period
        in_period = self._closing(date(2026, 6, 1), date(2026, 6, 30))
        self._closing(date(2027, 3, 1), date(2027, 3, 31))
        row = self._period_run(self._period(YEAR))
        self.assertEqual(row["id"], in_period.id)
        self.assertEqual(row["scope"], "period")
        card = by_key(self._dash()["cards"], "base.closing")
        self.assertEqual(card["run_date_to"], "2026-06-30")
        self.assertEqual(card["scope"], "period")
        self.assertTrue(card["in_period"])

    def test_k1_only_out_of_period_run_is_shown_muted_without_alerts(self):
        # K1: no run in the period -> the latest one, scope out_of_period; alerts only on the run of the period
        self._closing(date(2025, 12, 1), date(2025, 12, 31), residual=(25.0,))
        row = self._period_run(self._period(YEAR))
        self.assertEqual(row["scope"], "out_of_period")
        data = self._dash()
        card = by_key(data["cards"], "base.closing")
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])
        self.assertEqual(card["run_date_to"], "2025-12-31")
        self.assertIn("Outside the selected period", card["subtitle"])
        self.assertIsNone(by_key(data["alerts"], "base.residual"))

    def test_k1_no_run_returns_none_and_empty_card_has_no_scope(self):
        # K1: None when no computed run exists; the empty card carries scope None
        self._closing(date(2026, 6, 1), date(2026, 6, 30), done=False)
        self.assertIsNone(self._period_run(self._period(YEAR)))
        card = by_key(self._dash()["cards"], "base.closing")
        self.assertEqual(card["status"], "empty")
        self.assertIsNone(card["scope"])

    def test_k1_undated_artefact_is_unlinked(self):
        # K1: date_fields=None -> "unlinked", the last done record by id
        self._closing(date(2026, 6, 1), date(2026, 6, 30))
        last = self._closing(date(2020, 1, 1), date(2020, 1, 31))
        row = self._period_run(self._period(YEAR), date_fields=None)
        self.assertEqual(row["id"], last.id)
        self.assertEqual(row["scope"], "unlinked")

    def test_k1_kind_all_is_always_period(self):
        # K1: with the "all" period every run is in the period
        self._closing(date(2020, 1, 1), date(2020, 1, 31))
        self.assertEqual(self._period_run(self._period(ALL))["scope"], "period")

    def test_k1_single_date_field(self):
        # K1: (date,) form on a run dated by a single field (allocation): the dated run of the period wins
        in_period = self._done_allocation(date(2026, 6, 15))
        self._done_allocation(date(2027, 2, 15))
        row = self._period_run(self._period(YEAR), model="cmc.allocation", date_fields=("date",))
        self.assertEqual(row["id"], in_period.id)
        self.assertEqual(row["scope"], "period")

    def test_k1_extra_domain_and_company(self):
        # K1: the extra domain narrows the choice; another company's run is never picked
        self._closing(date(2026, 6, 1), date(2026, 6, 30))
        self._closing(date(2026, 9, 1), date(2026, 9, 30), company=self.company_b)
        row = self._period_run(self._period(YEAR), domain=[("date_to", "<", "2026-06-01")])
        self.assertIsNone(row)
        row = self._period_run(self._period(YEAR))
        self.assertEqual(row["date_to"], date(2026, 6, 30))

    def test_k1_memoized_per_period(self):
        # K1 cardinality: the same call on the same period costs no query the second time
        self._closing(date(2026, 6, 1), date(2026, 6, 30))
        period = self._period(YEAR)
        first = self._period_run(period)
        with self.assertQueryCount(0):
            second = self._period_run(period)
        self.assertEqual(first["id"], second["id"])

    def test_k1_query_budget(self):
        # K1 cardinality: 1 search_read with a run in the period, at most 2 without
        self._closing(date(2026, 6, 1), date(2026, 6, 30))
        self._period_run(self._period(YEAR))  # warm-up: ACL and rule caches
        self.env.flush_all()
        with self.assertQueryCount(1):
            self._period_run(self._period(YEAR))
        with self.assertQueryCount(2):
            self.assertEqual(self._period_run(self._period({"kind": "year", "ref": "2024-06-15"}))["scope"], "out_of_period")

    def test_k1_card_scope_kwarg(self):
        # K1: the card builder exposes scope; in_period = scope != out_of_period; subtitles per scope
        cockpit, period = self._cockpit(), self._period(YEAR)
        run = {"name": "K1 artefact", "date_from": False, "date_to": False}
        args = ("k1.test", "recording", 1, "K1", run, period, [], "cmc_base.action_cmc_closing_run")
        unlinked = cockpit._cmc_dashboard_card(*args, scope="unlinked")
        self.assertEqual(unlinked["scope"], "unlinked")
        self.assertTrue(unlinked["in_period"])
        self.assertIn("Not tied to the period", unlinked["subtitle"])
        out = cockpit._cmc_dashboard_card(*args[:4], {"name": "K1 old", "date_from": "2020-01-01", "date_to": "2020-01-31"},
                                          *args[5:], scope="out_of_period")
        self.assertEqual(out["scope"], "out_of_period")
        self.assertFalse(out["in_period"])
        self.assertIn("Outside the selected period", out["subtitle"])


# ======================================================================================================== F01


@tagged("post_install", "-at_install")
class TestFixB1ClosingResidual(DashboardCase):
    """F01: the residual of a final center is its total cost by construction, not an unallocated cost."""

    def _closing_lines(self, lines):
        run = self.env["cmc.closing.run"].create(
            {"date_from": date(2026, 12, 1), "date_to": date(2026, 12, 31), "method": "direct", "company_id": self.company.id}
        )
        Line = self.env["cmc.closing.line"].with_context(cmc_run_state=CMC_RUN_STATE)
        for idx, (center_type, residual) in enumerate(lines):
            center = self._center(f"F01 {center_type} {idx}", self.company)
            Line.create({"run_id": run.id, "center_id": center.id, "center_type": center_type, "cost_residual": residual})
        run.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        return run

    def test_f01_final_center_residual_ignored(self):
        # F01: only final centers hold a residual -> no alert, residual figure 0
        self._closing_lines([("final", 5000.0), ("intermediate", 0.0)])
        data = self._dash()
        self.assertIsNone(by_key(data["alerts"], "base.residual"))
        card = by_key(data["cards"], "base.closing")
        self.assertAlmostEqual(by_key(card["figures"], "base.closing.residual")["raw"], 0.0)
        self.assertNotEqual(card["status"], "attention")

    def test_f01_non_final_residual_still_alerted(self):
        # F01: an auxiliary/intermediate residual is the real anomaly, the final one is left out of the amount
        self._closing_lines([("final", 5000.0), ("intermediate", 25.0), ("auxiliary", 15.0)])
        data = self._dash()
        alert = by_key(data["alerts"], "base.residual")
        self.assertTrue(alert)
        self.assertAlmostEqual(alert["amount"], 40.0)
        card = by_key(data["cards"], "base.closing")
        self.assertAlmostEqual(by_key(card["figures"], "base.closing.residual")["raw"], 40.0)


# ======================================================================================================== F02


@tagged("post_install", "-at_install")
class TestFixB1RunStatus(DashboardCase):
    """F02 / AD-123: in the running period "up to date" means covering the last closed month (clock mid-October)."""

    freeze_time = _freeze_time("2026-10-15 12:00:00")

    def _p(self, kind, ref):
        return self._cockpit()._cmc_dashboard_period({"kind": kind, "ref": ref})

    def test_f02_run_to_end_of_last_month_is_up_to_date(self):
        # F02: a monthly run through September is current on 15 October
        status = self._cockpit()._cmc_dashboard_run_status
        self.assertEqual(status(date(2026, 9, 30), self._p("year", "2026-10-15")), "up_to_date")
        self.assertEqual(status(date(2026, 9, 30), self._p("quarter", "2026-10-15")), "up_to_date")
        self.assertEqual(status(date(2026, 10, 15), self._p("year", "2026-10-15")), "up_to_date")

    def test_f02_run_two_months_old_is_outdated(self):
        # F02: a run through August misses September
        status = self._cockpit()._cmc_dashboard_run_status
        self.assertEqual(status(date(2026, 8, 31), self._p("year", "2026-10-15")), "outdated")

    def test_f02_closed_period_still_needs_period_end(self):
        # F02: a past period is unchanged, the reference is its end
        status = self._cockpit()._cmc_dashboard_run_status
        self.assertEqual(status(date(2025, 11, 30), self._p("year", "2025-06-15")), "outdated")
        self.assertEqual(status(date(2025, 12, 31), self._p("year", "2025-06-15")), "up_to_date")

    def test_f02_card_of_september_closing_is_up_to_date(self):
        # F02: end to end on the closing card
        self._closing(date(2026, 9, 1), date(2026, 9, 30))
        card = by_key(self._dash({"kind": "year", "ref": "2026-10-15"})["cards"], "base.closing")
        self.assertEqual(card["status"], "up_to_date")


# ======================================================================================================== F03


@tagged("post_install", "-at_install")
class TestFixB1UnlinkComputed(TransactionCase):
    """F03: a computed run is deleted only after a reset to draft, whoever asks (like the allocation)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = new_test_user(cls.env, login="fix_b1_f03_mgr", groups="base.group_user,cmc_base.group_cmc_manager")

    def _done(self, record):
        record.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        return record

    def _closing(self):
        return self._done(self.env["cmc.closing.run"].create(
            {"date_from": date(2033, 1, 1), "date_to": date(2033, 1, 31), "method": "direct"}
        ))

    def test_f03_unlink_computed_closing_refused(self):
        # F03: a computed closing cannot be deleted, not even by the superuser
        run = self._closing()
        with self.assertRaises(UserError) as caught:
            run.unlink()
        self.assertIn("Reset it to draft", str(caught.exception))
        self.assertTrue(run.exists())

    def test_f03_unlink_computed_closing_refused_for_manager(self):
        # F03: the Manager, who holds the unlink right, is refused too
        run = self._closing()
        with self.assertRaises(UserError):
            run.with_user(self.manager).unlink()
        self.assertTrue(run.exists())

    def test_f03_unlink_after_reset_succeeds(self):
        # F03: the way back is Reset to draft, then delete
        run = self._closing()
        run.with_user(self.manager).action_reset_to_draft()
        run.with_user(self.manager).unlink()
        self.assertFalse(run.exists())

    def test_f03_rule_lives_in_the_mixin(self):
        # F03: every run inherits the rule (here an approved plan version)
        version = self._done(self.env["cmc.plan.version"].create(
            {"name": "F03 version", "date_from": date(2033, 1, 1), "date_to": date(2033, 12, 31)}
        ))
        with self.assertRaises(UserError):
            version.unlink()
        self.assertTrue(version.exists())

    def test_f03_draft_run_still_deletable(self):
        # F03: a draft run is deleted as before
        run = self.env["cmc.closing.run"].create({"date_from": date(2033, 2, 1), "date_to": date(2033, 2, 28)})
        run.with_user(self.manager).unlink()
        self.assertFalse(run.exists())


# ======================================================================================================== F15


@tagged("post_install", "-at_install")
class TestFixB1BudgetMenu(TransactionCase):
    """F15: the Responsible holds ACL and rules on Budget vs Actual, so he must reach its menu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.responsible = new_test_user(
            cls.env, login="fix_b1_f15_resp", groups="base.group_user,cmc_base.group_cmc_responsible"
        )

    def test_f15_planning_tab_open_to_responsible(self):
        # F15: the parent tab includes group_cmc_responsible
        tab = self.env.ref("cmc_base.menu_cmc_tab_planning")
        responsible = self.env.ref("cmc_base.group_cmc_responsible")
        self.assertIn(responsible, tab.group_ids)

    def test_f15_responsible_sees_budget_vs_actual(self):
        # F15: acting as the Responsible, the menu "Budget vs Actual" is in his menu tree
        bva = self.env.ref("cmc_budget.menu_cmc_budget_bva", raise_if_not_found=False)
        if not bva:
            self.skipTest("cmc_budget not installed")
        menus = self.env["ir.ui.menu"].with_user(self.responsible).load_menus(False)
        self.assertIn(bva.id, menus)
        self.assertIn(self.env.ref("cmc_base.menu_cmc_tab_planning").id, menus)


# ======================================================================================================== M02 M03


@tagged("post_install", "-at_install")
class TestFixB1Centers(TransactionCase):
    """M02 / M03: cost center list and allocation input checks."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AA = cls.env["account.analytic.account"]
        cls.plan = _plan(cls.env)
        cls.source = cls.AA.create({"name": "FixB1 common", "plan_id": cls.plan.id, "cmc_center_type": "auxiliary",
                                     "company_id": cls.env.company.id})
        cls.target = cls.AA.create({"name": "FixB1 target", "plan_id": cls.plan.id, "cmc_center_type": "final",
                                    "company_id": cls.env.company.id})
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "FixB1 m2", "code": "FIXB1_M2"})

    def test_m02_period_center_listed_by_cost_center_action(self):
        # M02: a center marked "period" stays in the menu that created it
        period_center = self.AA.create({"name": "FixB1 period", "plan_id": self.plan.id, "cmc_is_period": True})
        plain = self.AA.create({"name": "FixB1 not CMC", "plan_id": self.plan.id})
        action = self.env["ir.actions.actions"]._for_xml_id("cmc_base.action_cmc_cost_center")
        domain = action.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain, {"uid": self.env.uid})
        found = self.AA.search(domain + [("id", "in", (period_center | plain | self.target).ids)])
        self.assertEqual(found, period_center | self.target)

    def _allocation(self, amount, target):
        return self.env["cmc.allocation"].create({
            "name": "FixB1 alloc", "source_account_id": self.source.id, "driver_id": self.driver.id,
            "amount": amount, "date": date(2033, 3, 15),
            "line_ids": [(0, 0, {"target_account_id": target.id, "quantity": 1.0})],
        })

    def test_m03_allocation_amount_must_be_positive(self):
        # M03: nothing (or a negative cost) to spread is an input error
        for amount in (0.0, -100.0):
            with self.subTest(amount=amount), self.assertRaises(ValidationError):
                self._allocation(amount, self.target)

    def test_m03_allocation_target_cannot_be_source(self):
        # M03: spreading the common cost onto its own center nets out silently
        with self.assertRaises(ValidationError):
            self._allocation(100.0, self.source)

    def test_m03_target_changed_to_source_refused(self):
        # M03: the check also holds when a line is edited afterwards
        alloc = self._allocation(100.0, self.target)
        with self.assertRaises(ValidationError):
            alloc.line_ids.write({"target_account_id": self.source.id})

    def test_m03_valid_allocation_accepted(self):
        # M03: a positive amount toward another center is fine
        alloc = self._allocation(100.0, self.target)
        self.assertEqual(alloc.state, "draft")


# ======================================================================================================== M06


@tagged("post_install", "-at_install")
class TestFixB1CapacityRecompute(TransactionCase):
    """M06: "Recompute" refreshes every derived figure of the capacity analysis."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "FixB1 cap", "plan_id": _plan(cls.env).id, "cmc_center_type": "final"}
        )
        AL = cls.env["account.analytic.line"]
        cls.fixed_line = AL.create({"name": "fixed", "account_id": cls.center.id, "amount": -1000.0,
                                    "date": date(2034, 5, 10), "cmc_behavior": "fixed"})
        cls.variable_line = AL.create({"name": "variable", "account_id": cls.center.id, "amount": -500.0,
                                       "date": date(2034, 5, 11), "cmc_behavior": "variable"})
        cls.cap = cls.env["cmc.capacity.analysis"].create({
            "center_id": cls.center.id, "date_from": date(2034, 5, 1), "date_to": date(2034, 5, 31),
            "capacity_theoretical": 200.0, "capacity_practical": 100.0, "capacity_actual": 50.0,
        })

    def test_m06_fixture_figures(self):
        """M06: starting point - total 1500, fixed 1000, coefficient on practical 1000/100 + 500/50 = 20.

        Rewritten 17/12/2026 (Fase 1 E6, FS-0207 AC-06): it pinned 1500/100 = 15, the whole cost over the level."""
        self.assertRecordValues(self.cap, [{"total_cost": 1500.0, "fixed_cost": 1000.0, "coefficient_practical": 20.0}])

    def test_m06_recompute_refreshes_total_and_coefficients(self):
        """M06: a cost changed behind the ORM trigger is picked up by Recompute, total and level coefficients included.

        Rewritten 17/12/2026 (Fase 1 E6, FS-0207 AC-06): v = 900/50 = 18 -> practical 1000/100 + 18 = 28,
        theoretical 1000/200 + 18 = 23, actual 1000/50 + 18 = 38 (it pinned 19 / 9.5 / 38 = 1900 / level)."""
        self.env.flush_all()
        self.env.cr.execute("UPDATE account_analytic_line SET amount = -900 WHERE id = %s", [self.variable_line.id])
        self.env.invalidate_all()
        self.cap.action_recompute()
        self.assertRecordValues(self.cap, [{
            "fixed_cost": 1000.0, "total_cost": 1900.0, "coefficient_practical": 28.0,
            "coefficient_theoretical": 23.0, "coefficient_actual": 38.0,
        }])

    def test_m06_behavior_change_moves_fixed_cost(self):
        # M06: cmc_behavior is a dependency of the fixed cost: reclassifying a line updates the analysis
        self.variable_line.write({"cmc_behavior": "fixed"})
        self.assertRecordValues(self.cap, [{"fixed_cost": 1500.0, "total_cost": 1500.0}])


# ======================================================================================================== M09


@tagged("post_install", "-at_install")
class TestFixB1InvestedCapital(TransactionCase):
    """M09: ROI and RI use the average capital of the period; a missing month warns instead of disappearing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plan = _plan(cls.env)
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "FixB1 M09 dept", "plan_id": plan.id, "cmc_center_type": "final"}
        )
        cls.env["account.analytic.line"].create(
            {"name": "M09 revenue", "account_id": cls.center.id, "amount": 21000.0, "date": date(2035, 2, 10)}
        )
        cls.owner = new_test_user(cls.env, login="fix_b1_m09_owner", groups="base.group_user,cmc_base.group_cmc_responsible")
        cls.span = (date(2035, 1, 1), date(2035, 3, 31))

    def _resp(self, capital):
        return self.env["cmc.responsibility.center"].create({
            "name": "FixB1 M09 plant", "responsibility_type": "investment", "owner_id": self.owner.id,
            "center_ids": [(6, 0, self.center.ids)],
            "capital_ids": [(0, 0, {"date": day, "amount": amount}) for day, amount in capital],
        })

    def test_m09_missing_month_counts_and_warns(self):
        # M09: Jan 90000, Feb missing, Mar 120000 over Jan-Mar -> (90000 + 0 + 120000) / 3 = 70000, with a warning
        resp = self._resp([(date(2035, 1, 1), 90000.0), (date(2035, 3, 1), 120000.0)])
        figures = resp._cmc_responsibility_summary(*self.span)[resp.id]
        self.assertAlmostEqual(figures["invested_capital"], 70000.0)
        self.assertAlmostEqual(figures["roi"], 21000.0 / 70000.0)
        self.assertTrue(figures["capital_warning"])

    def test_m09_complete_months_no_warning(self):
        # M09: every month typed -> plain average, no warning
        resp = self._resp([(date(2035, 1, 1), 90000.0), (date(2035, 2, 1), 90000.0), (date(2035, 3, 1), 120000.0)])
        figures = resp._cmc_responsibility_summary(*self.span)[resp.id]
        self.assertAlmostEqual(figures["invested_capital"], 100000.0)
        self.assertFalse(figures["capital_warning"])

    def test_m09_owner_report_shows_warning(self):
        # M09: acting as the Responsible (owner), the report line carries the warning
        resp = self._resp([(date(2035, 1, 1), 90000.0)])
        summary = self.env["cmc.responsibility.summary"].with_user(self.owner).create(
            {"date_from": self.span[0], "date_to": self.span[1]}
        )
        summary.action_compute()
        line = summary.line_ids.filtered(lambda l: l.responsibility_id == resp)
        self.assertEqual(len(line), 1)
        self.assertAlmostEqual(line.invested_capital, 30000.0)
        self.assertTrue(line.capital_warning)


# ======================================================================================================== M10


@tagged("post_install", "-at_install")
class TestFixB1AllocatedShare(TransactionCase):
    """M10 / AD-124: the share of allocated cost is measured on the indirect cost of the cost base."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "FixB1 M10 Co"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        plan = _plan(cls.env)
        AA = cls.env["account.analytic.account"]
        cls.source = AA.create({"name": "FixB1 M10 src", "plan_id": plan.id, "cmc_center_type": "auxiliary",
                                "company_id": cls.company.id})
        cls.target = AA.create({"name": "FixB1 M10 tgt", "plan_id": plan.id, "cmc_center_type": "final",
                                "company_id": cls.company.id})
        cls.day = date(2036, 3, 15)
        line = cls.env["account.analytic.line"].with_company(cls.company).create
        line({"name": "overhead", "account_id": cls.source.id, "amount": -1000.0, "date": cls.day, "company_id": cls.company.id})
        # revenue on the center: positive, unclassified, indirect by default -> outside the cost base
        line({"name": "revenue", "account_id": cls.target.id, "amount": 400.0, "date": cls.day, "company_id": cls.company.id})
        driver = cls.env["cmc.cost.driver"].create({"name": "FixB1 M10 hc", "code": "FIXB1_M10", "company_id": cls.company.id,
                                                    "assignment": "allocated"})
        alloc = cls.env["cmc.allocation"].with_company(cls.company).create({
            "name": "FixB1 M10", "company_id": cls.company.id, "source_account_id": cls.source.id,
            "driver_id": driver.id, "amount": 100.0, "date": cls.day,
            "line_ids": [(0, 0, {"target_account_id": cls.target.id, "quantity": 1.0})],
        })
        alloc.action_compute()

    def test_m10_revenue_line_not_in_denominator(self):
        # M10: overhead = 1000 (the +400 revenue does not net it), allocated 100 -> share 10 %
        share = self.env["cmc.allocation"]._cmc_allocated_share(self.company, date(2036, 3, 1), date(2036, 3, 31))
        self.assertAlmostEqual(share["total_overhead"], 1000.0)
        self.assertAlmostEqual(share["share"], 10.0)
        self.assertFalse(share["warning"])


# ======================================================================================================== M16


@tagged("post_install", "-at_install")
class TestFixB1NotComputedMessage(TransactionCase):
    """M16: the message on a draft source names the right state (computed run vs approved version)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Run = cls.env["cmc.closing.run"]
        cls.consumer = Run.create({"name": "M16 consumer", "date_from": date(2037, 1, 1), "date_to": date(2037, 1, 31)})
        cls.consumer.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        cls.draft_origin = Run.create({"name": "M16 draft origin", "date_from": date(2036, 12, 1), "date_to": date(2036, 12, 31)})

    def _record(self, origins):
        return self.consumer.with_context(cmc_run_state=CMC_RUN_STATE)._cmc_record_usage(origins)

    def test_m16_hook_message_names_the_sources(self):
        # M16 (hook, B1): the mixin builds the message, names already filled in
        message = self.draft_origin._cmc_not_computed_message()
        self.assertIsInstance(message, str)
        self.assertIn("M16 draft origin", message)
        self.assertIn("is not computed", message)

    def test_m16_record_usage_uses_the_hook(self):
        # M16 (hook, B1): _cmc_record_usage raises exactly the hook message
        with self.assertRaises(UserError) as caught:
            self._record(self.draft_origin)
        self.assertEqual(caught.exception.args[0], self.draft_origin._cmc_not_computed_message())

    def test_m16_draft_plan_version_is_not_approved(self):
        # M16 (override, B2 - red until merged): a draft plan version "is not approved"
        version = self.env["cmc.plan.version"].create(
            {"name": "M16 volumes", "date_from": date(2037, 1, 1), "date_to": date(2037, 12, 31)}
        )
        with self.assertRaises(UserError) as caught:
            self._record(version)
        message = caught.exception.args[0]
        self.assertIn("M16 volumes", message)
        self.assertIn("is not approved", message)
        self.assertNotIn("is not computed", message)


# ======================================================================================================== T08


@tagged("post_install", "-at_install")
class TestFixB1CostObjectLabels(TransactionCase):
    """T08: the Cost Object selection is translatable and names product.template correctly."""

    def test_t08_labels_are_lazy_translated(self):
        # T08: labels are _lt (LazyTranslate), so the extraction picks them up and the reader's language applies
        selection = self.env["account.analytic.line"]._selection_cost_object()
        self.assertTrue(selection)
        for model, label in selection:
            with self.subTest(model=model):
                self.assertIsInstance(label, LazyGettext)

    def test_t08_product_template_label(self):
        # T08: "Product Variant Template" described product.template wrongly
        # changed on purpose: read the English source, str() followed the db language (it_IT -> "Modello di prodotto")
        labels = {model: label._translate("en_US") for model, label in self.env["account.analytic.line"]._selection_cost_object()}
        self.assertEqual(labels["product.template"], "Product Template")
        self.assertNotIn("Product Variant Template", labels.values())
