"""K2 / AD-125 - every stored readonly field the cmc_target_lcc engines write is a declared run output (C9)."""

from odoo.tests import TransactionCase, tagged

try:
    from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs
except ImportError:  # why: K2 helper of B1, arrives with the rebase; until then this test is red, not the module
    undeclared_run_outputs = None


@tagged("post_install", "-at_install")
class TestRunOutputContract(TransactionCase):
    def test_k2_run_outputs_declared(self):
        # K2 / AD-125: nothing writable via RPC in draft that the engine overwrites (deploy_warning included)
        self.assertIsNotNone(undeclared_run_outputs, "cmc_base/tests/run_contract.py (K2, B1) is missing")
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_target_lcc"), [])
