"""Fix pre-corso, corsia B2 - cost base and semi-variable split (K3 / AD-124, M01, K4 / AD-126, M08).

CONTRACT (DISPATCH_fix.md par. 1)
- K3: ``account.account._cmc_cost_groups`` always applies ``account.analytic.line._cmc_cost_base_domain()``
  (a positive unclassified line is revenue, not a cost reduction); ``cmc.cost.function._cmc_history`` too.
  With cmc_account installed the GL account type decides: a vendor refund (expense account) stays a cost.
- M01: report ``cmc.center.cost.report`` = cost base of CMC centers only (type set or period center).
- K4: ``cmc.cost.function._cmc_split_semi_variable(rows, company)`` (api.model), rows of
  ``(center, element, month, cost)`` -> ``{"split": {(center.id, element.id or False, month):
  {"fixed", "variable", "driver_id"}}, "warning": str | False}``; function looked up on (center, element) then
  (center, no element); Q = actual facts (``version_id`` empty) of (center, driver, month);
  semi_variable/variable: variable = v*Q, fixed = rest; step: fixed = _cmc_evaluate(Q), variable = rest (no clip);
  fixed: all fixed; no function or no step covering Q: all fixed, driver False, warning naming the centers.
  1 search on the functions + 1 _read_group on the quantities, whatever the number of rows.
- M08: ``cmc.cost.function.action_cmc_evaluate_quantity()`` opens the transient ``cmc.cost.function.evaluate``
  (``function_id``, ``quantity``, ``amount`` = ``_cmc_evaluate(quantity)``, ``range_warning``).

Hand-computed (March 2031, driver H):
  A/E   semi K 500 v 5,   Q 100, cost 1500 -> variable 500, fixed 1000
  A/E2  center-level semi K 0 v 2 (fallback), cost 1000 -> variable 200, fixed 800
  B     step [0,100) 800 [100,200) 1200, Q 150, cost 1500 -> fixed 1200, variable 300; cost 1000 -> variable -200
  C     fixed, cost 900 -> fixed 900
  D     variable v 3, Q 100, cost 700 -> variable 300, fixed 400
  N     no function, cost 400 -> fixed 400 + warning
  S     step [0,10) only, Q 50, cost 250 -> no step covers Q: fixed 250 + warning
"""

from datetime import date

from odoo.tests.common import TransactionCase, new_test_user, tagged

MARCH = date(2031, 3, 1)


class _B2CostCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AA = cls.env["account.analytic.account"]
        cls.AL = cls.env["account.analytic.line"]
        cls.company = cls.env["res.company"].create({"name": "B2 Costs Co"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.driver = cls.env["cmc.cost.driver"].create(
            {"name": "B2 hours", "code": "B2C_H", "company_id": cls.company.id}
        )
        cls.element = cls.env["cmc.cost.element"].create({"name": "B2 energy", "code": "B2C_E", "company_id": cls.company.id})
        cls.element_2 = cls.env["cmc.cost.element"].create({"name": "B2 rent", "code": "B2C_E2", "company_id": cls.company.id})
        cls.cmc_user = new_test_user(
            cls.env, login="b2_costs_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    @classmethod
    def _center(cls, name, ctype="final", **kw):
        return cls.AA.create({"name": name, "plan_id": cls.plan.id, "cmc_center_type": ctype,
                              "company_id": cls.company.id, **kw})

    @classmethod
    def _line(cls, center, amount, day=date(2031, 3, 10), **kw):
        return cls.AL.with_company(cls.company).create(
            {"name": "b2 line", "account_id": center.id, "amount": amount, "date": day, "company_id": cls.company.id, **kw}
        )

    @classmethod
    def _fact(cls, center, qty, day=MARCH):
        return cls.env["cmc.measure.quantity"].with_company(cls.company).create(
            {"driver_id": cls.driver.id, "center_id": center.id, "date": day, "quantity": qty, "company_id": cls.company.id}
        )

    @classmethod
    def _function(cls, center, behavior="semi_variable", **kw):
        function = cls.env["cmc.cost.function"].with_company(cls.company).create({
            "name": "B2 fn %s" % center.name, "company_id": cls.company.id, "center_id": center.id,
            "driver_id": cls.driver.id, "behavior": behavior, **kw,
        })
        function.action_approve()  # FS-0102 (lotto E3)
        return function


@tagged("post_install", "-at_install")
class TestFixCourseB2CostBase(_B2CostCommon):
    """K3 / AD-124: centers measure the factors consumed; revenue is imputed to objects, never nets a center."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.center = cls._center("B2 K3 center")
        cls._line(cls.center, -1000.0, cmc_behavior="fixed")
        # a revenue as a customer invoice writes it: positive, unclassified
        cls._line(cls.center, 300.0)

    def test_k3_cost_groups_exclude_unclassified_revenue(self):
        # K3 / AD-124 (D3): the closing, capacity and data checks read the cost base, revenue is out
        costs = self.center._cmc_cost_groups(MARCH, date(2031, 3, 31), company=self.company)
        self.assertAlmostEqual(costs.get(self.center.id, 0.0), 1000.0)

    def test_k3_cost_groups_by_element_exclude_revenue(self):
        # K3: the same base when grouped by element (full costing, ABC pools)
        costs = self.center._cmc_cost_groups(MARCH, date(2031, 3, 31), by_element=True, company=self.company)
        self.assertAlmostEqual(sum(costs.values()), 1000.0)

    def test_k3_classified_reversal_still_reduces_cost(self):
        # K3 / AD-005: a classified positive line is a cost reversal, it stays in the base (test_cost_sign)
        center = self._center("B2 K3 reversal")
        self._line(center, -1000.0, cmc_behavior="fixed")
        self._line(center, 100.0, cmc_behavior="fixed")
        costs = center._cmc_cost_groups(MARCH, date(2031, 3, 31), company=self.company)
        self.assertAlmostEqual(costs[center.id], 900.0)

    def test_k3_vendor_refund_on_cost_account_reduces_cost(self):
        # K3 / AD-124: with cmc_account the GL account type decides; a vendor refund is a cost recovery
        if "cmc_classified_manually" not in self.AL._fields:
            self.skipTest("cmc_account not installed: the GL account type rule is its override")
        expense = self.env["account.account"].create(
            {"name": "B2 purchases", "code": "B2EXP01", "account_type": "expense", "company_ids": [self.company.id]}
        )
        center = self._center("B2 K3 refund")
        self._line(center, -1000.0, cmc_behavior="fixed")
        self._line(center, 200.0, general_account_id=expense.id)
        costs = center._cmc_cost_groups(MARCH, date(2031, 3, 31), company=self.company)
        self.assertAlmostEqual(costs[center.id], 800.0)

    def test_k3_cost_function_history_excludes_revenue(self):
        # K3: the K/v estimate reads the cost base (a revenue month is not cheap behavior evidence)
        center = self._center("B2 K3 history")
        self._line(center, -1000.0, day=date(2031, 1, 10), cmc_behavior="fixed")
        self._line(center, 500.0, day=date(2031, 1, 20))
        self._line(center, -2000.0, day=date(2031, 2, 10), cmc_behavior="fixed")
        self._fact(center, 100.0, day=date(2031, 1, 1))
        self._fact(center, 200.0, day=date(2031, 2, 1))
        fn = self._function(center, method="high_low", date_from=date(2031, 1, 1), date_to=date(2031, 2, 28))
        self.assertEqual(sorted(fn._cmc_history()), [(100.0, 1000.0), (200.0, 2000.0)])

    def test_m01_center_cost_report_excludes_revenue_and_non_cmc_accounts(self):
        # M01 / AD-124: "Cost by center" shows the cost base of CMC centers only
        other = self.AA.create({"name": "B2 M01 not a center", "plan_id": self.plan.id, "company_id": self.company.id})
        self._line(other, -700.0, cmc_behavior="fixed")
        period = self._center("B2 M01 period", ctype=False, cmc_is_period=True)
        self._line(period, -50.0, cmc_behavior="fixed")
        self.env.flush_all()
        Report = self.env["cmc.center.cost.report"]
        rows = Report.search([("center_id", "in", (self.center | other | period).ids), ("depth", "=", 0)])
        by_center = {}
        for row in rows:
            by_center[row.center_id] = by_center.get(row.center_id, 0.0) + row.cost
        self.assertNotIn(other, by_center, "a non-CMC analytic account is not a cost center")
        self.assertAlmostEqual(by_center.get(self.center, 0.0), 1000.0)
        self.assertAlmostEqual(by_center.get(period, 0.0), 50.0)

    def test_m01_report_read_by_cmc_user(self):
        # M01: the Controlling User reads the same figure
        self.env.flush_all()
        rows = self.env["cmc.center.cost.report"].with_user(self.cmc_user).with_company(self.company).search(
            [("center_id", "=", self.center.id), ("depth", "=", 0)]
        )
        self.assertAlmostEqual(sum(rows.mapped("cost")), 1000.0)


@tagged("post_install", "-at_install")
class TestFixCourseB2SemiVariable(_B2CostCommon):
    """K4 / AD-126: a semi-variable cost splits into K + v*Q with the cost function of the center."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Function = cls.env["cmc.cost.function"]
        cls.center_a = cls._center("B2 K4 A")
        cls.center_b = cls._center("B2 K4 B")
        cls.center_c = cls._center("B2 K4 C")
        cls.center_d = cls._center("B2 K4 D")
        cls.center_n = cls._center("B2 K4 N")
        cls.center_s = cls._center("B2 K4 S")
        cls.fn_a = cls._function(cls.center_a, element_id=cls.element.id, fixed_amount=500.0, variable_rate=5.0)
        cls.fn_a_center = cls._function(cls.center_a, fixed_amount=0.0, variable_rate=2.0)
        cls.fn_b = cls._function(cls.center_b, behavior="step", step_ids=[
            (0, 0, {"qty_from": 0.0, "qty_to": 100.0, "amount": 800.0}),
            (0, 0, {"qty_from": 100.0, "qty_to": 200.0, "amount": 1200.0}),
        ])
        cls.fn_c = cls._function(cls.center_c, behavior="fixed", fixed_amount=900.0)
        cls.fn_d = cls._function(cls.center_d, behavior="variable", variable_rate=3.0)
        cls.fn_s = cls._function(cls.center_s, behavior="step", step_ids=[
            (0, 0, {"qty_from": 0.0, "qty_to": 10.0, "amount": 100.0}),
        ])
        for center, qty in ((cls.center_a, 100.0), (cls.center_b, 150.0), (cls.center_c, 10.0),
                            (cls.center_d, 100.0), (cls.center_n, 50.0), (cls.center_s, 50.0)):
            cls._fact(center, qty)
        # another month and a planned quantity: neither is the actual Q of March
        cls._fact(cls.center_a, 999.0, day=date(2031, 2, 1))
        version = cls.env["cmc.plan.version"].create({
            "name": "B2 K4 plan", "company_id": cls.company.id, "date_from": date(2031, 1, 1), "date_to": date(2031, 12, 31),
        })
        cls.env["cmc.measure.quantity"].with_company(cls.company).create({
            "driver_id": cls.driver.id, "center_id": cls.center_a.id, "date": MARCH, "quantity": 777.0,
            "company_id": cls.company.id, "version_id": version.id,
        })
        cls.no_element = cls.env["cmc.cost.element"]

    def _split(self, rows):
        return self.Function._cmc_split_semi_variable(rows, self.company)

    def _assert_split(self, result, center, element, fixed, variable, driver):
        key = (center.id, element.id or False, MARCH)
        self.assertIn(key, result["split"])
        part = result["split"][key]
        self.assertAlmostEqual(part["fixed"], fixed)
        self.assertAlmostEqual(part["variable"], variable)
        self.assertEqual(part["driver_id"], driver.id or False)

    def test_k4_semi_variable_split_k_plus_vq(self):
        # K4 / AD-126: variable = v * actual Q of the month, fixed = the rest
        result = self._split([(self.center_a, self.element, MARCH, 1500.0)])
        self._assert_split(result, self.center_a, self.element, 1000.0, 500.0, self.driver)
        self.assertFalse(result["warning"])

    def test_k4_center_level_function_is_the_fallback(self):
        # K4: (center, element) first, then (center, no element)
        result = self._split([
            (self.center_a, self.element_2, MARCH, 1000.0),
            (self.center_a, self.no_element, MARCH, 600.0),
        ])
        self._assert_split(result, self.center_a, self.element_2, 800.0, 200.0, self.driver)
        self._assert_split(result, self.center_a, self.no_element, 400.0, 200.0, self.driver)

    def test_k4_step_function_fixed_is_the_step(self):
        # K4 / D15: a step function finally has an effect; variable is the rest, not clipped (H14)
        result = self._split([(self.center_b, self.element, MARCH, 1500.0)])
        self._assert_split(result, self.center_b, self.element, 1200.0, 300.0, self.driver)
        result = self._split([(self.center_b, self.element, MARCH, 1000.0)])
        self._assert_split(result, self.center_b, self.element, 1200.0, -200.0, self.driver)

    def test_k4_fixed_and_variable_behaviors(self):
        # K4: fixed function = all fixed; variable function = v*Q variable, rest fixed
        result = self._split([(self.center_c, self.element, MARCH, 900.0), (self.center_d, self.element, MARCH, 700.0)])
        self._assert_split(result, self.center_c, self.element, 900.0, 0.0, self.driver)
        self._assert_split(result, self.center_d, self.element, 400.0, 300.0, self.driver)

    def test_k4_without_function_all_fixed_with_warning(self):
        # K4 / AD-126: no function -> the row stays fixed and the caller gets an explicit warning
        result = self._split([(self.center_n, self.element, MARCH, 400.0)])
        self._assert_split(result, self.center_n, self.element, 400.0, 0.0, self.env["cmc.cost.driver"])
        self.assertTrue(result["warning"])
        self.assertIn("B2 K4 N", result["warning"])

    def test_k4_no_step_covering_q_is_treated_as_no_function(self):
        # K4: a step table that does not cover Q gives no split (not an error inside an engine)
        result = self._split([(self.center_s, self.element, MARCH, 250.0)])
        self._assert_split(result, self.center_s, self.element, 250.0, 0.0, self.env["cmc.cost.driver"])
        self.assertIn("B2 K4 S", result["warning"])

    def test_k4_split_conserves_the_cost(self):
        # K4: fixed + variable == cost on every row, whatever the behavior
        rows = [
            (self.center_a, self.element, MARCH, 1500.0), (self.center_a, self.element_2, MARCH, 1000.0),
            (self.center_b, self.element, MARCH, 1000.0), (self.center_c, self.element, MARCH, 900.0),
            (self.center_d, self.element, MARCH, 700.0), (self.center_n, self.element, MARCH, 400.0),
            (self.center_s, self.element, MARCH, 250.0),
        ]
        split = self._split(rows)["split"]
        for center, element, month, cost in rows:
            part = split[(center.id, element.id or False, month)]
            self.assertAlmostEqual(part["fixed"] + part["variable"], cost, msg=center.name)

    def test_k4_query_count_independent_of_rows(self):
        # K4 / AD-114: one search on the functions + one grouped read of the quantities, never per row
        centers = self.AA.create([
            {"name": "B2 K4 vol %02d" % i, "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
            for i in range(50)
        ])
        self.env["cmc.cost.function"].with_company(self.company).create([
            {"name": "B2 vol fn %02d" % i, "company_id": self.company.id, "center_id": center.id,
             "driver_id": self.driver.id, "fixed_amount": 10.0, "variable_rate": 1.0}
            for i, center in enumerate(centers[:40])
        ]).action_approve()  # FS-0102 (lotto E3)
        self.env["cmc.measure.quantity"].with_company(self.company).create([
            {"driver_id": self.driver.id, "center_id": center.id, "date": MARCH, "quantity": 5.0, "company_id": self.company.id}
            for center in centers
        ])
        one = [(centers[0], self.element, MARCH, 100.0)]
        many = [(center, self.element, MARCH, 100.0) for center in centers]

        def count(rows):
            self.env.invalidate_all()
            before = self.cr.sql_log_count
            self._split(rows)
            return self.cr.sql_log_count - before

        small, large = count(one), count(many)
        self.assertEqual(large, small, "query count grows with the rows: %s -> %s" % (small, large))
        self.env.invalidate_all()
        with self.assertQueryCount(6):
            result = self._split(many)
        self.assertEqual(len(result["split"]), 50)


@tagged("post_install", "-at_install")
class TestFixCourseB2EvaluateQuantity(_B2CostCommon):
    """M08 / D15: the cost function is finally usable: Evaluate quantity shows K + v*Q and the range."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.center = cls._center("B2 M08 center")
        cls.fn = cls._function(cls.center, fixed_amount=500.0, variable_rate=5.0, range_min=50.0, range_max=150.0)
        cls.fn_step = cls._function(cls._center("B2 M08 step"), behavior="step", step_ids=[
            (0, 0, {"qty_from": 0.0, "qty_to": 100.0, "amount": 800.0}),
        ])

    def test_m08_button_opens_the_evaluator(self):
        # M08: the button on the function opens the transient on that function
        action = self.fn.action_cmc_evaluate_quantity()
        self.assertEqual(action["res_model"], "cmc.cost.function.evaluate")
        self.assertEqual(action.get("target"), "new")
        self.assertEqual(action["context"].get("default_function_id"), self.fn.id)

    def test_m08_user_evaluates_quantity_within_range(self):
        # M08: a Controlling User evaluates the function: amount = _cmc_evaluate(Q), no range warning inside
        wizard = self.env["cmc.cost.function.evaluate"].with_user(self.cmc_user).with_company(self.company).create(
            {"function_id": self.fn.id, "quantity": 120.0}
        )
        self.assertAlmostEqual(wizard.amount, self.fn._cmc_evaluate(120.0))
        self.assertAlmostEqual(wizard.amount, 1100.0)
        self.assertFalse(wizard.range_warning)

    def test_m08_range_warning_outside_relevant_range(self):
        # M08: outside the relevant range the evaluator says so (the K + v*Q line is not reliable there)
        wizard = self.env["cmc.cost.function.evaluate"].with_user(self.cmc_user).with_company(self.company).create(
            {"function_id": self.fn.id, "quantity": 200.0}
        )
        self.assertAlmostEqual(wizard.amount, 1500.0)
        self.assertTrue(wizard.range_warning)
        self.assertIn(self.fn.name, wizard.range_warning)

    def test_m08_step_function_evaluated(self):
        # M08 / D15: the step amount is shown for a step function
        wizard = self.env["cmc.cost.function.evaluate"].with_company(self.company).create(
            {"function_id": self.fn_step.id, "quantity": 40.0}
        )
        self.assertAlmostEqual(wizard.amount, 800.0)
