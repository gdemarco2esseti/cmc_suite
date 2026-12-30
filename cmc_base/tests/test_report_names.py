from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestReportNames(TransactionCase):
    def test_one_action_per_report_name(self):
        """Printing resolves the action by report_name: a shared name renders the records of another model."""
        reports = self.env["ir.actions.report"].search([("model", "=like", "cmc.%")])
        for name, actions in reports.grouped("report_name").items():
            self.assertEqual(len(actions.mapped("model")), 1, f"{name}: {actions.mapped('model')}")
