"""AD-125 / K2: every stored readonly field written by the ABC engine is a declared output of its run."""

from odoo.tests.common import TransactionCase, tagged

try:
    from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs
except ImportError:
    # why: the K2 helper ships with B1 (cmc_base); until the rebase the module must still load and this test be red
    undeclared_run_outputs = None


@tagged("post_install", "-at_install")
class TestRunOutputContractAbc(TransactionCase):
    def test_ad125_abc_run_outputs_declared(self):
        # AD-125 / K2: an undeclared output (e.g. total_object_cost) can be written via RPC on a draft run
        self.assertIsNotNone(undeclared_run_outputs, "K2 helper cmc_base/tests/run_contract.py missing")
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_abc"), [])
