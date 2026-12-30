"""K2 / AD-125 - the run output contract holds for every installed cmc_* module, not only the ones with their own test."""

from odoo.tests import TransactionCase, tagged

from .run_contract import _run_models, undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractAll(TransactionCase):
    def test_k2_all_installed_modules(self):
        modules = self.env["ir.module.module"].search([("name", "=like", "cmc\\_%"), ("state", "=", "installed")])
        for module in modules.mapped("name"):
            with self.subTest(module=module):
                self.assertEqual(undeclared_run_outputs(self.env, module), [])

    def test_outputs_are_not_copied(self):
        # DL-515: create() refuses the figures of a compute, a run whose copy carries them could not be duplicated
        for model in _run_models(self.env):
            with self.subTest(model=model._name):
                self.assertEqual([
                    name for name in model._cmc_extended("_cmc_output_fields")
                    if (field := model._fields[name]).store and field.copy and not field.relational and not field.compute], [])
