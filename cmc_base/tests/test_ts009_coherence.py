"""TS-009 — the dashboard figures coincide with the detail reports, in the company currency.

T1: «the numbers of the dashboards must coincide with the detail statements (no divergence between dashboard
and cost analysis matrix)». A REAL closing is computed (not the forced results of the dashboard contract
tests), then the dashboard of the same month is read as a controlling user and compared with the matrix.
T6: «amounts and totals respect the company currency». A company in JPY (rounding 1) closes a cost that
does not divide evenly: every figure is a whole yen, the total is conserved and the dashboard speaks yen.
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import formatLang

from .test_dashboard_contract import by_key

JUNE = {"kind": "month", "ref": "2026-06-15"}


class CoherenceCase(TransactionCase):
    """An isolated company in `CURRENCY`, centers on the root plan, a controlling user, a real closing."""

    CURRENCY = "base.EUR"
    # why: the running period is capped at today; a fixed clock keeps June 2026 a closed month
    freeze_time = _freeze_time("2026-12-31 12:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls.env.ref(cls.CURRENCY)
        cls.currency.active = True
        cls.company = cls.env["res.company"].create({"name": "CMC TS-009 %s" % cls.currency.name, "currency_id": cls.currency.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.AL = cls.env["account.analytic.line"]
        cls.plan = (
            cls.env["account.analytic.plan"]
            .search([("parent_id", "=", False)])
            .filtered(lambda p: p._column_name() == "account_id")[:1]
        )
        cls.cmc_user = new_test_user(
            cls.env,
            login="cmc_ts009_%s" % cls.currency.name.lower(),
            groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id,
            company_ids=[(6, 0, cls.company.ids)],
        )
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "Hours", "code": "TS9H", "company_id": cls.company.id})

    @classmethod
    def _center(cls, name, center_type):
        return cls.env["account.analytic.account"].create(
            {"name": name, "plan_id": cls.plan.id, "cmc_center_type": center_type, "company_id": cls.company.id}
        )

    @classmethod
    def _element(cls, name, code):
        return cls.env["cmc.cost.element"].create({"name": name, "code": code, "company_id": cls.company.id})

    @classmethod
    def _cost(cls, center, cost, element, behavior="fixed"):
        """`cost` is the positive magnitude, stored negative (AD-005); `behavior=False` leaves it unclassified."""
        return cls.AL.create({
            "name": "ts009 cost", "account_id": center.id, "amount": -cost, "date": date(2026, 6, 15),
            "company_id": cls.company.id, "cmc_behavior": behavior, "cmc_cost_element_id": element.id,
        })

    @classmethod
    def _service(cls, provider, receiver, qty):
        cls.env["cmc.center.service"].create({
            "provider_id": provider.id, "receiver_id": receiver.id, "driver_id": cls.driver.id,
            "quantity": qty, "company_id": cls.company.id,
        })

    @classmethod
    def _close_june(cls):
        run = cls.env["cmc.closing.run"].create({
            "name": "June closing", "method": "direct", "company_id": cls.company.id,
            "date_from": date(2026, 6, 1), "date_to": date(2026, 6, 30),
        })
        run.action_compute()
        return run

    def _dash(self, period=JUNE):
        cockpit = self.env["cmc.cockpit"].with_user(self.cmc_user).with_context(allowed_company_ids=[self.company.id])
        return cockpit.get_dashboard_data(period)

    def _matrix(self, state):
        return self.closing.cost_analysis_ids.filtered(lambda line: line.state == state)


@tagged("post_install", "-at_install")
class TestTs009DashboardMatchesMatrix(CoherenceCase):
    """TS-009 T1 — dashboard of June = cost analysis matrix of the June closing.

    Maintenance (auxiliary) 3.600 labour, serves Z and Y 60 h each; Z 1.000 materials; Y 600 materials and
    150 of sundry cost without behavior (unclassified: in the matrix, out of the dashboard total, in the
    dashboard alert). Matrix total 5.350 = dashboard 5.200 classified + 150 unclassified."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_lab = cls._element("TS9 labour", "TS9LAB")
        cls.el_mat = cls._element("TS9 materials", "TS9MAT")
        cls.el_misc = cls._element("TS9 sundry", "TS9MISC")
        cls.maint = cls._center("TS9 Maintenance", "auxiliary")
        cls.z = cls._center("TS9 Assembly Z", "final")
        cls.y = cls._center("TS9 Assembly Y", "final")
        cls._cost(cls.maint, 3600.0, cls.el_lab)
        cls._cost(cls.z, 1000.0, cls.el_mat)
        cls._cost(cls.y, 600.0, cls.el_mat, behavior="variable")
        cls._cost(cls.y, 150.0, cls.el_misc, behavior=False)
        cls._service(cls.maint, cls.z, 60)
        cls._service(cls.maint, cls.y, 60)
        cls.closing = cls._close_june()

    def test_t1_fixture_matrix(self):
        # the matrix the dashboard is compared with: pre 5.350, conserved post, maintenance emptied
        self.assertAlmostEqual(sum(self._matrix("pre").mapped("amount")), 5350.0)
        self.assertAlmostEqual(sum(self._matrix("post").mapped("amount")), 5350.0)
        self.assertAlmostEqual(sum(self._matrix("post").filtered(lambda line: line.center_id == self.maint).mapped("amount")), 0.0)

    def test_t1_booked_costs_plus_unclassified_equal_matrix_total(self):
        dash = self._dash()
        kpi = by_key(dash["kpis"], "base.cost")
        alert = by_key(dash["alerts"], "base.unclassified")
        self.assertTrue(kpi and alert, "the June dashboard shows the booked costs and the unclassified alert")
        self.assertAlmostEqual(kpi["raw"], 5200.0)
        self.assertEqual(alert["count"], 1)
        self.assertAlmostEqual(alert["amount"], 150.0)
        self.assertAlmostEqual(kpi["raw"] + alert["amount"], sum(self._matrix("pre").mapped("amount")))
        self.assertAlmostEqual(kpi["raw"] + alert["amount"], sum(self._matrix("post").mapped("amount")))

    def test_t1_costs_by_nature_equal_matrix_by_element(self):
        chart = by_key(self._dash()["charts"], "base.cost_by_element")
        self.assertTrue(chart, "the June dashboard shows the costs by nature")
        shown = dict(zip(chart["labels"], chart["datasets"][0]["data"]))
        pre = self._matrix("pre")
        for element in self.el_lab | self.el_mat:
            with self.subTest(element=element.name):
                self.assertAlmostEqual(shown[element.display_name], sum(pre.filtered(lambda line, e=element: line.element_id == e).mapped("amount")))
        self.assertNotIn(self.el_misc.display_name, shown, "an unclassified line has no bar: it is in the alert")

    # ---- RN-001: the dashboard reads the costs of the centers, like the matrix; the rest is an alert apart

    def _recompute(self):
        self.closing.action_reset_to_draft()
        self.closing.action_compute()

    def _figures(self):
        dash = self._dash()
        alerts = {alert["key"]: alert for alert in dash["alerts"]}
        return by_key(dash["kpis"], "base.cost")["raw"], alerts

    def test_t1_cost_outside_centers_is_an_alert_apart(self):
        # a classified cost on an analytic account that is NOT a center (a project account): 500
        project = self.env["account.analytic.account"].create(
            {"name": "TS9 project, not a center", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        outside = self._cost(project, 500.0, self.el_mat)
        self._recompute()
        booked, alerts = self._figures()
        self.assertAlmostEqual(booked, 5200.0, msg="the booked costs are the costs of the centers")
        self.assertAlmostEqual(booked + alerts["base.unclassified"]["amount"], sum(self._matrix("pre").mapped("amount")))
        alert = alerts.get("base.outside_centers")
        self.assertTrue(alert, "a cost outside the centers is shown apart, not dropped")
        self.assertEqual((alert["count"], alert["amount"], alert["severity"]), (1, 500.0, "info"))
        # the alert opens exactly that line, for the controlling user
        lines = self.env["account.analytic.line"].with_user(self.cmc_user).search(alert["domain"])
        self.assertEqual(lines, outside)

    def test_t1_unclassified_cost_outside_centers_counted_once(self):
        # an unclassified cost outside the centers is in the outside alert only, not also in the unclassified one
        project = self.env["account.analytic.account"].create(
            {"name": "TS9 project 2", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        self._cost(project, 70.0, self.el_misc, behavior=False)
        booked, alerts = self._figures()
        self.assertAlmostEqual(booked, 5200.0)
        self.assertEqual((alerts["base.unclassified"]["count"], alerts["base.unclassified"]["amount"]), (1, 150.0))
        self.assertEqual((alerts["base.outside_centers"]["count"], alerts["base.outside_centers"]["amount"]), (1, 70.0))

    def test_t1_center_on_another_plan_is_a_center(self):
        # the center may sit on any root plan: a line with a project in the default column and a center in
        # another plan column belongs to the center, for the dashboard as for the matrix
        roots = self.env["account.analytic.plan"].search([("parent_id", "=", False)])
        plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or self.env["account.analytic.plan"].create(
            {"name": "TS9 alt plan"}
        )
        center_alt = self.env["account.analytic.account"].create(
            {"name": "TS9 Assembly W", "plan_id": plan_alt.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        project = self.env["account.analytic.account"].create(
            {"name": "TS9 project 3", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        line = self._cost(project, 400.0, self.el_mat)
        line[plan_alt._column_name()] = center_alt
        self._recompute()
        booked, alerts = self._figures()
        self.assertAlmostEqual(booked, 5600.0)
        self.assertNotIn("base.outside_centers", alerts)
        self.assertAlmostEqual(booked + alerts["base.unclassified"]["amount"], sum(self._matrix("pre").mapped("amount")))

    def test_t1_cockpit_booked_costs_equal_matrix_rn002(self):
        # RN-002 (ronin): the cockpit shows a "Booked Costs" figure too. It is the cost base of the centers,
        # unclassified document cost included (AD-005), i.e. the matrix total: a cost outside the centers must
        # not enter it, or the cockpit and the matrix diverge again
        project = self.env["account.analytic.account"].create(
            {"name": "TS9 project 4", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        self._cost(project, 500.0, self.el_mat)
        data = self.env["cmc.cockpit"].with_user(self.cmc_user).with_context(allowed_company_ids=[self.company.id]).get_cockpit_data()
        pre = self._matrix("pre")
        cockpit_cost = next(kpi for kpi in data["kpis"] if kpi["key"] == "cost")
        self.assertEqual(cockpit_cost["value"], formatLang(self.env, sum(pre.mapped("amount")), currency_obj=self.currency))
        by_element = {}
        for line in pre:
            by_element[line.element_id.display_name] = by_element.get(line.element_id.display_name, 0.0) + line.amount
        self.assertEqual(dict(zip(data["chart"]["labels"], data["chart"]["values"])), by_element)

    def test_t1_period_center_is_a_center_of_the_matrix(self):
        # a period center (TS-006) is a center: its cost is booked, not an anomaly. Since FS-0202 (DL-256) it has its
        # column in the matrix, where it stays as it is: the closing neither empties it nor charges it
        period_center = self.env["account.analytic.account"].create(
            {"name": "TS9 Sales", "plan_id": self.plan.id, "cmc_is_period": True, "company_id": self.company.id}
        )
        self._cost(period_center, 300.0, self.el_misc)
        self._recompute()
        booked, alerts = self._figures()
        self.assertAlmostEqual(booked, 5500.0)
        self.assertNotIn("base.outside_centers", alerts)
        matrix = sum(self._matrix("pre").mapped("amount"))
        self.assertAlmostEqual(booked + alerts["base.unclassified"]["amount"], matrix)
        self.assertAlmostEqual(sum(self._matrix("post").filtered(lambda line: line.center_id == period_center).mapped("amount")), 300.0)

    def test_t1_closing_card_equals_closing_lines(self):
        card = by_key(self._dash()["cards"], "base.closing")
        self.assertTrue(card, "the June dashboard shows the closing card")
        self.assertEqual(card["scope"], "period")
        figures = {figure["key"]: figure["raw"] for figure in card["figures"]}
        lines = self.closing.line_ids
        self.assertAlmostEqual(figures["base.closing.distributed"], sum(lines.mapped("cost_distributed")))
        self.assertAlmostEqual(figures["base.closing.distributed"], 3600.0)
        # what the auxiliary distributed is what the finals absorbed as reallocation in the matrix
        ribalt = self.env.ref("cmc_base.cost_element_ribaltamento")
        absorbed = sum(self._matrix("post").filtered(lambda line: line.element_id == ribalt).mapped("amount"))
        self.assertAlmostEqual(figures["base.closing.distributed"], absorbed)
        self.assertAlmostEqual(figures["base.closing.residual"], 0.0)
        self.assertFalse(by_key(self._dash()["alerts"], "base.residual"), "nothing left on the auxiliary: no residual alert")


@tagged("post_install", "-at_install")
class TestTs009CompanyCurrency(CoherenceCase):
    """TS-009 T6 — a company in JPY (no decimals): Maintenance 1.000 ¥ serves three finals equally.

    In EUR the split would be 333,33 / 333,33 / 333,34; in yen it must be whole: 334 / 333 / 333 (largest
    remainder on the company currency rounding), total 1.000 conserved in closing, matrix and dashboard."""

    CURRENCY = "base.JPY"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.el_lab = cls._element("TS9 JPY labour", "TS9JLAB")
        cls.maint = cls._center("TS9 JPY Maintenance", "auxiliary")
        cls.finals = cls._center("TS9 JPY F1", "final") | cls._center("TS9 JPY F2", "final") | cls._center("TS9 JPY F3", "final")
        cls._cost(cls.maint, 1000.0, cls.el_lab)
        for final in cls.finals:
            cls._service(cls.maint, final, 10)
        cls.closing = cls._close_june()

    def _received(self):
        lines = self.closing.line_ids
        return [lines.filtered(lambda line, f=final: line.center_id == f).cost_received for final in self.finals]

    def test_t6_fixture_currency_has_no_decimals(self):
        self.assertEqual(self.currency.rounding, 1.0)
        self.assertEqual(self.closing.currency_id, self.currency)
        self.assertEqual(self.closing.line_ids.currency_id, self.currency)
        self.assertEqual(self.closing.cost_analysis_ids.currency_id, self.currency)

    def test_t6_closing_rounds_to_whole_yen_and_conserves(self):
        received = self._received()
        self.assertEqual(sorted(received), [333.0, 333.0, 334.0])
        self.assertEqual(sum(received), 1000.0)
        for line in self.closing.line_ids:
            with self.subTest(center=line.center_id.name):
                for field in ("cost_initial", "cost_received", "cost_distributed", "cost_residual"):
                    self.assertTrue(self.currency.is_zero(line[field] - round(line[field])), "%s is not whole yen" % field)

    def test_t6_matrix_in_whole_yen_and_conserved(self):
        for state in ("pre", "post"):
            with self.subTest(state=state):
                amounts = self._matrix(state).mapped("amount")
                self.assertEqual(sum(amounts), 1000.0)
                self.assertTrue(all(self.currency.is_zero(a - round(a)) for a in amounts))

    def test_t6_dashboard_speaks_company_currency(self):
        dash = self._dash()
        kpi = by_key(dash["kpis"], "base.cost")
        self.assertEqual(kpi["raw"], 1000.0)
        self.assertIn(self.currency.symbol, kpi["value_full"])
        self.assertNotIn("€", kpi["value_full"])
        figures = {figure["key"]: figure for figure in by_key(dash["cards"], "base.closing")["figures"]}
        self.assertEqual(figures["base.closing.distributed"]["raw"], 1000.0)
        self.assertIn(self.currency.symbol, figures["base.closing.distributed"]["value"])
