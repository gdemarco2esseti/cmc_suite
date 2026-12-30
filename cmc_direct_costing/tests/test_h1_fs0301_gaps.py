"""FS-0301, gaps of the screens: names of the preloaded schemes, total of the Responsible, print of the statement."""

from odoo.tests.common import tagged

from .test_h1_fs0301 import AlfaCase


@tagged("post_install", "-at_install")
class TestFs0301Gaps(AlfaCase):
    def _names(self):
        schemes = self.env["cmc.margin.scheme"].search([("company_id", "=", self.alfa.id)]).with_context(lang="it_IT")
        return {scheme.scheme_type: scheme.name for scheme in schemes}

    def test_preloaded_schemes_translated_when_the_language_is_loaded(self):
        self.env["res.lang"]._activate_lang("it_IT")
        module = self.env["ir.module.module"].search([("name", "=", "cmc_direct_costing")])
        schemes = self.env["cmc.margin.scheme"].search([("company_id", "=", self.alfa.id)])
        # as on a database where the language comes after the schemes
        for scheme in schemes:
            scheme.update_field_translations("name", {"it_IT": scheme.with_context(lang="en_US").name})
        module._update_translations(["it_IT"])
        self.assertEqual(self._names(), {"simple": "Direct costing semplice", "evolved": "Direct costing evoluto (prodotto - famiglia)"})

    def test_name_changed_by_a_person_stays(self):
        self.env["res.lang"]._activate_lang("it_IT")
        self._alfa_scheme("simple").with_context(lang="it_IT").name = "Il nostro"
        self.env["res.company"]._cmc_ensure_margin_schemes()
        self.assertEqual(self._names()["simple"], "Il nostro")

    def test_total_of_the_responsible_is_named(self):
        run = self._alfa_run()
        self.assertEqual(self._alfa_statement(run).cmc_reclass_json["total_label"], "Total")
        self.assertEqual(self._alfa_statement(run, user="responsible").cmc_reclass_json["total_label"], "Total of your centers")

    def _render(self, statement):
        report = self.env["ir.actions.report"].with_user(statement.env.user)
        return report._render_qweb_html("cmc_direct_costing.report_margin_statement", statement.ids)[0].decode()

    def test_print_shows_what_the_user_sees(self):
        run = self._alfa_run()
        direction = self._alfa_statement(run)
        printed = direction._cmc_print()
        self.assertIn("Check: input costs", printed["check"])
        self.assertEqual([column["label"] for block in printed["blocks"] for column in block][:4], ["P1", "P2", "P3", "Total"])
        self.assertIn("Common fixed costs", self._render(direction))

        responsible = self._alfa_statement(run, user="responsible")
        printed = responsible._cmc_print()
        self.assertFalse(printed["check"])
        self.assertEqual([column["label"] for block in printed["blocks"] for column in block], ["P3", "Total of your centers"])
        html = self._render(responsible)
        for hidden in ("Common fixed costs", "Check: input costs", "1,220,000", "1.220.000"):
            self.assertNotIn(hidden, html)

    def test_print_splits_columns_and_shows_points(self):
        run = self._alfa_run()
        printed = self._alfa_statement(run, compare_id=self._alfa_run().id)._cmc_print()
        # a column, its comparison and its variance are never separated
        self.assertEqual([len(block) for block in printed["blocks"]], [6, 6])
        margin = next(row for row in printed["rows"] if row["label"] == "1st margin %")
        variance = next(column["key"] for column in printed["blocks"][0] if column.get("variance_of"))
        self.assertEqual(margin["cells"][variance], "0,0 p.p.")
