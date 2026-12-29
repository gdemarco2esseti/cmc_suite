"""UX findings of spec 03 (margin statement and CVR) and second ronin pass on the margin run."""

from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .h1_common import NOVEMBER
from .h2_common import CvrMixin

CHANGED = "Source data changed after the confirmation"
CENTER_NOTE = "The common costs booked on the center are not included"


@tagged("post_install", "-at_install")
class TestUxMarginDrill(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._alfa_setup()

    def _listed_total(self, action):
        """The total the list of a drill-down shows: the one summed column that is not hidden."""
        view_id = next(view_id for view_id, view_type in action["views"] if view_type == "list")
        model = self.env[action["res_model"]].with_user(self.users["analyst"])
        arch = etree.fromstring(model.get_view(view_id, "list")["arch"])
        fields = {node.get("name") for node in arch.iter("field") if node.get("column_invisible") not in ("1", "True")}
        self.assertIn("product_id", fields)
        summed = [
            node.get("name") for node in arch.iter("field")
            if node.get("sum") and not safe_eval(node.get("column_invisible") or "False", {"context": action["context"]})
        ]
        self.assertEqual(len(summed), 1, summed)
        return sum(model.search(action["domain"]).mapped(summed[0]))

    def test_f04_total_of_the_list_is_the_figure(self):
        statement = self._alfa_statement(self._alfa_run(), user="analyst", group_by="product_family")
        for row, column, expected in (
            ("quantity", "P2", 8000), ("revenue", "total", 1220000), ("variable", "P1", 300000), ("cm1", "P1", 200000),
            ("cm2", "total", 446000 - 100000), ("specific_1", "P3", 70000),
        ):
            with self.subTest(row=row, column=column):
                key = column if column == "total" else self._alfa_column(column)
                figure = self._alfa_rows(statement)[row]
                shown = figure["total"] if column == "total" else figure["values"][key]
                self.assertAlmostEqual(self._listed_total(statement.action_drill_down(row, key)), shown, places=2)
                if row != "cm2":
                    self.assertAlmostEqual(shown, expected, places=2)

    def test_f09_print_has_no_empty_column(self):
        statement = self._alfa_statement(self._alfa_run())
        html = self.env["ir.actions.report"]._render_qweb_html("cmc_direct_costing.report_margin_statement", statement.ids)[0]
        tables = etree.HTML(html).xpath("//table[contains(@class, 'cmc_margin_print')]")
        self.assertTrue(tables)
        for table in tables:
            headers = table.xpath("./thead/tr/th")
            self.assertTrue(all("".join(header.itertext()).strip() for header in headers), "empty column in the print")

    def test_center_note_for_the_responsible_only(self):
        run = self._alfa_run()
        for dimension, user, noted in (("center", "responsible", True), ("center", "direction", False), ("product", "responsible", False)):
            with self.subTest(dimension=dimension, user=user):
                statement = self._alfa_statement(run, dimension=dimension, user=user)
                self.assertEqual(CENTER_NOTE in statement.cmc_reclass_json["note"], noted)
                self.assertEqual(CENTER_NOTE in statement._cmc_print()["note"], noted)

    def test_center_columns_and_costs_without_center_add_up(self):
        self._alfa_revenue(1000, quantity=10, product="P1", channel="retail")  # no center: the "Not set" column
        self._alfa_cost("administration", 700, "fixed", channel="retail")  # common, no center: on no column
        run = self._alfa_run()
        rows = self._alfa_rows(self._alfa_statement(run, dimension="center"))
        outside = run.fact_ids.filtered(
            lambda fact: fact.bucket == "unclassified" or (fact.bucket in ("common", "specific") and not fact.center_id))
        self.assertAlmostEqual(rows["revenue"]["values"]["center-0"], 1000, places=2)
        self.assertAlmostEqual(sum(rows["revenue"]["values"].values()), rows["revenue"]["total"], places=2)
        columns = sum(
            sign * sum(rows[name]["values"].values())
            for name, sign in (("revenue", 1), ("variable", -1), ("specific_dimension", -1)))
        self.assertAlmostEqual(columns - sum(outside.mapped("amount")), run.result, places=2)


@tagged("post_install", "-at_install")
class TestUxMarginDigest(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._alfa_setup()

    def _confirmed(self):
        run = self._alfa_run()
        run.with_user(self.users["controller"]).action_cmc_confirm()
        self.assertFalse(run.input_warning)
        return run

    def _warning(self, run):
        self.env.flush_all()
        run.invalidate_recordset()
        return run.input_warning or ""

    def _line(self, nature, product=None):
        domain = [("company_id", "=", self.alfa.id), ("cmc_cost_element_id", "=", self.natures[nature].id)]
        if product:
            domain.append(("product_id", "=", self.products[product].id))
        return self.env["account.analytic.line"].search(domain, limit=1)

    def test_discarded_keys_of_a_common_cost_are_no_change(self):
        run = self._confirmed()
        self._line("rent").write({"partner_id": self.customer.id, self.channel_column: self.channels["online"].id})
        self.assertEqual(self._warning(run), "")

    def test_a_cost_object_splitting_a_group_is_no_change(self):
        self._alfa_cost("materials", 100, "variable", product="P1", center="F1", channel="retail")
        run = self._confirmed()
        obj = self.env["cmc.cost.object"]._cmc_ensure_objects(self.products["P1"], self.alfa, "product")
        self._line("materials", "P1").cmc_cost_object_id = obj
        self.assertEqual(self._warning(run), "")

    def test_specificity_of_the_nature_is_a_change(self):
        run = self._confirmed()
        self.natures["moulds"].cmc_specificity = "common"
        self.assertIn(CHANGED, self._warning(run))

    def test_destination_of_the_nature_is_a_change(self):
        run = self._confirmed()
        self.natures["materials"].cmc_variable_destination = "commercial"
        self.assertIn(CHANGED, self._warning(run))

    def test_category_of_a_product_is_a_change(self):
        run = self._confirmed()
        self.products["P1"].categ_id = self.families["F3"]
        self.assertIn(CHANGED, self._warning(run))

    def test_measures_of_the_indirect_driver_are_a_change(self):
        self._alfa_energy(hours={"P1": 100, "P2": 200})
        run = self._confirmed()
        self.env["cmc.measure.quantity"].search(
            [("company_id", "=", self.alfa.id), ("driver_id", "=", self.machine_hours.id)], limit=1).quantity = 500
        self.assertIn(CHANGED, self._warning(run))


@tagged("post_install", "-at_install")
class TestUxCvr(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cvr_setup()

    def test_f05_empty_analysis_no_alarm_and_fixed_cost_typeable(self):
        with Form(self.env["cmc.cvr.analysis"].with_user(self.users["analyst"])) as form:
            self.assertFalse(form.breakeven_missing)
            form.fixed_cost = 1000
            form.price_unit = 10
            form.variable_unit = 12
            self.assertTrue(form.breakeven_missing)
        self.assertEqual(form.record.fixed_cost, 1000)
        arch = etree.fromstring(self.env["cmc.cvr.analysis"].get_view(self.env.ref("cmc_direct_costing.view_cmc_cvr_form").id, "form")["arch"])
        self.assertEqual(arch.xpath("//widget[@name='web_ribbon']")[0].get("invisible"), "not breakeven_missing")

    def test_f06_incomplete_source_is_said(self):
        run = self._alfa_run()
        for vals, missing in (
            ({"source_type": "margin_run"}, "Direct Costing Run"),
            ({"source_type": "margin_run", "margin_run_id": run.id}, "Object"),
            ({"source_type": "margin_run", "margin_run_id": run.id, "object_type": "product"}, "Product"),
            ({"source_type": "margin_run", "margin_run_id": run.id, "object_type": "product_family"}, "Product Family"),
            ({"source_type": "version"}, "Version"),
            ({"source_type": "margin_run", "margin_run_id": run.id, "is_multiproduct": True}, "Mix"),
        ):
            analysis = self._cvr(**vals, date_from=NOVEMBER["date_from"], date_to=NOVEMBER["date_to"])
            for method in ("action_load_source", "action_recompute"):
                with self.subTest(missing=missing, method=method):
                    self._assert_refused(UserError, getattr(analysis, method), "Choose", missing)

    def test_f07_scenario_has_its_figures_before_the_save(self):
        analysis = self._delta()
        with Form(analysis) as form:
            with form.scenario_ids.new() as scenario:
                scenario.name = "Price -5%, volume +10%"
                scenario.price_mode = "percent"
                scenario.price_input = -5
                scenario.volume_mode = "percent"
                scenario.volume_input = 10
                self.assertAlmostEqual(scenario.operating_result, 19200, places=2)
                self.assertAlmostEqual(scenario.delta_result, -800, places=2)
            row = next(row for row in form.comparison_json["rows"] if row["key"] == "operating_result")
            self.assertEqual([round(value, 2) for value in row["values"].values()][1:], [19200.0], "the table under the list, before the save")
        self.assertAlmostEqual(analysis.scenario_ids.operating_result, 19200, places=2)

    def test_f08_percentages_in_the_language_of_the_user(self):
        self.env["res.lang"]._activate_lang("it_IT")
        analysis = self._delta(alt_variable_unit=8.0, alt_fixed_cost=70000.0).with_context(lang="it_IT")
        for html in (analysis.iso_profit_html, analysis.structure_html):
            self.assertRegex(str(html), r"\d,\d\d")
            self.assertNotRegex(str(html), r"\.\d\d(?!\d)")


@tagged("post_install", "-at_install")
class TestCvrTypedFigures(TransactionCase):
    def test_negative_quantities_are_refused(self):
        for vals in ({"fixed_cost": -1000}, {"volume": -100}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.env["cmc.cvr.analysis"].create({"name": "CVR", "price_unit": 50, "variable_unit": 30, **vals})
