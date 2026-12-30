"""Acceptance FS-0411 - traditional costing against ABC over the same period (RF-ABC-033).

Source: specifiche-2026-12/04_abc_abm_tdabc.md, FS-0411 par. 3, 5, 7, 8, 10, 11. Every figure comes from the real engines (analytic lines and
measures -> closing -> costing run on one side, -> ABC run without a model version on the other): no result is typed.

CONTRACT of the module ``cmc_abc_comparison`` (auto_install, depends ``cmc_abc`` + ``cmc_full_costing``)

``cmc.abc.comparison`` (``cmc.run.mixin``)
- inputs: ``name`` (has a default), ``company_id``, ``costing_run_id`` (``cmc.costing.run``), ``abc_run_id`` (``cmc.abc.run``), both required;
  ``highlight_percent`` (default ``company.cmc_cross_subsidy_threshold``, the 10 % signal full costing already has); ``volume_threshold`` and
  ``complexity_threshold`` (0 = median of the products; defaults ``company.cmc_quadrant_volume`` / ``cmc_quadrant_complexity``, also in the settings);
  ``order_ids``. ``date_from`` / ``date_to`` are the ones of the costing run.
- checks on save AND again on Compute, in this order: same company, period and version (``_cmc_run_version()`` of the two runs), then both confirmed.
- outputs: ``volume_limit``, ``complexity_limit`` (the ones used), ``traditional_product_cost``, ``abc_product_cost``, ``traditional_total``, ``abc_total``,
  ``difference_total`` (sum over the products), ``unexplained_difference`` (traditional_total - abc_total), ``traditional_result``, ``abc_result``.
- results: ``line_ids``, ``item_ids``. ``footer_note`` Char: the comparison is for strategy.
- Compute refuses an unexplained difference above ``company.cmc_abc_tolerance`` (lot A4, 1.00). It records the usage of the two runs.

``cmc.abc.comparison.line``, one per product: ``comparison_id``, ``company_id``, ``product_id``, ``volume``, ``traditional_unit_cost``, ``traditional_cost``
(= ``cost_complessivo``), ``abc_unit_cost``, ``abc_cost``, ``difference_amount`` (ABC - traditional), ``difference_percent``, ``is_highlighted``
(|percent| above the threshold), ``costing_flag`` (over / under / aligned, the keys of ``cmc.abc.result``), ``main_activity_id``, ``main_activity_amount``,
``complexity_index`` (batch and product level activities per unit), ``quadrant``, ``note``, ``revenue`` (the one FROZEN on ``cmc.costing.result``),
``traditional_margin``, ``abc_margin``, ``center_ids`` (centers that charge the product in full costing: the perimeter of a Responsible),
``detail_ids``. A volume AT the threshold is low, a complexity AT the threshold is high.
A product of one method only: missing cost and differences at zero, no flag, no quadrant, the ``note`` says it.

``cmc.abc.comparison.detail``: ``line_id``, ``kind`` (direct / activity / center / object), ``activity_id``, ``center_id``, ``driver_id``, ``driver_qty``, ``rate``,
``traditional_amount``, ``abc_amount``, ``difference``. The traditional quota of a base meets the activity with the same driver, so an activity whose driver is
no traditional base has 0 there; a quota with no such activity is a row of kind ``center``. The rows add up to the difference of the product.
``main_activity_id`` = the ``activity`` row with the largest absolute difference; ``main_activity_amount`` = its ABC amount.

``cmc.abc.comparison.item`` (perimeter reconciliation): ``code``, ``label``, ``product_id``, ``traditional_amount``, ``abc_amount``. Codes: ``product`` (one per
product), ``period``, ``structure``, ``unused``, ``unallocated``, ``other_objects`` (what customers, channels and orders bear beyond the products), ``total``,
``revenue``, ``result``. A row at zero in both methods may be missing, ``total`` and ``result`` never are.

``cmc.abc.comparison.order`` (``cmc.run.line.mixin``, input): ``comparison_id``, ``product_id``, ``quantity``, ``cost_object_id`` (object of type order of the ABC
run; empty = quantity x ABC unit cost), ``markup_percent`` (default: the one of the costing run), ``price`` (0 = traditional cost plus mark-up).
Computed: ``order_price``, ``traditional_cost``, ``abc_cost``, ``traditional_result``, ``abc_result``, ``abc_result_percent`` (of the price),
``cost_difference_percent``.

``traditional_basis`` / ``traditional_cost`` of ``cmc.abc.run`` stay what they are: a quick comparison inside one ABC run for who has no full costing.
The module neither reads nor writes them.
"""

from datetime import date
from types import SimpleNamespace

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.misc import file_path

from odoo.addons.cmc_abc.tests.a_engine_common import EngineCases
from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs

NOT_THE_SAME = "Compare runs of the same company, period and version."
NOT_CONFIRMED = "The comparison uses confirmed runs."
TOTALS_DIFFER = "In the common perimeter the totals differ by"
ONLY_TRADITIONAL = "present only in the traditional method"
ONLY_ABC = "present only in the ABC method"
QUERY_TOLERANCE = 15

CONTRACT = {
    "cmc.abc.comparison": (
        "name", "company_id", "date_from", "date_to", "costing_run_id", "abc_run_id", "highlight_percent", "volume_threshold", "complexity_threshold", "order_ids",
        "line_ids", "item_ids", "volume_limit", "complexity_limit", "traditional_product_cost", "abc_product_cost", "traditional_total", "abc_total",
        "difference_total", "unexplained_difference", "traditional_result", "abc_result", "footer_note", "state", "cmc_confirmed",
    ),
    "cmc.abc.comparison.line": (
        "comparison_id", "company_id", "product_id", "volume", "traditional_unit_cost", "traditional_cost", "abc_unit_cost", "abc_cost", "difference_amount",
        "difference_percent", "is_highlighted", "costing_flag", "main_activity_id", "main_activity_amount", "complexity_index", "quadrant", "note", "revenue",
        "traditional_margin", "abc_margin", "center_ids", "detail_ids",
    ),
    "cmc.abc.comparison.detail": (
        "line_id", "kind", "activity_id", "center_id", "driver_id", "driver_qty", "rate", "traditional_amount", "abc_amount", "difference",
    ),
    "cmc.abc.comparison.item": ("comparison_id", "code", "label", "product_id", "traditional_amount", "abc_amount"),
    "cmc.abc.comparison.order": (
        "comparison_id", "product_id", "quantity", "cost_object_id", "markup_percent", "price", "order_price", "traditional_cost", "abc_cost",
        "traditional_result", "abc_result", "abc_result_percent", "cost_difference_percent",
    ),
    "res.company": ("cmc_quadrant_volume", "cmc_quadrant_complexity"),
    "res.config.settings": ("cmc_quadrant_volume", "cmc_quadrant_complexity"),
}

# Trimake (Cinquini), FS-0411 par. 8.1-8.2. The spec prints the totals of the drivers (120 movements, 1,000 inspections) but not their split: the
# split below gives every printed figure and leaves the setups as the largest difference of X (AC-05).
TRIMAKE = {
    "X": {"volume": 750, "materials": 20, "labour": 3, "hours": 1125, "setups": 75, "moves": 24, "inspections": 100},
    "Y": {"volume": 1250, "materials": 12, "labour": 9, "hours": 1250, "setups": 115, "moves": 21, "inspections": 180},
    "Z": {"volume": 7000, "materials": 25, "labour": 6, "hours": 21000, "setups": 480, "moves": 75, "inspections": 720},
}
OVERHEAD = 654500
# key: (name, level, percent of the overhead)
ACTIVITIES = {
    "setups": ("Set up the machines", "batch", 35), "hours": ("Run the machines", "unit", 20), "moves": ("Move the materials", "batch", 15),
    "inspections": ("Inspect the batches", "batch", 30),
}
GAME_PERIOD = ("Management salaries", "Selling", "Engineering", "Advertising", "Office rent", "Accounting")


class ComparisonCase(EngineCases, TransactionCase):
    """The two confirmed runs of a company; the comparison itself needs the contract, checked by ``setUp``."""

    needs_contract = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]
        cls.e_company = cls.env["res.company"].create({"name": "CMC FS-0411"})
        cls.env.user.company_ids += cls.e_company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.e_company.ids))
        cls.users = cls._c_users(cls.e_company, "fs0411")
        cls.analyst, cls.controller, cls.direction = (cls.users[role] for role in ("analyst", "controller", "direction"))
        cls.missing = [name for name in CONTRACT if name not in cls.env] + [
            "%s.%s" % (name, fname) for name, fnames in CONTRACT.items() if name in cls.env for fname in fnames if fname not in cls.env[name]._fields
        ]
        cls._c_build()

    @classmethod
    def _c_build(cls):
        """The sources of the test class."""

    def setUp(self):
        super().setUp()
        if self.needs_contract:
            self.assertFalse(self.missing, "missing contract")

    # ---- builders ---------------------------------------------------------

    @classmethod
    def _c_users(cls, company, login):
        groups = {"analyst": "user", "controller": "manager", "direction": "direction", "chief": "responsible", "other_chief": "responsible"}
        return {
            role: new_test_user(
                cls.env, "%s_%s" % (login, role), "base.group_user,cmc_base.group_cmc_%s" % group, lang="en_US",
                company_id=company.id, company_ids=[Command.set(company.ids)],
            ) for role, group in groups.items()
        }

    @classmethod
    def _c_pool(cls, center, driver, **vals):
        return cls.env["cmc.cost.pool"].create({
            "name": "Pool %s" % center.name, "center_id": center.id, "driver_id": driver.id, "company_id": cls.e_company.id, "date_from": date(2026, 1, 1),
            "criterion": "cause_effect", "rationale": "The hours measure the use of the center.", "reference_capacity": "actual",
            "capacity_rationale": "The volume of the year.", **vals,
        })

    @classmethod
    def _c_shop(cls, year, rows, paint=0, code="S"):
        """A plant with one base (machine hours), its costs and its measures; ``paint`` = the cost of a second center with its own base."""
        shop = SimpleNamespace(year=year, rows=rows, day=date(year, 1, 15), span={"date_from": date(year, 1, 1), "date_to": date(year, 12, 31)})
        shop.plant = cls._e_center("Plant %s" % code, code="PL%s" % code, cmc_manager_id=cls.users["chief"].id)
        shop.produced = cls._e_driver("%sPROD" % code, kind="statistical", name="Units produced and sold")
        shop.materials, shop.labour, shop.overhead = (cls._e_element("%s %s" % (name, code), "%s%s" % (code, name[:3].upper())) for name in ("Materials", "Labour", "Overhead"))
        shop.materials.cmc_economic_class, shop.labour.cmc_economic_class = "materials", "personnel"
        process = cls._e_process("%sP" % code)
        shop.drivers, shop.activities = {}, {}
        for key, (name, level, _percent) in ACTIVITIES.items():
            shop.drivers[key] = cls._e_driver("%s%s" % (code, key.upper()), level, name=key)
            shop.activities[key] = cls._e_activity(name, "%s-%s" % (code, key.upper()), process, shop.plant, level, shop.drivers[key])
            # the builder writes the center of a versioned activity only: the Responsible reads the rows of the activities of his centers
            shop.activities[key].center_id = shop.plant
        shop.resource = cls._e_resource("Plant overhead %s" % code, "%sRES" % code, shop.plant)
        shop.pool = cls._c_pool(shop.plant, shop.drivers["hours"], monthly_capacity=2500)
        cls._e_cost(shop.plant, OVERHEAD, shop.overhead, shop.day)
        shop.paint = False
        if paint:
            shop.paint = cls._e_center("Paint %s" % code, code="PT%s" % code, cmc_manager_id=cls.users["other_chief"].id)
            shop.drivers["paint"] = cls._e_driver("%sPAINT" % code, "unit", name="paint hours")
            shop.activities["paint"] = cls._e_activity("Paint", "%s-PAINT" % code, process, shop.paint, "unit", shop.drivers["paint"])
            shop.activities["paint"].center_id = shop.paint
            shop.paint_resource = cls._e_resource("Paint people %s" % code, "%sRPT" % code, shop.paint)
            cls._c_pool(shop.paint, shop.drivers["paint"])
            cls._e_cost(shop.paint, paint, shop.overhead, shop.day)
        products = cls.env["product.product"].create([{"name": name, "company_id": cls.e_company.id} for name in rows])
        shop.products = dict(zip(rows, products, strict=True))
        shop.objects = dict(zip(rows, cls.env["cmc.cost.object"]._cmc_ensure_objects(products, company=cls.e_company), strict=True))
        for name, row in rows.items():
            obj, volume = shop.objects[name], row.get("volume", 0)
            for element, key in ((shop.materials, "materials"), (shop.labour, "labour")):
                if row.get(key):
                    cls._e_cost(shop.plant, row[key] * volume, element, shop.day, "variable", obj)
            if volume:
                cls._e_fact(shop.produced, volume, shop.day, obj)
            for key, center in (("hours", shop.plant), ("paint", shop.paint)):
                if row.get(key):
                    cls._e_fact(shop.drivers[key], row[key], shop.day, obj).center_id = center
        return shop

    @classmethod
    def _c_costing(cls, shop, confirm=True, **vals):
        """Closing and full costing of the year, by the Analyst; the Controller confirms."""
        env = cls.env(user=cls.analyst)
        closing = env["cmc.closing.run"].create({"name": "Closing %s" % shop.year, "company_id": cls.e_company.id, "method": "direct", **shop.span})
        closing.action_compute()
        run = env["cmc.costing.run"].create({
            "name": "FC single base %s" % shop.year, "company_id": cls.e_company.id, "closing_run_id": closing.id, "base": "pools", "prime_cost_source": "actual",
            "produced_measure_id": shop.produced.id, "sold_measure_id": shop.produced.id, **shop.span, **vals,
        })
        run.action_compute()
        closing.with_user(cls.controller).action_cmc_confirm()
        if confirm:
            run.with_user(cls.controller).action_cmc_confirm()
        return run

    @classmethod
    def _c_abc(cls, shop, confirm=True, rows=None, **vals):
        """The ABC run of the year. No model version: the engine of today."""
        rows = rows or shop.rows
        shares = [Command.create({"resource_id": shop.resource.id, "activity_id": shop.activities[key].id, "percent": spec[2]}) for key, spec in ACTIVITIES.items()]
        if shop.paint:
            shares.append(Command.create({"resource_id": shop.paint_resource.id, "activity_id": shop.activities["paint"].id, "percent": 100}))
        run = cls.env(user=cls.analyst)["cmc.abc.run"].create({
            "name": "ABC %s" % shop.year, "company_id": cls.e_company.id, "trace_direct": True, "output_measure_id": shop.produced.id, "resource_line_ids": shares,
            "line_ids": [
                cls._e_edge(activity, shop.objects[name], row[key]) for name, row in rows.items() for key, activity in shop.activities.items()
                if row.get(key) and not (key == "hours" and row.get("no_abc"))
            ], **shop.span, **vals,
        })
        run.action_compute()
        if confirm:
            run.with_user(cls.controller).action_cmc_confirm()
        return run

    def _c_comparison(self, costing=None, abc=None, compute=True, user=None, **vals):
        comparison = self.env(user=user or self.controller)["cmc.abc.comparison"].create({
            "company_id": self.e_company.id, "costing_run_id": (costing or self.costing).id, "abc_run_id": (abc or self.abc).id, **vals,
        })
        if compute:
            comparison.action_compute()
        return comparison

    # ---- readers ----------------------------------------------------------

    @staticmethod
    def _c_line(comparison, product):
        return comparison.line_ids.filtered(lambda line: line.product_id == product)

    def _c_item(self, comparison, code, product=None):
        """(traditional, ABC) of a row of the reconciliation; a row at zero may be missing."""
        rows = comparison.item_ids.filtered(lambda row: row.code == code and (not product or row.product_id == product))
        if product or code != "product":
            self.assertLessEqual(len(rows), 1, code)
        return sum(rows.mapped("traditional_amount")), sum(rows.mapped("abc_amount"))

    def _c_assert_item(self, comparison, code, traditional, abc, product=None):
        figures = self._c_item(comparison, code, product)
        # one cent: the engines round activity by activity
        self.assertAlmostEqual(figures[0], traditional, delta=0.015, msg="%s, traditional" % code)
        self.assertAlmostEqual(figures[1], abc, delta=0.015, msg="%s, ABC" % code)

    def _c_refused(self, call, *texts):
        with self.assertRaises(UserError) as caught:
            call()
        for text in texts:
            self.assertIn(text, str(caught.exception))


class TrimakeCase(ComparisonCase):
    @classmethod
    def _c_build(cls):
        cls.shop = cls._c_shop(2027, TRIMAKE)
        cls.x, cls.y, cls.z = (cls.shop.products[name] for name in "XYZ")
        cls.costing, cls.abc = cls._c_costing(cls.shop), cls._c_abc(cls.shop)


@tagged("post_install", "-at_install")
class TestFs0411Sources(TrimakeCase):
    """The two sources of the case, on the engines of today: green before the module exists, so a red elsewhere is the comparison's."""

    needs_contract = False

    def test_trimake_sources(self):
        # FS-0411 par. 8.1-8.2: 915,000 with either method
        sheets = {sheet.product_id: sheet for sheet in self.costing.result_ids}
        results = {result.product_id: result for result in self.abc.result_ids}
        for product, unit, total, abc_unit, abc_total in (
            (self.x, 65, 48750, 117.95, 88462.72), (self.y, 49, 61250, 100.07, 125092.47), (self.z, 115, 805000, 100.21, 701444.81),
        ):
            self.assertAlmostEqual(sheets[product].unit_cost_complessivo, unit, places=2)
            self.assertAlmostEqual(sheets[product].cost_complessivo, total, places=2)
            self.assertAlmostEqual(results[product].unit_cost, abc_unit, places=2)
            self.assertAlmostEqual(results[product].amount, abc_total, delta=0.015)
        self.assertAlmostEqual(sum(self.costing.result_ids.mapped("cost_complessivo")), 915000, places=2)
        self.assertAlmostEqual(sum(self.abc.result_ids.mapped("amount")), 915000, places=2)
        self.assertTrue(self.costing.cmc_confirmed and self.abc.cmc_confirmed)


@tagged("post_install", "-at_install")
class TestFs0411Trimake(TrimakeCase):
    def test_ac01_unit_costs(self):
        # FS-0411 AC-01 / RF-ABC-033: which products the single base over- and under-costs
        comparison = self._c_comparison()
        self.assertEqual(comparison.state, "done")
        self.assertEqual((comparison.date_from, comparison.date_to), (date(2027, 1, 1), date(2027, 12, 31)))
        self.assertEqual(len(comparison.line_ids), 3)
        for product, volume, unit, abc_unit, percent, flag in (
            (self.x, 750, 65, 117.95, 81.5, "under"), (self.y, 1250, 49, 100.07, 104.2, "under"), (self.z, 7000, 115, 100.21, -12.9, "over"),
        ):
            line = self._c_line(comparison, product)
            self.assertAlmostEqual(line.volume, volume, places=2)
            self.assertAlmostEqual(line.traditional_unit_cost, unit, places=2)
            self.assertAlmostEqual(line.abc_unit_cost, abc_unit, places=2)
            self.assertAlmostEqual(line.difference_percent, percent, delta=0.05)
            self.assertEqual(line.costing_flag, flag)
            self.assertFalse(line.note)

    def test_ac02_the_total_does_not_change(self):
        # FS-0411 AC-02 / RF-ABC-033: ABC moves cost between products, it creates none
        comparison = self._c_comparison()
        for product, traditional, abc, difference in (
            (self.x, 48750, 88462.72, 39712.72), (self.y, 61250, 125092.47, 63842.47), (self.z, 805000, 701444.81, -103555.19),
        ):
            line = self._c_line(comparison, product)
            self.assertAlmostEqual(line.traditional_cost, traditional, places=2)
            self.assertAlmostEqual(line.abc_cost, abc, delta=0.015)
            self.assertAlmostEqual(line.difference_amount, difference, delta=0.015)
        for fname in ("traditional_product_cost", "abc_product_cost", "traditional_total", "abc_total"):
            self.assertAlmostEqual(comparison[fname], 915000, places=2, msg=fname)
        self.assertAlmostEqual(comparison.difference_total, 0, places=2)
        self.assertAlmostEqual(sum(comparison.line_ids.mapped("difference_amount")), 0, places=2)
        self.assertAlmostEqual(comparison.unexplained_difference, 0, places=2)
        self._c_assert_item(comparison, "total", 915000, 915000)

    def test_ac03_highlighted_rows(self):
        # FS-0411 AC-03: above 10 % either way
        self.assertAlmostEqual(self.e_company.cmc_cross_subsidy_threshold, 10)
        comparison = self._c_comparison()
        self.assertAlmostEqual(comparison.highlight_percent, 10)
        self.assertEqual(comparison.with_user(self.direction).line_ids.mapped("is_highlighted"), [True, True, True])
        # FS-0411 par. 6: the signal is a parameter; -12.9 % is within 15 %
        wider = self._c_comparison(highlight_percent=15)
        self.assertEqual(wider.line_ids.filtered("is_highlighted").product_id, self.x | self.y)

    def test_ac04_volume_and_complexity_matrix(self):
        # FS-0411 AC-04: at the medians (1,250 units; 73.47 of batch and product cost per unit) Y sits on both limits
        comparison = self._c_comparison()
        self.assertAlmostEqual(comparison.volume_limit, 1250, places=2)
        self.assertAlmostEqual(comparison.complexity_limit, 73.47, places=2)
        lines = {product: self._c_line(comparison, product).with_user(self.direction) for product in (self.x, self.y, self.z)}
        for product, complexity, quadrant in (
            (self.x, 86.55, "low_volume_high_complexity"), (self.y, 73.47, "low_volume_high_complexity"), (self.z, 52.41, "high_volume_low_complexity"),
        ):
            self.assertAlmostEqual(lines[product].complexity_index, complexity, delta=0.015)
            self.assertEqual(lines[product].quadrant, quadrant)
        labels = dict(comparison.line_ids._fields["quadrant"]._description_selection(self.env(context={"lang": "en_US"})))
        self.assertEqual(labels, {
            "high_volume_low_complexity": "High volume, low complexity: over-costed by the traditional method",
            "low_volume_high_complexity": "Low volume, high complexity: under-costed",
            "high_volume_high_complexity": "High volume, high complexity",
            "low_volume_low_complexity": "Low volume, low complexity",
        })

    def test_quadrant_thresholds_typed(self):
        # FS-0411 par. 5.1: a typed threshold replaces the median; the two are independent
        comparison = self._c_comparison(volume_threshold=1000)
        self.assertAlmostEqual(comparison.volume_limit, 1000, places=2)
        self.assertAlmostEqual(comparison.complexity_limit, 73.47, places=2)
        self.assertEqual(self._c_line(comparison, self.y).quadrant, "high_volume_high_complexity")
        self.assertEqual(self._c_line(comparison, self.x).quadrant, "low_volume_high_complexity")
        # par. 6: the thresholds of the company are proposed
        self.e_company.write({"cmc_quadrant_volume": 8000, "cmc_quadrant_complexity": 90})
        comparison = self._c_comparison()
        self.assertEqual((comparison.volume_threshold, comparison.complexity_threshold), (8000, 90))
        self.assertEqual(set(comparison.line_ids.mapped("quadrant")), {"low_volume_low_complexity"})

    def test_ac05_activity_with_the_largest_difference(self):
        # FS-0411 AC-05: 75 setups x 341.9030, nothing in the traditional method, that does not see the batches
        line = self._c_line(self._c_comparison(), self.x).with_user(self.direction)
        activities = self.shop.activities
        self.assertEqual(line.main_activity_id, activities["setups"])
        # one cent: 229,075 / 670 x 75 = 25,642.7239, the engine gives the odd cent of the pool to X
        self.assertAlmostEqual(line.main_activity_amount, 25642.72, delta=0.015)
        rows = {row.activity_id: row for row in line.detail_ids.filtered(lambda row: row.kind == "activity")}
        self.assertEqual(len(rows), 4)
        setups, hours = rows[activities["setups"]], rows[activities["hours"]]
        self.assertAlmostEqual(setups.driver_qty, 75, places=2)
        self.assertAlmostEqual(setups.rate, 341.9030, places=4)
        self.assertAlmostEqual(setups.traditional_amount, 0, places=2)
        # the traditional base IS the driver of this activity: 1,125 h at 28.00 against 5.60
        self.assertAlmostEqual(hours.traditional_amount, 31500, places=2)
        self.assertAlmostEqual(hours.abc_amount, 6300, places=2)
        self.assertAlmostEqual(hours.difference, -25200, places=2)

    def test_detail_explains_the_whole_difference(self):
        # FS-0411 par. 2: the cause of a difference is complete, product by product
        for line in self._c_comparison().line_ids:
            self.assertAlmostEqual(sum(line.detail_ids.mapped("difference")), line.difference_amount, places=2, msg=line.product_id.name)
            self.assertAlmostEqual(sum(line.detail_ids.mapped("abc_amount")), line.abc_cost, places=2, msg=line.product_id.name)
            self.assertAlmostEqual(sum(line.detail_ids.mapped("traditional_amount")), line.traditional_cost, places=2, msg=line.product_id.name)

    def test_largest_difference_follows_the_figures(self):
        # FS-0411 AC-05: no activity is privileged. Same product costs, 12 movements and 150 inspections on X: the inspections lead
        rows = {name: dict(row) for name, row in TRIMAKE.items()}
        rows["X"].update(moves=12, inspections=150)
        rows["Z"].update(moves=87, inspections=670)
        comparison = self._c_comparison(abc=self._c_abc(self.shop, rows=rows))
        line = self._c_line(comparison, self.x)
        self.assertAlmostEqual(line.abc_cost, 88462.72, delta=0.015)
        self.assertEqual(line.main_activity_id, self.shop.activities["inspections"])
        self.assertAlmostEqual(line.main_activity_amount, 29452.50, places=2)
        # a reduction counts as much as an increase: 588,000 of machine hours become 117,600 on Z
        line = self._c_line(comparison, self.z)
        self.assertEqual(line.main_activity_id, self.shop.activities["hours"])
        self.assertAlmostEqual(line.main_activity_amount, 117600, places=2)

    def test_unused_capacity_is_a_row_of_the_reconciliation(self):
        # FS-0411 par. 8.5: 6,625 idle hours of 30,000 at 21.8167 against 670 idle setups of 1,340; no product bears either
        costing = self._c_costing(self.shop, capacity_reference="practical")
        abc = self._c_abc(self.shop, capacity_line_ids=[Command.create({"activity_id": self.shop.activities["setups"].id, "practical_capacity": 1340})])
        comparison = self._c_comparison(costing, abc)
        self._c_assert_item(comparison, "unused", 144535.42, 114537.50)
        self._c_assert_item(comparison, "total", 915000, 915000)
        self.assertAlmostEqual(comparison.traditional_product_cost, 770464.58, delta=0.015)
        self.assertAlmostEqual(comparison.abc_product_cost, 800462.50, delta=0.015)
        self.assertAlmostEqual(comparison.difference_total, 29997.92, delta=0.03)
        self.assertAlmostEqual(comparison.unexplained_difference, 0, places=2)

    def test_totals_that_differ_are_refused(self):
        # FS-0411 par. 11: a cost only one of the runs has read
        self._e_cost(self.shop.plant, 150, self.shop.overhead, self.shop.day)
        comparison = self._c_comparison(abc=self._c_abc(self.shop), compute=False)
        self._c_refused(comparison.action_compute, TOTALS_DIFFER, "150.00")
        self.assertEqual(comparison.state, "draft")
        self.assertFalse(comparison.line_ids or comparison.item_ids)

    def test_difference_within_the_tolerance_is_shown(self):
        # FS-0411 par. 11: below 1.00 the comparison goes on and says how much is left
        self._e_cost(self.shop.plant, 0.8, self.shop.overhead, self.shop.day)
        comparison = self._c_comparison(abc=self._c_abc(self.shop))
        self.assertEqual(comparison.state, "done")
        self.assertAlmostEqual(comparison.unexplained_difference, -0.8, places=2)

    def test_figures_open_on_their_run(self):
        # FS-0411 par. 8.5: every cost opens on the run it comes from
        line = self._c_line(self._c_comparison(), self.x).with_user(self.direction)
        for action, model, run in ((line.action_open_traditional(), "cmc.costing.result", self.costing), (line.action_open_abc(), "cmc.abc.result", self.abc)):
            self.assertEqual((action["type"], action["res_model"]), ("ir.actions.act_window", model))
            rows = self.env(user=self.direction)[model]
            opened = rows.browse(action["res_id"]) if action.get("res_id") else rows.search(action["domain"])
            self.assertEqual((opened.product_id, opened.run_id), (self.x, run))

    def test_quick_comparison_of_the_abc_run_is_untouched(self):
        # DL-369: `traditional_*` of the ABC run stays for who has no full costing; the module does not use it
        self._c_comparison()
        self.assertFalse(self.abc.traditional_basis)
        self.assertEqual(set(self.abc.result_ids.mapped("traditional_cost")), {0.0})

    def test_note_on_the_use_of_the_comparison(self):
        # FS-0411 par. 11: the cost of the financial statements stays the one of full costing
        self.assertEqual(
            self._c_comparison(compute=False).footer_note, "This comparison supports strategy: the cost of the financial statements stays the one of full costing.")


@tagged("post_install", "-at_install")
class TestFs0411Refused(TrimakeCase):
    def test_ac09_different_periods(self):
        # FS-0411 AC-09: full costing of 2026, ABC of 2027; checked on save
        shop = self._c_shop(2026, TRIMAKE, code="O")
        costing, abc = self._c_costing(shop), self._c_abc(shop)
        self._c_refused(lambda: self._c_comparison(costing, compute=False), NOT_THE_SAME)
        self._c_refused(lambda: self._c_comparison(abc=abc, compute=False), NOT_THE_SAME)
        comparison = self._c_comparison(compute=False)
        self._c_refused(lambda: comparison.write({"costing_run_id": costing.id}), NOT_THE_SAME)
        self.assertEqual(self._c_comparison(costing, abc).state, "done")

    def test_different_versions(self):
        # FS-0411 par. 11: a budget against the actual
        budget = self.env["cmc.plan.version"].create({"name": "Budget 2027", "company_id": self.e_company.id, "version_type": "budget", **self.shop.span})
        # why a patch: neither engine has a plan version today, both read actual costs
        self.patch(self.env.registry["cmc.abc.run"], "_cmc_run_version", lambda run: budget)
        self._c_refused(lambda: self._c_comparison(compute=False), NOT_THE_SAME)

    def test_different_companies(self):
        # FS-0411 par. 11: the runs of another company, for who works in both
        other = self.env["res.company"].create({"name": "CMC FS-0411 other"})
        self.controller.company_ids += other
        env = self.env(user=self.controller, context=dict(self.env.context, allowed_company_ids=(self.e_company | other).ids))
        self._c_refused(lambda: env["cmc.abc.comparison"].create({
            "company_id": other.id, "costing_run_id": self.costing.id, "abc_run_id": self.abc.id}), NOT_THE_SAME)

    def test_ac10_runs_not_confirmed(self):
        # FS-0411 AC-10: computed is not enough, for either run
        abc = self._c_abc(self.shop, confirm=False)
        self.assertEqual((abc.state, abc.cmc_confirmed), ("done", False))
        self._c_refused(lambda: self._c_comparison(abc=abc, compute=False), NOT_CONFIRMED)
        costing = self._c_costing(self.shop, confirm=False)
        self._c_refused(lambda: self._c_comparison(costing, compute=False), NOT_CONFIRMED)
        # the period comes first: it is the choice of the run that is wrong
        shop = self._c_shop(2026, TRIMAKE, code="O")
        self._c_refused(lambda: self._c_comparison(abc=self._c_abc(shop, confirm=False), compute=False), NOT_THE_SAME)

    def test_run_reopened_before_compute(self):
        # FS-0411 par. 11: the draft was saved on a confirmed run, unconfirmed afterwards
        comparison = self._c_comparison(compute=False)
        self.abc.with_user(self.controller).action_cmc_unconfirm()
        self._c_refused(comparison.action_compute, NOT_CONFIRMED)
        self.assertEqual(comparison.state, "draft")

    def test_messages_in_italian(self):
        # FS-0411 par. 11: the exact texts of the spec, read from the file (no test needs the language installed)
        translations = {entry.msgid: entry.msgstr for entry in polib.pofile(file_path("cmc_abc_comparison/i18n/it.po"))}
        self.assertEqual(translations.get(NOT_THE_SAME), "Confronta elaborazioni della stessa azienda, periodo e versione.")
        self.assertEqual(translations.get(NOT_CONFIRMED), "Il confronto usa elaborazioni confermate.")
        self.assertEqual(translations.get(TOTALS_DIFFER + " %s: check the runs."), "Nel perimetro comune i totali differiscono di %s: verifica le elaborazioni.")
        self.assertEqual(translations.get(ONLY_TRADITIONAL), "presente solo nel metodo tradizionale")
        self.assertEqual(translations.get(ONLY_ABC), "presente solo nel metodo ABC")


@tagged("post_install", "-at_install")
class TestFs0411Lifecycle(TrimakeCase):
    def test_run_contract(self):
        # AD-125: no result of the header can be written by a client; the lines are written by Compute only
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_abc_comparison"), [])
        model = self.env["cmc.abc.comparison"]
        self.assertIsInstance(model, type(self.env["cmc.run.mixin"]))
        self.assertLessEqual({"line_ids", "item_ids"}, set(model._cmc_result_fields))
        self.assertLessEqual(
            {"company_id", "costing_run_id", "abc_run_id", "highlight_percent", "volume_threshold", "complexity_threshold", "order_ids"}, set(model._cmc_input_fields))
        comparison = self._c_comparison(compute=False)
        with self.assertRaises(UserError):
            comparison.write({"unexplained_difference": 5})
        comparison.action_compute()
        for record, vals in (
            (comparison, {"abc_total": 5}), (comparison, {"highlight_percent": 50}), (comparison.line_ids[:1], {"abc_cost": 5}), (comparison.item_ids[:1], {"abc_amount": 5}),
            (comparison.line_ids.detail_ids[:1], {"abc_amount": 5}),
        ):
            with self.subTest(model=record._name, vals=vals), self.assertRaises(UserError):
                record.write(vals)

    def test_reset_empties_the_results(self):
        # AD-001: back to draft without figures, then the same figures again
        comparison = self._c_comparison()
        comparison.action_reset_to_draft()
        self.assertFalse(comparison.line_ids or comparison.item_ids)
        self.assertEqual((comparison.state, comparison.abc_total, comparison.volume_limit), ("draft", 0, 0))
        comparison.action_compute()
        self.assertAlmostEqual(comparison.abc_total, 915000, places=2)

    def test_confirmed_comparison_locks_its_origins(self):
        # AD-002: what was shown to the Direction stays reproducible
        comparison = self._c_comparison()
        comparison.action_cmc_confirm()
        self.assertTrue(comparison.cmc_confirmed)
        for origin in (self.costing.with_user(self.controller), self.abc.with_user(self.controller)):
            with self.subTest(origin=origin._name):
                self._c_refused(origin.action_cmc_unconfirm, comparison.display_name)
                self._c_refused(origin.action_reset_to_draft, comparison.display_name)
                self.assertEqual((origin.state, origin.cmc_confirmed), ("done", True))
        comparison.action_reset_to_draft()
        self.abc.with_user(self.controller).action_reset_to_draft()
        self.assertEqual(self.abc.state, "draft")

    def test_comparison_waits_for_its_origins(self):
        # AD-002: a computed comparison does not stop the review of a run, it only cannot be confirmed meanwhile
        comparison = self._c_comparison()
        self.abc.with_user(self.controller).action_cmc_unconfirm()
        self._c_refused(comparison.action_cmc_confirm, "first: this run depends on it")
        self.abc.with_user(self.controller).action_cmc_confirm()
        comparison.action_cmc_confirm()
        self.assertTrue(comparison.cmc_confirmed)

    def test_origins_changed(self):
        # RF-BAS-028: it reads two frozen runs, never the ledger; a late cost marks the origins
        comparison = self._c_comparison()
        self.assertFalse(comparison.cmc_upstream_changed)
        self._e_cost(self.shop.plant, 1000, self.shop.overhead, self.shop.day)
        self.env.invalidate_all()
        self.assertTrue(comparison.cmc_upstream_changed)
        self.assertAlmostEqual(comparison.cmc_input_delta, 0, places=2)


@tagged("post_install", "-at_install")
class TestFs0411Roles(TrimakeCase):
    def test_analyst_prepares_controller_confirms(self):
        # FS-0411 par. 3
        comparison = self._c_comparison(user=self.analyst)
        self.assertEqual(comparison.state, "done")
        with self.assertRaises(AccessError):
            comparison.action_cmc_confirm()
        comparison.with_user(self.controller).action_cmc_confirm()
        self.assertEqual(comparison.cmc_confirmed_by_id, self.controller)

    def test_direction_reads_only(self):
        # FS-0411 par. 3: the whole comparison, nothing to change
        comparison = self._c_comparison().with_user(self.direction)
        self.assertAlmostEqual(comparison.abc_total, 915000, places=2)
        self.assertEqual((len(comparison.line_ids), bool(comparison.item_ids), len(comparison.line_ids.detail_ids) > 3), (3, True, True))
        for call in (
            lambda: self._c_comparison(user=self.direction, compute=False), lambda: comparison.write({"name": "Mine"}),
            comparison.action_reset_to_draft, comparison.action_cmc_confirm,
        ):
            with self.assertRaises(AccessError):
                call()
        for record in (comparison, comparison.line_ids, comparison.line_ids.detail_ids, comparison.item_ids, comparison.order_ids):
            self.assertFalse([operation for operation in ("write", "create", "unlink") if record.browse().has_access(operation)], record._name)

    def test_menu(self):
        # FS-0411 par. 6: Controlling > Analysis, for the Direction too; not for a Responsible, who has no comparison of the company
        actions = self.env["ir.actions.act_window"].search([("res_model", "=", "cmc.abc.comparison")])
        section = self.env.ref("cmc_base.menu_cmc_sec_analysis")
        entry = self.env["ir.ui.menu"].search([("parent_id", "child_of", section.id)]).filtered(
            lambda menu: menu.action and menu.action._name == actions._name and menu.action.id in actions.ids)
        self.assertTrue(entry)
        visible = {user: set(self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()) for user in (self.analyst, self.controller, self.direction, self.users["chief"])}
        for user in (self.analyst, self.controller, self.direction):
            self.assertLessEqual(set(entry.ids), visible[user], user.login)
        self.assertFalse(set(entry.ids) & visible[self.users["chief"]])

    def test_second_company_is_separate(self):
        # multi-company: rows and header follow the company of the comparison
        comparison = self._c_comparison()
        other = self.env["res.company"].create({"name": "CMC FS-0411 stranger"})
        stranger = self._c_users(other, "fs0411x")["controller"]
        for record in (comparison, comparison.line_ids, comparison.item_ids, comparison.line_ids.detail_ids):
            rows = self.env(user=stranger, context={"allowed_company_ids": other.ids})[record._name]
            with self.subTest(model=record._name):
                self.assertTrue(record)
                self.assertFalse(rows.search([("id", "in", record.ids)]))
                with self.assertRaises(AccessError):
                    rows.browse(record.ids).read(["company_id"])


@tagged("post_install", "-at_install")
class TestFs0411Perimeter(ComparisonCase):
    """Two centers and four products: X on the machines, P in the paint shop, T that ABC does not see, A that full costing does not see."""

    @classmethod
    def _c_build(cls):
        cls.shop = cls._c_shop(2027, {
            "X": {"volume": 750, "materials": 20, "labour": 3, "hours": 1125, "setups": 75, "moves": 12, "inspections": 150},
            "P": {"volume": 5, "paint": 10}, "T": {"volume": 10, "hours": 25, "no_abc": True}, "A": {"setups": 25},
        }, paint=500)
        cls.costing, cls.abc = cls._c_costing(cls.shop), cls._c_abc(cls.shop)

    def test_product_of_one_method_only(self):
        # FS-0411 par. 7.2: a row with the missing value and the note, not a -100 % nor a division by zero
        comparison = self._c_comparison()
        self.assertEqual(comparison.state, "done")
        only_traditional, only_abc = (self._c_line(comparison, self.shop.products[name]) for name in "TA")
        self.assertEqual((only_traditional.note, only_abc.note), (ONLY_TRADITIONAL, ONLY_ABC))
        # 654,500 / 1,150 h x 25 h; 229,075 / 100 setups x 25
        self.assertAlmostEqual(only_traditional.traditional_cost, 14228.26, places=2)
        self.assertAlmostEqual(only_abc.abc_cost, 57268.75, places=2)
        self.assertEqual((only_traditional.abc_cost, only_abc.traditional_cost), (0, 0))
        for line in (only_traditional, only_abc):
            self.assertEqual((line.difference_amount, line.difference_percent, line.is_highlighted), (0, 0, False))
            self.assertFalse(line.costing_flag or line.quadrant)
        # the screen leaves the cells of the missing method empty
        self.assertEqual((only_traditional.only_method, only_abc.only_method), ("traditional", "abc"))
        self.assertFalse(self._c_line(comparison, self.shop.products["X"]).only_method)
        # par. 8.5: they are still inside the reconciliation
        self._c_assert_item(comparison, "product", 14228.26, 0, self.shop.products["T"])
        self._c_assert_item(comparison, "product", 0, 57268.75, self.shop.products["A"])
        self._c_assert_item(comparison, "total", 672250, 672250)

    def test_responsible_reads_the_products_of_his_centers(self):
        # FS-0411 par. 3: each one the products his centers work, with their detail
        comparison = self._c_comparison()
        products = self.shop.products
        for role, expected in (("chief", products["X"] | products["T"]), ("other_chief", products["P"])):
            env = self.env(user=self.users[role])
            with self.subTest(role=role):
                lines = env["cmc.abc.comparison.line"].search([("comparison_id", "=", comparison.id)])
                self.assertEqual(lines.product_id.sorted("id"), expected.sorted("id"))
                self.assertEqual(env["cmc.abc.comparison.detail"].search([]).line_id, lines)
                hidden = comparison.line_ids.filtered(lambda line, lines=lines: line.id not in lines.ids)
                with self.assertRaises(AccessError):
                    hidden.with_env(env).read(["abc_cost"])
                with self.assertRaises(AccessError):
                    lines.write({"note": "Mine"})

    def test_responsible_has_no_company_total(self):
        # FS-0411 par. 3: the header and the reconciliation are figures of the whole company
        comparison = self._c_comparison()
        for record in (comparison, comparison.item_ids):
            with self.subTest(model=record._name), self.assertRaises(AccessError):
                record.with_user(self.users["chief"]).read(["company_id"])


@tagged("post_install", "-at_install")
class TestUxComparisonScreens(TrimakeCase):
    def test_quoted_order_only_on_a_product_of_both_runs(self):
        comparison = self._c_comparison()
        both = comparison.costing_run_id.result_ids.product_id & comparison.abc_run_id.result_ids.product_id
        self.assertTrue(both)
        self.assertEqual(comparison.product_ids, both)
        arch = self.env["cmc.abc.comparison"].get_view(view_type="form")["arch"]
        self.assertIn("parent.product_ids", arch)


@tagged("post_install", "-at_install")
class TestFs0411Game(ComparisonCase):
    """GAME Company (Bookboon), par. 8.3: factory overhead 27,000,000 on the labour cost, 6,000,000 of SG&A in a period center.

    The two odd cents of the campaign land on CAPlayer (see ``test_a_oracles``): the figures of the book hold to one cent."""

    @classmethod
    def _c_build(cls):
        g = cls.game = cls._e_game()
        g.office = cls._e_center("GAME offices", cmc_center_type=False, cmc_is_period=True)
        g.material.cmc_economic_class, g.labour.cmc_economic_class = "materials", "personnel"
        # SG&A is booked on the offices; the resources of ABC follow it
        period = [g.elements[name].id for name in GAME_PERIOD]
        cls.env["account.analytic.line"].search([("company_id", "=", cls.e_company.id), ("cmc_cost_element_id", "in", period)]).account_id = g.office
        for name in GAME_PERIOD:
            g.resources[name].center_id = g.office
        cls.env["cmc.cost.configuration"]._cmc_default_for(cls.e_company).period_center_ids = g.office
        g.caplayer, g.glasses = (cls.env["product.product"].browse(obj.res_id) for obj in (g.cap, g.glass))
        for obj, revenue in ((g.cap, 54000000), (g.glass, 66000000)):
            cls.env["account.analytic.line"].create({
                "name": "revenue", "account_id": g.office.id, "amount": revenue, "date": g.day, "company_id": cls.e_company.id, "cmc_cost_object_id": obj.id})
        g.year, g.produced, g.span = 2026, g.units, {"date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        cls.costing = cls._c_costing(g, base="single_value", value_base="labour")
        cls.abc = cls.env(user=cls.analyst)["cmc.abc.run"].create(cls._e_game_run_vals(g))
        cls.abc.action_compute()
        cls.abc.with_user(cls.controller).action_cmc_confirm()

    def test_ac06_perimeters_reconciled(self):
        # FS-0411 AC-06: 110,000,000 + 6,000,000 against 114,005,000 + 1,995,000; the profit does not move
        comparison = self._c_comparison()
        self.assertAlmostEqual(comparison.traditional_product_cost, 110000000, places=2)
        self.assertAlmostEqual(comparison.abc_product_cost, 114005000, places=2)
        self._c_assert_item(comparison, "product", 58000000, 49406908.27, self.game.caplayer)
        self._c_assert_item(comparison, "product", 52000000, 64598091.73, self.game.glasses)
        for code, traditional, abc in (
            ("period", 6000000, 0), ("structure", 0, 1995000), ("unused", 0, 0), ("unallocated", 0, 0), ("other_objects", 0, 0), ("total", 116000000, 116000000),
            ("revenue", 120000000, 120000000), ("result", 4000000, 4000000),
        ):
            self._c_assert_item(comparison, code, traditional, abc)
        self.assertAlmostEqual(comparison.traditional_result, 4000000, places=2)
        self.assertAlmostEqual(comparison.abc_result, 4000000, places=2)
        # par. 7.2: 4,005,000 is a difference of perimeter, explained by the rows, not an error
        self.assertAlmostEqual(comparison.difference_total, 4005000, places=2)
        self.assertAlmostEqual(comparison.unexplained_difference, 0, places=2)

    def test_ac07_margins_per_product(self):
        # FS-0411 AC-07: the product at a loss is the most profitable one
        comparison = self._c_comparison().with_user(self.direction)
        for product, unit, abc_unit, revenue, traditional, abc in (
            (self.game.caplayer, 64.44, 54.90, 54000000, -4000000, 4593091.73), (self.game.glasses, 47.27, 58.73, 66000000, 14000000, 1401908.27),
        ):
            line = self._c_line(comparison, product)
            self.assertAlmostEqual(line.traditional_unit_cost, unit, places=2)
            self.assertAlmostEqual(line.abc_unit_cost, abc_unit, places=2)
            self.assertAlmostEqual(line.revenue, revenue, places=2)
            self.assertAlmostEqual(line.traditional_margin, traditional, places=2)
            self.assertAlmostEqual(line.abc_margin, abc, delta=0.015)

    def test_revenue_is_the_one_the_costing_run_froze(self):
        # FS-0411 par. 8: a comparison of two confirmed runs; an income line booked later does not enter
        self.env["account.analytic.line"].create({
            "name": "late revenue", "account_id": self.game.office.id, "amount": 1000, "date": self.game.day, "company_id": self.e_company.id,
            "cmc_cost_object_id": self.game.cap.id})
        comparison = self._c_comparison()
        self.assertAlmostEqual(self._c_line(comparison, self.game.caplayer).revenue, 54000000, places=2)
        self.assertAlmostEqual(comparison.traditional_result, 4000000, places=2)

    def test_detail_with_a_base_without_a_driver(self):
        # FS-0411 AC-05: the labour cost is no activity driver, the 21,000,000 of CAPlayer stay a row of their own; the campaign comes through the markets
        line = self._c_line(self._c_comparison(), self.game.caplayer)
        self.assertEqual(line.main_activity_id, self.game.activities["robotics"])
        self.assertAlmostEqual(line.main_activity_amount, 10172250, places=2)
        by_kind = {kind: rows for kind, rows in line.detail_ids.grouped("kind").items()}
        self.assertAlmostEqual(sum(by_kind["center"].mapped("traditional_amount")), 21000000, places=2)
        self.assertAlmostEqual(sum(by_kind["object"].mapped("abc_amount")), 1236666.67, delta=0.015)
        self.assertAlmostEqual(sum(by_kind["direct"].mapped("difference")), 0, places=2)
        self.assertAlmostEqual(sum(line.detail_ids.mapped("difference")), line.difference_amount, places=2)


@tagged("post_install", "-at_install")
class TestFs0411Order(ComparisonCase):
    """K3 (Kaplan & Cooper), par. 8.4: 100 units, 6,000 of materials and 4,440 of plant; 4,340 to handle the order, a period cost of the offices."""

    @classmethod
    def _c_build(cls):
        s = cls.k3 = SimpleNamespace(year=2027, day=date(2027, 1, 15), span={"date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31)})
        s.plant, s.office = cls._e_center("K3 plant"), cls._e_center("K3 offices", cmc_center_type=False, cmc_is_period=True)
        cls.env["cmc.cost.configuration"]._cmc_default_for(cls.e_company).period_center_ids = s.office
        s.material, s.overhead = cls._e_element("K3 materials", "K3MAT"), cls._e_element("K3 overhead", "K3OVH")
        s.material.cmc_economic_class = "materials"
        s.produced = cls._e_driver("K3PROD", kind="statistical", name="Units")
        s.hours, s.orders = cls._e_driver("K3HRS", "unit"), cls._e_driver("K3ORD", "customer")
        s.product = cls.env["product.product"].create({"name": "K3 item", "company_id": cls.e_company.id})
        s.item = cls.env["cmc.cost.object"]._cmc_ensure_objects(s.product, company=cls.e_company)
        # why a partner: the sales orders are not a dependency, an object of type order may stand on any record
        s.order, s.stranger = cls.env["cmc.cost.object"]._cmc_ensure_objects(
            cls.env["res.partner"].create([{"name": "Quotation 100 units"}, {"name": "Quotation elsewhere"}]), company=cls.e_company, object_type="order")
        cls._e_cost(s.plant, 6000, s.material, s.day, "variable", s.item)
        cls._e_cost(s.plant, 4440, s.overhead, s.day)
        cls._e_cost(s.office, 4340, s.overhead, s.day)
        cls._e_fact(s.produced, 100, s.day, s.item)
        cls._e_fact(s.hours, 50, s.day, s.item).center_id = s.plant
        cls._c_pool(s.plant, s.hours)
        process = cls._e_process("K3P")
        make = cls._e_activity("Make the item", "K3-MAKE", process, s.plant, "unit", s.hours)
        handle = cls._e_activity("Handle the order", "K3-HANDLE", process, s.office, "customer", s.orders)
        plant, office = cls._e_resource("K3 plant", "K3R1", s.plant), cls._e_resource("K3 offices", "K3R2", s.office)
        cls.costing = cls._c_costing(s, markup_percent=35)
        cls.abc = cls.env(user=cls.analyst)["cmc.abc.run"].create({
            "name": "ABC K3", "company_id": cls.e_company.id, "trace_direct": True, "output_measure_id": s.produced.id, **s.span,
            "resource_line_ids": [Command.create({"resource_id": res.id, "activity_id": act.id, "percent": 100}) for res, act in ((plant, make), (office, handle))],
            "line_ids": [cls._e_edge(make, s.item, 50), cls._e_edge(handle, s.order, 1), cls._e_edge(s.item, s.order, 100)],
        })
        cls.abc.action_compute()
        cls.abc.with_user(cls.controller).action_cmc_confirm()

    def _order(self, **vals):
        return Command.create({"product_id": self.k3.product.id, "quantity": 100, "cost_object_id": self.k3.order.id, **vals})

    def _assert_order(self, order, **expected):
        for fname, figure in expected.items():
            self.assertAlmostEqual(order[fname], figure, places=2, msg=fname)

    def test_ac08_quoted_order(self):
        # FS-0411 AC-08 / US-04: the 35 % on the traditional cost does not pay for the order
        comparison = self._c_comparison(order_ids=[self._order()])
        order = comparison.with_user(self.direction).order_ids
        self.assertAlmostEqual(self._c_line(comparison, self.k3.product).traditional_unit_cost, 104.40, places=2)
        self._assert_order(
            order, markup_percent=35, order_price=14094, traditional_cost=10440, abc_cost=14780, traditional_result=3654, abc_result=-686, abc_result_percent=-4.87)
        self.assertAlmostEqual(order.cost_difference_percent, 41.6, delta=0.05)
        # par. 8.5: what the order bears beyond the product is a row of the reconciliation
        self._c_assert_item(comparison, "period", 4340, 0)
        self._c_assert_item(comparison, "other_objects", 0, 4340)
        self._c_assert_item(comparison, "total", 14780, 14780)

    def test_order_with_its_own_price(self):
        # FS-0411 US-04: a quoted price or another mark-up replaces the one of the run
        comparison = self._c_comparison(order_ids=[self._order(price=15000), self._order(markup_percent=50)])
        typed, marked = comparison.order_ids
        self._assert_order(typed, order_price=15000, traditional_result=4560, abc_result=220, abc_result_percent=1.47)
        self._assert_order(marked, order_price=15660, abc_result=880)

    def test_order_without_a_cost_object(self):
        # FS-0411 US-04: a quotation ABC has not met yet costs its units, 10,440 / 100 each
        order = self._c_comparison(order_ids=[self._order(cost_object_id=False, quantity=20)]).order_ids
        self._assert_order(order, traditional_cost=2088, abc_cost=2088, order_price=2818.80, abc_result=730.80)

    def test_order_the_abc_run_does_not_hold(self):
        # FS-0411 US-04: no cost is not a cost of zero
        comparison = self._c_comparison(order_ids=[self._order(cost_object_id=self.k3.stranger.id)], compute=False)
        self._c_refused(comparison.action_compute, "Quotation elsewhere")

    def test_orders_are_locked_with_the_comparison(self):
        # AD-001: an input of a computed run
        comparison = self._c_comparison(order_ids=[self._order()])
        with self.assertRaises(UserError):
            comparison.order_ids.write({"price": 1})
        self.assertAlmostEqual(comparison.order_ids.order_price, 14094, places=2)


@tagged("post_install", "-at_install")
class TestFs0411Volume(ComparisonCase):
    """AD-114: results, flows and quotas are read in groups, never product by product."""

    @classmethod
    def _c_build(cls):
        row = {"volume": 100, "materials": 5, "hours": 10, "setups": 2, "moves": 1, "inspections": 3}
        cls.sources = {}
        for year, count in ((2026, 5), (2027, 50)):
            shop = cls._c_shop(year, {"V%s-%02d" % (year, index): row for index in range(count)}, code="V%s" % (year % 100))
            cls.sources[count] = (cls._c_costing(shop), cls._c_abc(shop))

    def _queries(self, call):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        call()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def test_queries_do_not_follow_the_products(self):
        # RF-ABC-033: ten times the products, the same reads (the inserts travel in batches)
        self._c_comparison(*self.sources[5])  # warms the caches of the registry
        counts, reads = {}, {}
        for size, sources in self.sources.items():
            comparison = self._c_comparison(*sources, compute=False)
            counts[size] = self._queries(comparison.action_compute)
            self.assertEqual(len(comparison.line_ids), size)
            reads[size] = self._queries(lambda comparison=comparison: comparison.with_user(self.direction).line_ids.read())
        self.assertLessEqual(counts[50] - counts[5], QUERY_TOLERANCE, counts)
        self.assertLessEqual(reads[50] - reads[5], QUERY_TOLERANCE, reads)
