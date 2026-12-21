"""Corsia C3 (fix anomalie pre-corso) - cmc_direct_costing: red tests written before the fix.

Sources: video-guide/cmc/corso/ADR_fix.md (F06, F07, F08, F30, M21, M41, M43) and DISPATCH_fix.md section 1
(K1 period rule, K4 semi-variable split, K7 rate holder mixin).

CONTRACT (for the model-dev / view-dev of the lane)
- F06 ``cmc.cvr.analysis._cvp_figures``: with no break-even (mono MC <= 0, or mix MC <= 0) ``has_breakeven`` False
  ("not reachable" indicator), ``bep_revenue`` = 0, ``margin_of_safety`` = 0, ``mos_ratio`` = 0 (never a negative
  break-even revenue, never MoS = whole revenue / 100 %). Cockpit card ``direct_costing.cvr``: both figures raw
  None ("n.d.") when there is no break-even.
- F07 views: ``fixed_cost`` readonly in actual mode (``mode == 'consuntivo'``); an ``ir.actions.act_window`` on
  ``cmc.cvr.curve`` showing the graph view (``view_cmc_cvr_curve_graph``), reachable from the analysis.
- F08 ``cmc.decision``: writing ``decision_type = 'drop_line'`` empties ``activity_ids``; the drop_line engine
  never prices activities (even if present). Card ``direct_costing.decision``: types with a verdict only (Mix
  excluded) and the K1 period rule (``card['scope']``).
- F30 / K7 ``cmc.decision.activity`` inherits ``cmc.rate.holder.mixin``: create with the sole ``holder_ref``
  fills ``holder_model`` / ``holder_id``; the form shows ``holder_ref`` and hides the two columns.
- M21 / K4: the actual-mode CF of the CVR = fixed lines + the FIXED part of the semi-variable lines
  (``cmc.cost.function._cmc_split_semi_variable``); semi-variables without a function count whole as fixed and
  the K4 warning is appended to ``range_warning``. Cardinality independent of the number of lines.
- M41 view: in the decision form the line column ``amount_current`` is hidden for the full-cost ``quote`` (E11: formerly ``special_order``).
- M43: price / variable cost >= 0 on ``cmc.cvr.line`` (price_unit, variable_unit) and on
  ``cmc.direct.costing.line`` (revenue, variable_cost): SQL CHECK or ValidationError.
"""

from datetime import date

import psycopg2
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .test_dashboard import CVR, DECISION, DashboardCase
from .wp10_common import Wp10Case


@tagged("post_install", "-at_install")
class TestFixC3Cvr(TransactionCase):
    def _cvr(self, **kw):
        vals = {"name": "C3", "mode": "simulazione", "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
        vals.update(kw)
        return self.env["cmc.cvr.analysis"].create(vals)

    def test_f06_mono_no_breakeven_mos_zero(self):
        # F06: mono MC <= 0 -> no break-even: break-even revenue, MoS and MoS % all 0 (not MoS = whole revenue, 100 %)
        cvr = self._cvr(price_unit=4.0, variable_unit=5.0, fixed_cost=1000.0, volume=100.0)
        self.assertRecordValues(cvr, [{
            "has_breakeven": False, "bep_revenue": 0.0, "margin_of_safety": 0.0, "mos_ratio": 0.0,
        }])

    def test_f06_mix_negative_mc_no_breakeven(self):
        # F06: multi-product mix with negative MC -> no negative break-even revenue, MoS 0, MoS % 0
        cvr = self._cvr(
            is_multiproduct=True, fixed_cost=1000.0,
            line_ids=[
                Command.create({"qty": 100, "price_unit": 10.0, "variable_unit": 15.0}),
                Command.create({"qty": 100, "price_unit": 10.0, "variable_unit": 8.0}),
            ],
        )
        self.assertRecordValues(cvr, [{
            "has_breakeven": False, "bep_revenue": 0.0, "margin_of_safety": 0.0, "mos_ratio": 0.0,
        }])

    def test_f06_positive_mix_unchanged(self):
        # F06 guard: a mix with a positive MC keeps its break-even revenue CF / ratio
        cvr = self._cvr(
            is_multiproduct=True, fixed_cost=1000.0,
            line_ids=[
                Command.create({"qty": 100, "price_unit": 20.0, "variable_unit": 8.0}),
                Command.create({"qty": 100, "price_unit": 10.0, "variable_unit": 6.0}),
            ],
        )
        self.assertTrue(cvr.has_breakeven)
        self.assertAlmostEqual(cvr.bep_revenue, 1000.0 / (1600.0 / 3000.0), places=2)

    def _assert_refused(self, model, vals):
        # why not assertRaises((A, B)): Odoo's _assertRaises rejects a tuple; a SQL CHECK or a constraint both pass
        try:
            with self.env.cr.savepoint(), mute_logger("odoo.sql_db"):
                self.env[model].create(vals)
                self.env.flush_all()
        except (ValidationError, psycopg2.errors.CheckViolation):
            return
        self.fail("%s accepted %s" % (model, vals))

    def test_m43_cvr_mix_line_price_non_negative(self):
        # M43: the mix lines refuse a negative price or variable cost, as the header already does
        cvr = self._cvr(is_multiproduct=True, fixed_cost=100.0)
        for field in ("price_unit", "variable_unit"):
            with self.subTest(field=field):
                self._assert_refused("cmc.cvr.line", {"analysis_id": cvr.id, "qty": 1, field: -1.0})

    def test_m43_direct_costing_line_non_negative(self):
        # M43: the direct costing lines refuse a negative revenue or variable cost
        analysis = self.env["cmc.direct.costing"].create({"name": "C3 DC", "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)})
        for field in ("revenue", "variable_cost"):
            with self.subTest(field=field):
                self._assert_refused("cmc.direct.costing.line", {"analysis_id": analysis.id, "name": "neg", field: -1.0})


@tagged("post_install", "-at_install")
class TestFixC3CvrSemiVariable(TransactionCase):
    """M21 / K4: the fixed cost derived in actual mode includes the fixed part of the semi-variable costs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.plan = (
            cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
            .filtered(lambda p: p._column_name() == "account_id")[:1]
        )
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "C3 CVR semi", "plan_id": cls.plan.id, "cmc_center_type": "final"}
        )
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "C3 machine hours", "code": "C3MH"})
        AL = cls.env["account.analytic.line"]
        AL.create({"name": "fixed jan", "account_id": cls.center.id, "amount": -1000.0,
                   "date": date(2026, 1, 15), "cmc_behavior": "fixed"})
        AL.create({"name": "semi jan", "account_id": cls.center.id, "amount": -500.0,
                   "date": date(2026, 1, 15), "cmc_behavior": "semi_variable"})
        # actual fact of the function driver in January: Q = 100
        cls.env["cmc.measure.quantity"].create({
            "driver_id": cls.driver.id, "center_id": cls.center.id, "date": date(2026, 1, 1), "quantity": 100.0,
        })

    def _analysis(self, date_to=date(2026, 1, 31)):
        return self.env["cmc.cvr.analysis"].create({
            "name": "C3 semi", "mode": "consuntivo", "center_id": self.center.id,
            "date_from": date(2026, 1, 1), "date_to": date_to, "price_unit": 10.0, "variable_unit": 4.0,
        })

    def test_m21_cf_includes_fixed_share_of_semi_variable(self):
        # M21 / K4: semi-variable 500 with function v = 2 and Q = 100 -> variable 200, fixed 300; CF = 1000 + 300
        self.env["cmc.cost.function"].create({
            "name": "C3 semi fn", "center_id": self.center.id, "driver_id": self.driver.id,
            "behavior": "semi_variable", "variable_rate": 2.0,
        }).action_approve()  # FS-0102 (lotto E3)
        self.assertEqual(self._analysis().fixed_cost, 1300.0)

    def test_m21_semi_variable_without_function_is_fixed_with_warning(self):
        # M21 / K4: no cost function -> the semi-variable line counts whole as fixed, and the CVR says so
        cvr = self._analysis()
        self.assertEqual(cvr.fixed_cost, 1500.0)
        self.assertIn("Semi-variable", cvr.range_warning or "", "K4 warning not appended to the CVR warnings")

    def test_m21_derivation_cost_independent_of_lines(self):
        # M21 / K4 / AD-114: the split is 1 search + 1 grouped read whatever the number of lines and months
        self.env["cmc.cost.function"].create({
            "name": "C3 semi fn", "center_id": self.center.id, "driver_id": self.driver.id,
            "behavior": "semi_variable", "variable_rate": 2.0,
        }).action_approve()  # FS-0102 (lotto E3)
        AL = self.env["account.analytic.line"]
        for month in range(2, 13):
            self.env["cmc.measure.quantity"].create({
                "driver_id": self.driver.id, "center_id": self.center.id, "date": date(2026, month, 1), "quantity": 100.0,
            })
            AL.create([{"name": "semi %s/%s" % (month, i), "account_id": self.center.id, "amount": -50.0,
                        "date": date(2026, month, 10), "cmc_behavior": "semi_variable"} for i in range(5)])
        small, big = self._analysis(), self._analysis(date_to=date(2026, 12, 31))
        counts = []
        for cvr in (small, big):
            self.env.invalidate_all()
            start = self.env.cr.sql_log_count
            cvr._derive_fixed_cost()
            self.env.flush_all()
            counts.append(self.env.cr.sql_log_count - start)
        self.assertLessEqual(counts[1], counts[0], "derivation over 12 months / 56 lines costs more queries than over 1")


@tagged("post_install", "-at_install")
class TestFixC3Decision(Wp10Case):
    def test_f08_switch_to_drop_line_empties_activities(self):
        # F08: the Activities tab is hidden for Eliminate line, so switching to it must not leave hidden rows behind
        decision = self._decision("generic", activity_ids=[self._act(self.c_machining, self.mh, 2)])
        decision.write({"decision_type": "drop_line"})
        self.assertFalse(decision.activity_ids)

    def test_f08_drop_line_engine_ignores_activities(self):
        # F08: even if present, activities never price an Eliminate-line decision (no "No rate published" error)
        decision = self._decision(
            "drop_line",
            line_ids=[self._line("Revenue", "revenue", 1000, 0), self._line("Var", "cost", 400, 0, cost_behavior="variable")],
        )
        # rows reaching the record outside the form (import / RPC): receiving x machine hours has no rate
        self.env["cmc.decision.activity"].create({
            "decision_id": decision.id, "name": "orphan", "holder_model": self.c_receiving._name,
            "holder_id": self.c_receiving.id, "driver_id": self.mh.id, "quantity": 5,
        })
        decision.action_compute()
        self.assertRecordValues(decision, [{"state": "done", "current_total": 600.0, "alternative_total": 0.0}])

    def test_f30_activity_created_with_holder_ref_only(self):
        # F30 / AD-120 / K7: a CMC user picks the holder from a selector, the two technical columns follow
        Activity = self.env["cmc.decision.activity"]
        self.assertIn("holder_ref", Activity._fields, "cmc.decision.activity must inherit cmc.rate.holder.mixin")
        decision = self._decision("generic", user=self.user, activity_ids=[Command.create({
            "name": "machining", "holder_ref": "%s,%s" % (self.c_machining._name, self.c_machining.id),
            "driver_id": self.mh.id, "quantity": 2.0,
        })])
        act = decision.activity_ids
        self.assertEqual((act.holder_model, act.holder_id), (self.c_machining._name, self.c_machining.id))
        self.assertEqual(act.holder_ref, self.c_machining)
        decision.action_compute()
        self.assertEqual(act.amount, 240.0)  # 2 x 120 published on machining

    def test_f30_activity_form_shows_holder_ref(self):
        # F30 view: holder_ref visible in the Activities tab, holder_model / holder_id not shown
        arch = etree.fromstring(self.env["cmc.decision"].get_view(view_type="form")["arch"])
        acts = arch.xpath("//field[@name='activity_ids']")
        self.assertTrue(acts)
        self.assertTrue(acts[0].xpath(".//field[@name='holder_ref']"), "holder_ref missing in the Activities tab")
        for name in ("holder_model", "holder_id"):
            for node in acts[0].xpath(".//field[@name='%s']" % name):
                self.assertTrue(node.get("column_invisible") or node.get("invisible"), "%s still shown" % name)

    def test_m41_quote_hides_current_amount(self):
        # M41: a quote reads the alternative column only: the current amount column is hidden for the full-cost quote
        # (E11 / FS-0310: that is now the ``quote`` type)
        arch = etree.fromstring(self.env["cmc.decision"].get_view(view_type="form")["arch"])
        nodes = arch.xpath("//field[@name='line_ids']//field[@name='amount_current']")
        self.assertTrue(nodes)
        self.assertIn("'quote'", nodes[0].get("column_invisible") or "")


@tagged("post_install", "-at_install")
class TestFixC3Views(TransactionCase):
    def test_f07_fixed_cost_readonly_in_actual_mode(self):
        # F07: in actual mode the CF is derived and overwritten by Recompute: the form must not let the user type it
        arch = etree.fromstring(self.env["cmc.cvr.analysis"].get_view(
            self.env.ref("cmc_direct_costing.view_cmc_cvr_form").id, "form")["arch"])
        node = arch.xpath("//field[@name='fixed_cost']")[0]
        self.assertIn("consuntivo", node.get("readonly") or "")

    def test_f07_break_even_chart_reachable(self):
        # F07: the break-even chart view exists but no action opened it
        graph = self.env.ref("cmc_direct_costing.view_cmc_cvr_curve_graph")
        actions = self.env["ir.actions.act_window"].search([("res_model", "=", "cmc.cvr.curve")])
        self.assertTrue(
            actions.filtered(lambda a: "graph" in (a.view_mode or "") or a.view_id == graph or graph in a.view_ids.view_id),
            "no window action shows the break-even chart (view_cmc_cvr_curve_graph)",
        )


@tagged("post_install", "-at_install")
class TestFixC3DecisionDashboard(DashboardCase):
    _login = "dash_dc_c3_user"

    @classmethod
    def _typed(cls, day, decision_type, **figures):
        decision = cls.env["cmc.decision"].create({
            "name": "C3 %s %s" % (decision_type, day), "company_id": cls.company.id, "date": day,
            "decision_type": decision_type,
        })
        decision.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done", **figures})
        return decision

    def test_f08_decision_card_ignores_mix(self):
        # F08: a Mix writes neither differential nor verdict: the card shows the latest decision WITH a verdict
        self._typed("2026-03-10", "generic", differential=500.0, verdict="alternative")
        self._typed("2026-05-10", "mix", mix_result=999.0)
        card = self._item(self._data(), "cards", DECISION)
        self.assertRawIn(500.0, card)

    def test_f08_decision_card_period_rule(self):
        # F08 / AD-123 / K1: only a decision of another year -> shown, but flagged out of period
        self._typed("2025-03-10", "generic", differential=500.0, verdict="alternative")
        card = self._item(self._data(), "cards", DECISION)
        self.assertEqual(card.get("scope"), "out_of_period")

    def test_f08_decision_card_as_cmc_user(self):
        # F08 / K1: the CMC user sees the in-period decision, not a newer-id one of another year
        self._typed("2026-03-10", "generic", differential=500.0, verdict="alternative")
        self._typed("2025-11-10", "generic", differential=-70.0, verdict="current")
        card = self._item(self._data(user=self.user), "cards", DECISION)
        self.assertEqual(card.get("scope"), "period")
        self.assertRawIn(500.0, card)

    def test_f06_cvr_card_na_without_breakeven(self):
        # F06: no break-even -> the card states "n.d." (raw None) for break-even AND margin of safety
        self.env["cmc.cvr.analysis"].create({
            "name": "C3 CVR no bep", "company_id": self.company.id, "mode": "simulazione",
            "date_from": "2026-01-01", "date_to": "2026-12-31", "price_unit": 4.0, "variable_unit": 5.0,
            "fixed_cost": 1000.0, "volume": 100.0,
        })
        card = self._item(self._data(), "cards", CVR)
        self.assertEqual([f["raw"] for f in card["figures"]], [None, None])


@tagged("post_install", "-at_install")
class TestFixC3DecisionAccess(Wp10Case):
    def test_f30_outsider_cannot_create_activity(self):
        # F30 role guard: a plain internal user cannot add activities (holder_ref or not)
        decision = self._decision("generic")
        outsider = new_test_user(self.env, login="c3_dc_outsider", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.env["cmc.decision.activity"].with_user(outsider).create({
                "decision_id": decision.id, "name": "x", "holder_model": self.c_machining._name,
                "holder_id": self.c_machining.id, "driver_id": self.mh.id,
            })
