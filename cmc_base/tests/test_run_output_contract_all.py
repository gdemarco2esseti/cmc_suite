"""K2 / AD-125 - the run output contract holds for every installed cmc_* module, not only the ones with their own test."""

from odoo.tests import TransactionCase, tagged

from .run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractAll(TransactionCase):
    def test_k2_all_installed_modules(self):
        modules = self.env["ir.module.module"].search([("name", "=like", "cmc\\_%"), ("state", "=", "installed")])
        for module in modules.mapped("name"):
            with self.subTest(module=module):
                self.assertEqual(undeclared_run_outputs(self.env, module), [])
