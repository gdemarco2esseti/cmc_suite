"""Acceptance FS-0301 AC-11 - the margin statement of a budget version, and the comparison Actual / Budget.

CONTRACT of the bridge ``cmc_direct_costing_budget`` (auto_install, depends ``cmc_direct_costing`` + ``cmc_budget``)
- ``cmc.budget.line``: ``product_id`` Many2one ``product.product``, ``quantity`` Float, ``cmc_specificity`` (same Selection as the
  nature and the analytic line, prevails on the nature).
- a ``cmc.margin.run`` whose ``version_id`` is a budget or a forecast reads the budget lines of that version and of its months
  instead of the analytic lines: ``amount_company``, so the currency rate of the version counts. Same classification rules, same
  ``_cmc_input_total()``. It records the usage of the version (AD-002), so a version not approved is refused by Compute.
- ``cmc.margin.statement.compare_id`` = the budget run: columns ``<column>:compare`` / ``<column>:variance``, ``total:...``;
  a variance is the effect on the result, negative = unfavourable (``row["favourable"]``).

The budget: P1 at 51.50 (revenue 515,000, 1st CM 215,000) and common costs 121,000, the rest as the actual:
515,000 + 320,000 + 400,000 - 774,000 - 250,000 - 121,000 = 90,000.
"""

from psycopg2 import IntegrityError

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.cmc_direct_costing.tests.h1_common import NOVEMBER, AlfaMixin

# (product, center, quantity, revenue, variable, fixed of the product)
BUDGET = (("P1", "F1", 10000, 515000, 300000, 60000), ("P2", "F1", 8000, 320000, 224000, 40000), ("P3", "F2", 5000, 400000, 250000, 70000))


@tagged("post_install", "-at_install")
class TestFs0301Budget(AlfaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._alfa_setup()

    def _version(self, approve=True, scale=1.0, **vals):
        """`scale` divides the typed figures, to write the same budget in another currency."""
        version = self.env["cmc.plan.version"].create({
            "name": "H1 budget", "company_id": self.alfa.id, "version_type": "budget", **NOVEMBER, **vals})
        lines = []

        def add(figure, nature=None, behavior="fixed", **keys):
            lines.append({
                "version_id": version.id, "date": NOVEMBER["date_from"], "figure": figure / scale, "behavior": behavior,
                "element_id": self.natures[nature].id if nature else False, **keys})

        for product, center, quantity, revenue, variable, fixed in BUDGET:
            keys = {"product_id": self.products[product].id, "center_id": self.centers[center].id}
            add(revenue, kind="revenue", quantity=quantity, **keys)
            add(variable, "materials", "variable", **keys)
            add(fixed, "moulds", **keys)
        for product, center, amount in (("P1", "F1", 50000), ("P3", "F2", 30000)):
            # the nature says "object", the line says "family": the line prevails
            add(amount, "moulds", product_id=self.products[product].id, center_id=self.centers[center].id, cmc_specificity="level_2")
        add(121000, "administration", center_id=self.centers["HQ"].id)
        self.env["cmc.budget.line"].create(lines)
        if approve:
            version.with_user(self.users["controller"]).action_approve()
        return version

    def test_ac11_actual_against_budget(self):
        # FS-0301 AC-11 / US-07: P1 200,000 against 215,000, the result 76,000 against 90,000
        actual = self._alfa_run()
        budget = self._alfa_run(version_id=self._version().id)
        self._assert_totals(budget, revenue_total=1235000, variable_total=774000, specific_total=250000, common_total=121000, result=90000)
        rows = self._alfa_rows(self._alfa_statement(actual, compare_id=budget.id))
        cm1, result, column = rows["cm1"], rows["result"], self._alfa_column("P1")
        self.assertAlmostEqual(cm1["values"][column], 200000, places=2)
        self.assertAlmostEqual(cm1["values"]["%s:compare" % column], 215000, places=2)
        self.assertAlmostEqual(cm1["values"]["%s:variance" % column], -15000, places=2)
        self.assertIs(cm1["favourable"][column], False)
        self.assertAlmostEqual(result["total"], 76000, places=2)
        self.assertAlmostEqual(result["values"]["total:compare"], 90000, places=2)
        self.assertAlmostEqual(result["values"]["total:variance"], -14000, places=2)
        self.assertIs(result["favourable"]["total"], False)

    def test_a_negative_quantity_is_refused(self):
        version = self._version(approve=False)
        line = version.env["cmc.budget.line"].search([("version_id", "=", version.id), ("quantity", ">", 0)], limit=1)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            line.quantity = -100
            line.flush_recordset()

    def test_variance_of_a_cost_is_its_effect_on_the_result(self):
        # US-07: 1,000 of common costs less than planned are favourable
        budget = self._alfa_run(version_id=self._version().id)
        common = self._alfa_rows(self._alfa_statement(self._alfa_run(), compare_id=budget.id))["common"]
        self.assertAlmostEqual(common["values"]["total:variance"], 1000, places=2)
        self.assertIs(common["favourable"]["total"], True)

    def test_budget_statement_by_level(self):
        # FS-0301 §5.3: the levels work on the budget lines as on the analytic ones
        rows = self._alfa_rows(self._alfa_statement(self._alfa_run(version_id=self._version().id), group_by="product_family"))
        self._assert_row(rows, "quantity", {"P1": 10000, "F1": 18000})
        self._assert_row(rows, "cm2", {"P1": 155000, "F1": 211000, "F2": 80000})
        self._assert_row(rows, "specific_2", {"P1": 0, "F1": 50000, "F2": 30000}, 80000)
        self._assert_row(rows, "cm3", {"F1": 161000, "F2": 50000}, 211000)

    def test_actual_run_ignores_the_budget(self):
        # FS-0301 §5.2: one version per run
        self._version()
        self._assert_totals(self._alfa_run(), revenue_total=1220000, input_total=1144000, result=76000)

    def test_version_to_approve_is_refused(self):
        # AD-002: a computed run reads approved versions only
        run = self._alfa_run(version_id=self._version(approve=False).id, compute=False)
        self._assert_refused(UserError, run.action_compute, "is not approved")
        self.assertEqual(run.state, "draft")

    def test_budget_in_another_currency(self):
        # INT-07: the same budget typed at 2 company units per unit gives the same statement
        dollar = self.env.ref("base.USD")
        dollar.active = True
        version = self._version(scale=2.0, currency_id=dollar.id, currency_rate=2.0)
        self._assert_totals(self._alfa_run(version_id=version.id), revenue_total=1235000, input_total=1145000, result=90000)
