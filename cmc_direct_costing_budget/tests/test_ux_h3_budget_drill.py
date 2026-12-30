from lxml import etree

from odoo.tests.common import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_direct_costing.tests.h1_common import AlfaMixin

from . import test_h1_fs0301_budget as base


@tagged("post_install", "-at_install")
class TestUxBudgetDrill(AlfaMixin, TransactionCase):
    _version = base.TestFs0301Budget._version

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._alfa_setup()

    def test_f04_total_of_the_budget_list_is_the_figure(self):
        run = self._alfa_run(version_id=self._version().id)
        statement = self._alfa_statement(run, user="analyst")
        for row in ("revenue", "variable", "cm1"):
            with self.subTest(row=row):
                action = statement.action_drill_down(row, "total")
                view_id = next(view_id for view_id, view_type in action["views"] if view_type == "list")
                model = self.env["cmc.budget.line"].with_user(self.users["analyst"])
                arch = etree.fromstring(model.get_view(view_id, "list")["arch"])
                summed = [
                    node.get("name") for node in arch.iter("field")
                    if node.get("sum") and not safe_eval(node.get("column_invisible") or "False", {"context": action["context"]})
                ]
                self.assertEqual(len(summed), 1, summed)
                total = sum(model.search(action["domain"]).mapped(summed[0]))
                self.assertAlmostEqual(total, self._alfa_rows(statement)[row]["total"], places=2)
