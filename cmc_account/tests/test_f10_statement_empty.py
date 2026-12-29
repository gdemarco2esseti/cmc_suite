"""Lot F10 point 3: Export and Print of a statement with no rows compute it first."""

from unittest.mock import patch

from odoo.tests.common import tagged

from .e7_common import E7Common
from .f2_01b_common import OCT, OCT_END

REPORT = "cmc_account.action_report_cmc_coge_statement"


@tagged("post_install", "-at_install")
class TestF10StatementWithoutRows(E7Common):
    def _statement(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": OCT, "date_to": OCT_END}
        )
        self.assertFalse(statement.line_ids, "precondition: never computed")
        return statement

    def test_export_and_print_compute_first(self):
        statement = self._statement()
        statement.action_export_xlsx()
        self.assertTrue(statement.line_ids, "the export computes")
        statement = self._statement()
        html = self.env["ir.actions.report"].with_user(self.analyst)._render_qweb_html(REPORT, statement.ids)[0]
        self.assertTrue(statement.line_ids, "the print computes")
        self.assertIn(statement.line_ids[0].name.encode(), html)

    def test_no_row_at_all_still_exports(self):
        statement = self._statement()
        calls = []
        with patch.object(self.env.registry["cmc.coge.statement"], "_cmc_compute_lines", lambda records: calls.append(records.ids)):
            action = statement.action_export_xlsx()
            self.env["ir.actions.report"].with_user(self.analyst)._render_qweb_html(REPORT, statement.ids)
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertEqual(calls, [statement.ids] * 2, "one pass for each document")
