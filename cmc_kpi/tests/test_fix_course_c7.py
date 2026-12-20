"""C7 fix (pre-course anomalies) - cmc_kpi: F25, F26, M78, M79, M80, M82, M83, M84, M88.

Source: video-guide/cmc/corso/ADR_fix.md (F25, F26, M78-M84, M88), DISPATCH_fix.md section 3 "C7" and K1/K9.
User decision M78 approved: it changes DL-010.

CONTRACT (new or changed, binding for the developer)
====================================================
M78 (changes DL-010) a value 0 against a target 0 WITH data is on target: ``green``, computable, score 100 (e.g. a budget
    variance exactly on budget). ``no_data`` only comes from missing data (a measure without facts, an evaluator
    returning None), never from 0 vs 0.
M79 a target 0 is allowed only on ``percent`` KPIs and ``variance`` KPIs. ``cmc.kpi`` with ``has_target`` and
    ``target_value`` 0 otherwise -> ValidationError; ``cmc.kpi.target`` (version target) 0 on such a KPI -> ValidationError.
M88 NEW ``cmc.kpi.has_target`` Boolean (stored, editable; True when a non-zero ``target_value`` is typed; True by default
    on ``variance`` KPIs, whose natural target is 0 = on budget). A month whose KPI has neither a static target
    (``has_target`` False) nor a version target -> ``cmc.kpi.value.status = "no_target"`` (label "Target missing"),
    value kept and computable, score 0, and the row is NOT scored (scorecard / cascade skip it like a not computable one).
M80 trend only from the same run: the previous month must be a row of the run itself (no ``_cmc_previous_values``
    from other runs); first month of a run -> ``trend = "none"``, ``previous_value`` 0.
M82 (K9) ``cmc.kpi.run._cmc_kpi_evaluators()`` -> ``{key: {"name": str, "evaluate": callable(run, kpis, month) ->
    {kpi.id: float | None}, "required": tuple[str, ...]}}``; ``cmc.kpi.hook_key`` Selection (``_selection_hook_key``
    from the registry); ``_check_source_fields`` adds the ``required`` fields of the entry. Shipped ``cmc_rate``:
    required ``("center_id", "driver_id")``.
M83 a KPI code that is a Python keyword or a safe_eval builtin (``if``, ``class``, ``sum``, ``max``) -> ValidationError.
M84 ``cmc.kpi.value.value`` without aggregator (never averaged across KPIs); the pivot rows are the KPIs (no
    perspective row averaging %, days and euros together).
F26 the "needs: ..." message uses the translated field labels (``_description_string``); the Management Pack prints
    the selection LABELS of status, trend and ratio status, never the codes (green, improving, ok ...).
F25 (AD-123 dedup) dashboard: the green / amber / red counts and the "KPIs in red" alert keep, per (kpi, month), only the
    value of the most recent computed run (two runs on the same month never double the count); the alert domain
    selects exactly the counted values. The scorecard tile compares the latest overall score with the previous one
    OF THE SAME scorecard. Query count independent of the number of runs / values.
"""

import keyword
import re
from datetime import date

from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .common import FEB, JAN, KpiCase
from .test_dashboard import ALERT, CARD, KPI, DashboardCase

REPORT_XMLID = "cmc_kpi.action_report_cmc_kpi_pack"
STATUS_CODES = ("green", "amber", "red", "none", "no_data", "no_target", "improving", "worsening", "stable", "ok", "alert", "not_computable")


@tagged("post_install", "-at_install")
class TestFixC7Kpi(KpiCase):
    def _exact_budget_variance(self):
        """A variance KPI exactly on budget in January: plan 500, actual 500 -> variance 0 %."""
        center = self._center("C7 exact")
        budget = self.env["cmc.plan.version"].create(
            {"name": "C7 budget", "date_from": JAN, "date_to": date(2026, 12, 31), "version_type": "budget"}
        )
        self.env["cmc.budget.line"].create({
            "version_id": budget.id, "kind": "cost", "center_id": center.id, "element_id": self.rent.id,
            "behavior": "fixed", "date": JAN, "figure": 500.0,
        })
        self._cost(center, 500.0, date(2026, 1, 15))
        budget.action_approve()
        return self._kpi("c7_exact_bva", "variance", variance_version_id=budget.id, center_id=center.id, element_id=self.rent.id,
                         unit="percent", target_value=0.0, red_tolerance_pct=10.0)

    # ---- M78 ----------------------------------------------------------------------------------------------

    def test_m78_variance_exactly_on_budget_is_green(self):
        # M78 / kpi 3: 0 % variance against a 0 % target, with plan and actual present = on target, not "No data"
        kpi = self._exact_budget_variance()
        row = self._val(self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], user=self.user), kpi, JAN)
        self.assertRecordValues(row, [{"value": 0.0, "computable": True, "status": "green", "score": 100.0}])

    def test_m78_measure_without_facts_still_no_data(self):
        # M78 regression: a measure with no fact in the month has no data (the evaluator has nothing to judge)
        empty = self.env["cmc.cost.driver"].create({"name": "C7 empty", "code": "C7EMPTY", "company_id": False, "measure_kind": "statistical"})
        kpi = self._kpi("c7_empty", "measure", driver_id=empty.id, unit="percent", has_target=True, target_value=0.0)
        row = self._val(self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], user=self.user), kpi, JAN)
        self.assertRecordValues(row, [{"status": "no_data", "computable": False, "score": 0.0}])

    def test_m78_zero_fact_against_zero_target_is_green(self):
        # M78: a measure whose facts exist and sum to 0 (e.g. 0 % defects) against a 0 target is on target
        driver = self.env["cmc.cost.driver"].create({"name": "C7 defects", "code": "C7DEF", "company_id": False, "measure_kind": "statistical"})
        self._fact(driver, JAN, 0.0)
        kpi = self._kpi("c7_defects", "measure", driver_id=driver.id, unit="percent", direction="lower", has_target=True, target_value=0.0)
        row = self._val(self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], user=self.user), kpi, JAN)
        self.assertRecordValues(row, [{"computable": True, "status": "green", "score": 100.0}])

    # ---- M79 ----------------------------------------------------------------------------------------------

    def test_m79_zero_target_on_amount_kpi_rejected(self):
        # M79 / kpi 4: a 0 EUR target makes the gap the plain difference in EUR, mixed with % tolerances: refused
        with self.assertRaises(ValidationError):
            self.env["cmc.kpi"].with_user(self.manager).create({
                "name": "C7 cost", "code": "c7_cost", "source_type": "measure", "driver_id": self.hours.id,
                "unit": "amount", "has_target": True, "target_value": 0.0,
            })

    def test_m79_zero_version_target_on_number_kpi_rejected(self):
        # M79: the same rule on the targets the controlling user types on a version
        kpi = self.env["cmc.kpi"].with_user(self.manager).create({
            "name": "C7 units", "code": "c7_units", "source_type": "measure", "driver_id": self.good.id,
            "unit": "number", "target_value": 900.0,
        })
        version = self._target_version([])
        with self.assertRaises(ValidationError):
            self.env["cmc.kpi.target"].with_user(self.user).create(
                {"version_id": version.id, "kpi_id": kpi.id, "date": JAN, "target_value": 0.0}
            )

    def test_m79_zero_target_allowed_on_percent_and_variance(self):
        # M79: 0 % defects and 0 % budget variance are meaningful targets
        percent = self.env["cmc.kpi"].with_user(self.manager).create({
            "name": "C7 scrap rate", "code": "c7_scrap_rate", "source_type": "measure", "driver_id": self.good.id,
            "unit": "percent", "direction": "lower", "has_target": True, "target_value": 0.0,
        })
        self.assertTrue(percent.has_target)
        variance = self._library()["rent_bva"]
        self.assertRecordValues(variance, [{"target_value": 0.0, "has_target": True}])

    # ---- M88 ----------------------------------------------------------------------------------------------

    def test_m88_kpi_without_target_is_target_missing(self):
        # M88: no static nor version target -> "Target missing", the measured value is kept
        kpi = self._kpi("c7_good", "measure", driver_id=self.good.id)
        self.assertFalse(kpi.has_target)
        row = self._val(self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], user=self.user), kpi, JAN)
        self.assertRecordValues(row, [{"value": 950.0, "computable": True, "status": "no_target", "score": 0.0}])
        labels = dict(self.env["cmc.kpi.value"].with_context(lang="en_US").fields_get(["status"])["status"]["selection"])
        self.assertEqual(labels.get("no_target"), "Target missing")

    def test_m88_version_target_is_a_target(self):
        # M88: a KPI without static target but with a version target for the month gets its traffic light
        kpi = self._kpi("c7_good", "measure", driver_id=self.good.id)
        version = self._target_version([(kpi, JAN, 900.0)])
        row = self._val(self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], version_id=version.id, user=self.user), kpi, JAN)
        self.assertRecordValues(row, [{"status": "green", "target_source": "version"}])

    def test_m88_target_missing_not_scored(self):
        # M88: a KPI without target does not weigh on its perspective (cycle time alone: 6 / 5 x 100 = 120,
        # E9 / FS-0803 changed on purpose, was 100 + gap = 116.6667)
        good = self._kpi("c7_good", "measure", driver_id=self.good.id, perspective="internal")
        cycle = self._kpi("c7_cycle", "measure", driver_id=self.cycle.id, aggregation="avg", perspective="internal",
                          direction="lower", target_value=6.0)
        scorecard = self.env["cmc.kpi.scorecard"].create({
            "name": "C7 scorecard", "perspective_ids": [(0, 0, {"perspective": "internal", "weight": 100.0})],
            "line_ids": [(0, 0, {"kpi_id": good.id, "weight": 50.0}), (0, 0, {"kpi_id": cycle.id, "weight": 50.0})],
        })
        run = self._run(JAN, kpi_ids=[(6, 0, (good | cycle).ids)], scorecard_ids=[(6, 0, scorecard.ids)], user=self.user)
        internal = run.scorecard_result_ids.filtered(lambda row: row.perspective == "internal" and row.date == JAN)
        self.assertAlmostEqual(internal.score, 120.0, places=3)

    # ---- M80 ----------------------------------------------------------------------------------------------

    def test_m80_trend_never_read_from_another_run(self):
        # M80 / kpi 6: February computed alone has no trend, even if January was computed by an earlier run
        otd = self._library()["otd"]
        self._run(JAN, user=self.user)
        feb = self._val(self._run(FEB, user=self.user), otd, FEB)
        self.assertRecordValues(feb, [{"trend": "none", "previous_value": 0.0, "trend_delta": 0.0}])

    def test_m80_previous_month_not_computable_gives_no_trend(self):
        # M80: Jan not computable inside the run -> Feb has no trend, never the January of an older snapshot
        driver = self.env["cmc.cost.driver"].create({"name": "C7 days", "code": "C7DAYS", "company_id": False, "measure_kind": "statistical"})
        jan_fact = self._fact(driver, JAN, 5.0)
        self._fact(driver, FEB, 4.0)
        kpi = self._kpi("c7_days", "measure", driver_id=driver.id, aggregation="avg", direction="lower", target_value=5.0)
        self._run(JAN, kpi_ids=[(6, 0, kpi.ids)], user=self.user)  # older run: January = 5
        jan_fact.unlink()
        run = self._run(JAN, FEB, kpi_ids=[(6, 0, kpi.ids)], user=self.user)
        self.assertRecordValues(self._val(run, kpi, JAN), [{"status": "no_data"}])
        self.assertRecordValues(self._val(run, kpi, FEB), [{"trend": "none", "previous_value": 0.0}])

    # ---- M82 ----------------------------------------------------------------------------------------------

    def test_m82_hook_key_is_a_selection_of_the_registry(self):
        # M82 / AD-122: the engine is picked from the installed evaluators, not typed
        field = self.env["cmc.kpi"]._fields["hook_key"]
        self.assertEqual(field.type, "selection")
        keys = [key for key, _label in field._description_selection(self.env)]
        self.assertIn("cmc_rate", keys)

    def test_m82_registry_declares_name_evaluate_required(self):
        # M82 / K9: every entry declares its label, its evaluator and the KPI fields it needs
        entry = self.env["cmc.kpi.run"]._cmc_kpi_evaluators()["cmc_rate"]
        self.assertEqual(set(entry), {"name", "evaluate", "required"})
        self.assertTrue(callable(entry["evaluate"]))
        self.assertEqual(set(entry["required"]), {"center_id", "driver_id"})

    def test_m82_missing_required_field_rejected(self):
        # M82 / kpi 9: a center coefficient without center is refused at save, not silently not computable
        with self.assertRaises(ValidationError):
            self.env["cmc.kpi"].with_user(self.manager).create({
                "name": "C7 rate", "code": "c7_rate", "source_type": "hook", "hook_key": "cmc_rate", "driver_id": self.hours.id,
            })

    # ---- M83 / M84 ----------------------------------------------------------------------------------------

    def test_m83_keyword_or_builtin_code_rejected(self):
        # M83 / kpi 10: such a code can never be used in a formula
        self.assertTrue(keyword.iskeyword("if"))
        for code in ("if", "class", "sum", "max"):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                self.env["cmc.kpi"].with_user(self.manager).create(
                    {"name": "C7 %s" % code, "code": code, "source_type": "measure", "driver_id": self.good.id}
                )

    def test_m83_plain_identifier_still_accepted(self):
        # M83 regression: an ordinary identifier stays valid
        kpi = self.env["cmc.kpi"].with_user(self.manager).create(
            {"name": "C7 ok", "code": "sum_of_parts", "source_type": "measure", "driver_id": self.good.id}
        )
        self.assertEqual(kpi.code, "sum_of_parts")

    def test_m84_value_not_averaged_and_pivot_by_kpi(self):
        # M84 / kpi 12: averaging %, days and EUR is meaningless: no aggregator, rows by KPI
        self.assertFalse(self.env["cmc.kpi.value"]._fields["value"].aggregator)
        arch = etree.fromstring(self.env.ref("cmc_kpi.view_cmc_kpi_value_pivot").arch)
        rows = [node.get("name") for node in arch.iter("field") if node.get("type") == "row"]
        self.assertEqual(rows[:1], ["kpi_id"])
        self.assertNotIn("perspective", rows)

    # ---- F26 ----------------------------------------------------------------------------------------------

    def test_f26_needs_message_uses_translated_label(self):
        # F26 / kpi 8: the Italian user reads "Misura", not the English "Measure"
        env_it = self.env(context=dict(self.env.context, lang="it_IT"))
        label = env_it["cmc.kpi"]._fields["driver_id"]._description_string(env_it)
        self.assertNotEqual(label, "Measure", "precondition: the it_IT label of driver_id is loaded")
        with self.assertRaises(ValidationError) as caught:
            env_it["cmc.kpi"].with_user(self.manager).create({"name": "C7 it", "code": "c7_it", "source_type": "measure"})
        self.assertIn(label, str(caught.exception))

    def test_f26_pack_prints_labels_not_codes(self):
        # F26 / kpi 5: status, trend and ratio status are printed with their labels (CMC user, en_US)
        self.env["res.lang"]._activate_lang("en_US")
        lib = self._library()
        scorecard = self.env["cmc.kpi.scorecard"].create({
            "name": "C7 pack scorecard",
            "perspective_ids": [(0, 0, {"perspective": "customer", "weight": 100.0})],
            "line_ids": [(0, 0, {"kpi_id": lib["otd"].id, "weight": 100.0})],
        })
        run = self._run(JAN, FEB, bva_version_id=self.budget.id, fin_analysis_id=self.fin.id,
                        scorecard_ids=[(6, 0, scorecard.ids)], user=self.user)
        env = self.env(user=self.user, context=dict(self.env.context, lang="en_US"))
        content, _report_type = env["ir.actions.report"]._render_qweb_pdf(REPORT_XMLID, run.ids)
        html = content.decode() if isinstance(content, bytes) else str(content)
        codes = re.findall(r">\s*(%s)\s*<" % "|".join(STATUS_CODES), html)
        self.assertEqual(codes, [], "technical codes printed in the pack")
        for label in ("On target", "Improving"):  # otd Feb: 100 vs 95, up from 75
            self.assertIn(label, html)


# ---- F25: dashboard dedup and scorecard tile ---------------------------------------------------------------


@tagged("post_install", "-at_install")
class TestFixC7KpiDashboard(DashboardCase):
    _login = "dash_kpi_c7_user"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Scorecard, Kpi = cls.env["cmc.kpi.scorecard"], cls.env["cmc.kpi"]
        cls.card_a = Scorecard.create({"name": "C7 scorecard A", "company_id": cls.company.id})
        cls.card_b = Scorecard.create({"name": "C7 scorecard B", "company_id": cls.company.id})
        cls.kpi_a = Kpi.create({"name": "C7 A", "code": "c7_dash_a", "source_type": "cascade", "company_id": cls.company.id})
        cls.kpi_b = Kpi.create({"name": "C7 B", "code": "c7_dash_b", "source_type": "cascade", "company_id": cls.company.id})

    @classmethod
    def _kpi_run(cls, date_from, date_to, scores=(), values=()):
        """A done KPI run: overall scores [(scorecard, date, score)] and values [(kpi, date, status)]."""
        run = cls.env["cmc.kpi.run"].create({
            "name": "C7 run %s" % date_from, "company_id": cls.company.id, "date_from": date_from, "date_to": date_to,
        })
        engine = cls.env(context=dict(cls.env.context, cmc_run_state=CMC_RUN_STATE))
        engine["cmc.kpi.scorecard.result"].create([{
            "run_id": run.id, "scorecard_id": scorecard.id, "date": day, "score": score, "perspective": False, "computable": True,
        } for scorecard, day, score in scores])
        engine["cmc.kpi.value"].create([{
            "run_id": run.id, "kpi_id": kpi.id, "date": day, "status": status, "computable": True,
        } for kpi, day, status in values])
        return cls._done(run)

    def _counts(self, card):
        return {figure["key"]: figure["raw"] for figure in card["figures"]}

    def test_f25_two_runs_on_the_same_month_count_once(self):
        # F25 / kpi 2: the month recomputed by a second run is counted once, with the latest run's status
        self._kpi_run("2026-02-01", "2026-04-30", values=[(self.kpi_a, "2026-02-01", "red"), (self.kpi_b, "2026-02-01", "amber")])
        self._kpi_run("2026-02-01", "2026-02-28", values=[(self.kpi_a, "2026-02-01", "red"), (self.kpi_b, "2026-02-01", "green")])
        counts = self._counts(self._item(self._data(user=self.user), "cards", CARD))
        self.assertEqual((counts["kpi.green"], counts["kpi.amber"], counts["kpi.red"]), (1, 0, 1))

    def test_f25_red_alert_dedup_keeps_link_invariant(self):
        # F25: "KPIs in red" counts each (kpi, month) once; the link opens exactly those values
        self._kpi_run("2026-02-01", "2026-04-30", values=[(self.kpi_a, "2026-02-01", "red"), (self.kpi_a, "2026-03-01", "red")])
        self._kpi_run("2026-02-01", "2026-03-31", values=[(self.kpi_a, "2026-02-01", "red"), (self.kpi_a, "2026-03-01", "green")])
        alert = self._item(self._data(), "alerts", ALERT)
        self.assertEqual(alert["count"], 1)
        self._assert_records_invariant(alert)

    def test_f25_months_of_distinct_runs_still_add_up(self):
        # F25 precision: different months of different runs are distinct measurements
        self._kpi_run("2026-02-01", "2026-02-28", values=[(self.kpi_a, "2026-02-01", "red")])
        self._kpi_run("2026-03-01", "2026-03-31", values=[(self.kpi_a, "2026-03-01", "red")])
        self.assertEqual(self._item(self._data(), "alerts", ALERT)["count"], 2)

    def test_f25_scorecard_trend_on_the_same_scorecard(self):
        # F25 / kpi 1: June A (76) is compared with March A (70), not with May B (90)
        self._kpi_run("2026-03-01", "2026-03-31", scores=[(self.card_a, "2026-03-01", 70.0)])
        self._kpi_run("2026-05-01", "2026-05-31", scores=[(self.card_b, "2026-05-01", 90.0)])
        self._kpi_run("2026-06-01", "2026-06-30", scores=[(self.card_a, "2026-06-01", 76.0)])
        tile = self._item(self._data(user=self.user), "kpis", KPI)
        self.assertAlmostEqual(tile["raw"], 76.0, places=2)
        self.assertEqual(tile["trend"]["direction"], "up")
        self.assertTrue(tile["trend"]["favourable"])

    def test_f25_dashboard_queries_independent_of_runs(self):
        # F25 cost of access: KPI values grow with every run; the dedup must not read them one by one
        self._kpi_run("2026-02-01", "2026-04-30", values=[(self.kpi_a, "2026-02-01", "red"), (self.kpi_b, "2026-02-01", "green")])
        self._data()  # warm-up

        def queries():
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            self._data()
            return self.env.cr.sql_log_count - before

        small = queries()
        for index in range(6):
            months = ["2026-%02d-01" % month for month in (2, 3, 4)]
            self._kpi_run("2026-02-01", "2026-04-30", values=[
                (kpi, month, ("red", "green", "amber")[(index + position) % 3])
                for position, (kpi, month) in enumerate((kpi, month) for kpi in (self.kpi_a, self.kpi_b) for month in months)
            ])
        self.assertEqual(queries(), small)
