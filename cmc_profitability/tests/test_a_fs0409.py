"""FS-0409 - whale curve and profitability quadrants on the ten customers of par. 8.1 and on the products of GAME Company.

CONTRACT in ``a5_common`` (part 6). ``test_oracle_…``: green before the lot, on the layered method of FS-0312.
"""

from pathlib import Path

import polib
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from .a5_common import A5_DAY, CURVE, PORTFOLIO, A5Case, K, PortfolioCase

MSG_THRESHOLD = "Enter the value of the threshold."
MSG_NO_PROFIT = "Total profit ≤ 0: the percentages of the profit are not meaningful."
MSG_NOT_CONFIRMED = "Run not confirmed: the values can change."
MSG_NOTE = "Information is not a decision: no action on the customers is automatic."
ITALIAN = {
    MSG_THRESHOLD: "Indica il valore della soglia.",
    MSG_NO_PROFIT: "Utile totale ≤ 0: le percentuali sull'utile non sono significative.",
    MSG_NOT_CONFIRMED: "Elaborazione non confermata: i valori possono cambiare.",
}
THRESHOLDS = ("threshold_kind", "threshold_margin_pct", "threshold_cost_pct")
COMPANY_THRESHOLDS = ("cmc_profit_threshold_kind", "cmc_profit_threshold_margin", "cmc_profit_threshold_cost")
MEDIAN = {"passive": ["C01", "C03", "C04"], "carriage": ["C02", "C06"], "bargain": ["C05", "C07"], "aggressive": ["C08", "C09", "C10"]}
FIXED = {"passive": ["C01", "C04"], "carriage": ["C02", "C06"], "bargain": ["C03", "C05"], "aggressive": ["C07", "C08", "C09", "C10"]}


@tagged("post_install", "-at_install")
class TestFs0409Curve(PortfolioCase):
    def test_oracle_curve_layered(self):
        # FS-0312, unchanged: cumulated on the operating profit (646 - 400 = 246), one arrival point, no step
        run = self._portfolio_run("layered")
        self.assertRecordValues(run, [{"whale_total": 646.0 * K, "whale_peak": 1180.0 * K, "whale_unrealized": 534.0 * K}])
        self.assertAlmostEqual(self._customer(run, self.partners["C01"]).cumulative_profit_pct, 600 / 2.46, places=2)
        points = run._cmc_whale_points()
        self.assertEqual(len(points), 11)
        self.assertEqual((points[-1]["partner_id"], points[-1]["cumulative_profit"], points[-1]["pct"]), (False, 246.0 * K, 100.0))

    def test_ac01_order_and_total(self):
        # FS-0409 AC-01: the ten customers from the best to the worst, down to 646
        run = self._portfolio_run().with_user(self.direction)
        rows = run.customer_ids.filtered("rank").sorted("rank")
        self.assertEqual(rows.mapped("partner_id.name"), CURVE)
        self.assertEqual([row.cumulative_profit / K for row in rows], [600, 780, 960, 1050, 1120, 1180, 1160, 1080, 926, 646])

    def test_ac02_same_profit_more_revenue_first(self):
        # FS-0409 AC-02: C03 and C04 both make 180: C03 sells 1,500 against 900. A rule of the order, so of both methods
        for method in ("layered", "abc"):
            with self.subTest(method=method):
                rows = self._a5_rows(self._portfolio_run(method), ["C03", "C04"])
                self.assertEqual(rows.mapped("rank"), [2, 3])

    def test_ac03_peak_and_losses(self):
        # FS-0409 AC-03: peak 1,180 = 182.7 % at the sixth customer; four customers lose 534
        self._need("cmc.profit.run", "whale_peak_pct", "whale_peak_rank", "loss_count", "loss_amount")
        run = self._portfolio_run().with_user(self.direction)
        self.assertRecordValues(run, [{"whale_peak": 1180.0 * K, "whale_peak_rank": 6, "loss_count": 4, "loss_amount": -534.0 * K}])
        self.assertAlmostEqual(run.whale_peak_pct, 182.66, places=2)
        percents = [round(row.cumulative_profit_pct, 1) for row in self._a5_rows(run)]
        # the spec prints 162.5 for 1,050 / 646 = 162.54 and 143.3 for 926 / 646 = 143.34
        self.assertEqual(percents, [92.9, 120.7, 148.6, 162.5, 173.4, 182.7, 179.6, 167.2, 143.3, 100.0])

    def test_ac03_share_of_customers_and_revenue(self):
        # FS-0409 par. 5.1: share of customers and of revenue at every point: 60 % of the customers at the peak, 31.7 % of revenue at the second
        self._need("cmc.profit.customer", "cumulative_revenue_pct", "cumulative_count_pct")
        rows = self._a5_rows(self._portfolio_run().with_user(self.direction))
        self.assertAlmostEqual(rows[5].cumulative_count_pct, 60.0, places=2)
        self.assertAlmostEqual(rows[1].cumulative_revenue_pct, 3900 / 123, places=2)
        self.assertAlmostEqual(rows[9].cumulative_revenue_pct, 100.0, places=2)
        self.assertAlmostEqual(rows[9].cumulative_count_pct, 100.0, places=2)

    def test_curve_company_costs_are_steps(self):
        # FS-0409 par. 11: structure and unused capacity are steps of their own after the last customer (646), never inside one
        points = self._portfolio_run().with_user(self.direction)._cmc_whale_points()
        self.assertEqual([point["step"] for point in points], [False] * 10 + ["business_sustaining_cost", "unused_capacity_cost"])
        self.assertAlmostEqual(points[9]["pct"], 100.0, places=2)
        self.assertEqual([(step["amount"], step["cumulative_profit"]) for step in points[10:]], [(-400.0 * K, 246.0 * K), (-146.0 * K, 100.0 * K)])

    def test_curve_warns_until_confirmed(self):
        # FS-0409 par. 7.2: a run not confirmed says so; the note at the foot is always there
        run = self._portfolio_run()
        payload = run.with_user(self.direction).cmc_whale_json
        self.assertEqual(payload.get("warning"), MSG_NOT_CONFIRMED)
        self.assertEqual(payload.get("note"), MSG_NOTE)
        self.assertFalse(payload.get("message"))
        run.with_user(self.controller).action_cmc_confirm()
        run.invalidate_recordset(["cmc_whale_json"])
        self.assertFalse(run.with_user(self.direction).cmc_whale_json["warning"])

    def test_ac09_total_not_positive(self):
        # FS-0409 AC-09: a total of -50: amounts only and the message; the amounts keep the shape of the curve
        self._need("cmc.profit.run", "whale_peak_pct")
        run = self._portfolio_run(abc=self._a5_more_service(C10=696)).with_user(self.direction)
        self.assertAlmostEqual(run.whale_total, -50.0 * K, places=2)
        points = run._cmc_whale_points()
        self.assertEqual({point["pct"] for point in points}, {False})
        self.assertAlmostEqual(points[9]["cumulative_profit"], -50.0 * K, places=2)
        self.assertAlmostEqual(run.whale_peak, 1180.0 * K, places=2)
        self.assertAlmostEqual(run.whale_peak_pct, 0.0)
        self.assertEqual(set(self._a5_rows(run).mapped("cumulative_profit_pct")), {0.0})
        payload = run.cmc_whale_json
        self.assertEqual(payload.get("message"), MSG_NO_PROFIT)
        self.assertFalse(any(row["pct"] for row in payload["rows"]))

    def test_responsible_cannot_derive_the_company(self):
        # FS-0409 par. 3: his customers only, and no cumulative share: a revenue over its share is the revenue of the company
        self._need("cmc.profit.customer", "cumulative_revenue_pct", "cumulative_count_pct")
        web = self._a5_value("channel", "Web", "A5WEB")
        self.partners["C10"].cmc_attribute_value_ids = [Command.link(web.id)]
        run = self._portfolio_run()
        self.env["cmc.responsibility.center"].create({
            "name": "Web sales", "owner_id": self.responsible.id, "company_id": self.company.id, "profit_channel_ids": [Command.set(web.ids)],
        })
        self.env.invalidate_all()
        row = self.env(user=self.responsible, su=False)["cmc.profit.customer"].search([("run_id", "=", run.id)])
        self.assertEqual(row.partner_id, self.partners["C10"])
        self.assertAlmostEqual(row.customer_profit, -280.0 * K, places=2)
        self.assertIn("discount", (row.suggested_actions or "").lower())
        for fname in ("cumulative_revenue_pct", "cumulative_count_pct"):
            with self.subTest(field=fname), self.assertRaises(AccessError):
                row.read([fname])


@tagged("post_install", "-at_install")
class TestFs0409ProductCurve(A5Case):
    def test_ac04_products_and_structure(self):
        # FS-0409 AC-04 (GAME): 114.83 % and 149.88 % of 4,000,000, then the structure alone brings the curve back to 100 %
        game = self._e_game()
        cap, glass = (self.env["product.product"].browse(obj.res_id) for obj in (game.cap, game.glass))
        self._invoice(self._a5_partner("Music shop"), [(cap, 900000, 60.0, 0.0), (glass, 1100000, 60.0, 0.0)], A5_DAY)
        abc = self.env["cmc.abc.run"].create(self._e_game_run_vals(game))
        abc.action_compute()
        abc.with_user(self.controller).action_cmc_confirm()
        run = self._a5_run(abc).with_user(self.direction)
        points = run._cmc_whale_points("product")
        self.assertEqual([(point["product_id"], point["step"]) for point in points], [(cap.id, False), (glass.id, False), (False, "business_sustaining_cost")])
        # why deltas: the odd cents of the ABC engine, and 149.875 rounds either way
        for point, cumulative, pct in zip(points, (4593091.73, 5995000.0, 4000000.0), (114.83, 149.88, 100.0)):
            self.assertAlmostEqual(point["cumulative_profit"], cumulative, delta=0.02)
            self.assertAlmostEqual(point["pct"], pct, delta=0.006)
        self.assertAlmostEqual(points[2]["amount"], -1995000.0, places=2)
        self.assertAlmostEqual(self._product(run, cap).cumulative_profit_pct, 114.83, places=2)
        self._need("cmc.profit.run", "cmc_product_whale_json")
        self.assertEqual(len(run.cmc_product_whale_json["rows"]), 3)


@tagged("post_install", "-at_install")
class TestFs0409Quadrants(PortfolioCase):
    def _need_thresholds(self):
        self._need("cmc.profit.run", *THRESHOLDS)
        self._need("res.company", *COMPANY_THRESHOLDS)

    def test_oracle_average_layered(self):
        # FS-0312, unchanged: weighted averages of the portfolio (26.93 % and 21.67 %) for who configures nothing
        run = self._portfolio_run("layered")
        self.assertAlmostEqual(run.quadrant_margin_threshold, 3312 / 123, places=2)
        self.assertAlmostEqual(run.quadrant_cost_threshold, 2666 / 123, places=2)
        self.assertEqual(self._a5_quadrants(run), {
            "passive": ["C01", "C04"], "carriage": ["C02", "C06"], "bargain": ["C03", "C05"], "aggressive": ["C07", "C08", "C09", "C10"],
        })

    def test_ac05_medians(self):
        # FS-0409 AC-05: medians 21.0 % and 24.5 %, the default of the ABC method
        self._need_thresholds()
        run = self._portfolio_run().with_user(self.direction)
        self.assertEqual(run.threshold_kind, "median")
        self.assertAlmostEqual(run.quadrant_margin_threshold, 21.0, places=2)
        self.assertAlmostEqual(run.quadrant_cost_threshold, 24.5, places=2)
        self.assertEqual(self._a5_quadrants(run), MEDIAN)

    def test_ac06_the_worst_customer(self):
        # FS-0409 AC-06: from the matrix to C10: its statement and what to do with an aggressive customer, drop it last
        self._need("cmc.profit.customer", "suggested_actions")
        rows = self._portfolio_run().customer_ids.with_user(self.direction)
        worst = rows.filtered(lambda row: row.partner_id == self.partners["C10"])
        self.assertRecordValues(worst, [{
            "quadrant": "aggressive", "revenue": 2000.0 * K, "product_margin": 360.0 * K, "cost_to_serve": -640.0 * K, "customer_profit": -280.0 * K,
        }])
        actions = worst.suggested_actions.lower()
        for word in ("processes", "bill of activities", "menu", "discount", "last"):
            self.assertIn(word, actions)
        self.assertEqual(len({row.suggested_actions for row in rows if row.quadrant}), 4, "one text per quadrant")
        view = self.env.ref("cmc_profitability.view_cmc_profit_customer_form")
        arch = etree.fromstring(rows.get_view(view.id, "form")["arch"])
        self.assertLessEqual({"suggested_actions", "activity_line_ids", "product_margin", "cost_to_serve"}, {node.get("name") for node in arch.iter("field")})
        self.assertTrue(self.env.ref("cmc_profitability.action_cmc_profit_quadrant").view_mode.endswith("form"), "a row of the matrix opens")

    def test_ac07_fixed_thresholds(self):
        # FS-0409 AC-07: the Controller fixes 30 % and 20 % on a confirmed run: the matrix follows, no figure moves
        self._need_thresholds()
        run = self._portfolio_run()
        run.with_user(self.controller).action_cmc_confirm()
        run.with_user(self.controller).write({"threshold_kind": "fixed", "threshold_margin_pct": 30.0, "threshold_cost_pct": 20.0})
        self.env.flush_all()
        self.env.invalidate_all()
        run = run.with_user(self.direction)
        self.assertEqual(self._a5_quadrants(run), FIXED)
        self.assertRecordValues(run, [{
            "state": "done", "cmc_confirmed": True, "whale_total": 646.0 * K, "quadrant_margin_threshold": 30.0, "quadrant_cost_threshold": 20.0,
        }])

    def test_a_value_on_the_threshold_is_high(self):
        # FS-0409 par. 11: C02 has exactly 35 % and 30 %: both on the high side
        self._need_thresholds()
        run = self._portfolio_run(user=self.controller, threshold_kind="fixed", threshold_margin_pct=35.0, threshold_cost_pct=30.0)
        self.assertEqual(self._customer(run, self.partners["C02"]).quadrant, "carriage")

    def test_thresholds_of_the_company(self):
        # FS-0409 US-04: set once in the settings, proposed to every new run whatever the method, so that the periods compare
        self._need_thresholds()
        self.company.write(dict(zip(COMPANY_THRESHOLDS, ("fixed", 30.0, 20.0))))
        for method in ("layered", "abc"):
            with self.subTest(method=method):
                run = self._portfolio_run(method)
                self.assertRecordValues(run, [dict(zip(THRESHOLDS, ("fixed", 30.0, 20.0)))])
                self.assertEqual(self._a5_quadrants(run), FIXED)

    def test_only_the_controller_sets_the_thresholds(self):
        # FS-0409 par. 3: configuration of the Controller: the Analyst and the Direction read it
        self._need_thresholds()
        run = self._portfolio_run()
        vals = {"threshold_kind": "fixed", "threshold_margin_pct": 30.0, "threshold_cost_pct": 20.0}
        for user in (self.analyst, self.direction):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                run.with_user(user).write(vals)
        with self.assertRaises(AccessError):
            self._portfolio_run(compute=False, **vals)
        self.assertEqual(run.with_user(self.analyst).read(["threshold_kind"])[0]["threshold_kind"], "median")

    def test_ac08_fixed_without_a_value(self):
        # FS-0409 AC-08: a fixed threshold without its value is refused, on the run and in the settings
        self._need_thresholds()
        run = self._portfolio_run()
        for vals in ({}, {"threshold_margin_pct": 30.0}, {"threshold_cost_pct": 20.0}):
            with self.subTest(vals=vals), self._refused(ValidationError, MSG_THRESHOLD):
                run.with_user(self.controller).write({"threshold_kind": "fixed", **vals})
        with self._refused(ValidationError, MSG_THRESHOLD):
            self.company.cmc_profit_threshold_kind = "fixed"

    def _idle_customer_run(self, method):
        """C11: 5 of cost to serve and nothing sold."""
        self.partners["C11"] = self._a5_partner("C11")
        return self._portfolio_run(method, self._a5_more_service(C11=5))

    def test_oracle_customer_without_revenue_layered(self):
        # FS-0312 7.2, unchanged: served and nothing sold is aggressive
        run = self._idle_customer_run("layered")
        self.assertEqual(self._customer(run, self.partners["C11"]).quadrant, "aggressive")

    def test_ac10_customer_without_revenue(self):
        # FS-0409 AC-10: out of the quadrants and of the medians, listed apart; its loss stays on the curve
        self._need("cmc.profit.run", "loss_count")
        run = self._idle_customer_run("abc")
        self.assertEqual(self._a5_quadrants(run), {**MEDIAN, "no_revenue": ["C11"]})
        self.assertAlmostEqual(run.quadrant_margin_threshold, 21.0, places=2)
        self.assertAlmostEqual(run.quadrant_cost_threshold, 24.5, places=2)
        row = self._customer(run, self.partners["C11"])
        self.assertEqual(dict(row._fields["quadrant"]._description_selection(self.env))[row.quadrant], "Without revenue")
        self.assertFalse(row.suggested_actions)
        self.assertRecordValues(run, [{"loss_count": 5, "whale_total": 641.0 * K}])

    def test_portfolio_is_the_one_of_the_spec(self):
        # guard: the case adds up to the totals of par. 8.1
        self.assertEqual([sum(column) for column in zip(*PORTFOLIO.values())], [12300, 3312, 2666])

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0409 par. 11, read from the catalogue
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in {**ITALIAN, "Without revenue": "Senza ricavi"}.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)
