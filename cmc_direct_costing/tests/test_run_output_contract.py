"""K2 / AD-125 - every stored readonly field written by the engine of a cmc_direct_costing run is declared as output."""

import importlib

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRunOutputContract(TransactionCase):
    def test_k2_run_outputs_declared(self):
        # K2 / AD-125: an undeclared output can be written over RPC on a draft run; the helper is cmc_base's (B1)
        try:
            run_contract = importlib.import_module("odoo.addons.cmc_base.tests.run_contract")
        except ImportError:
            self.fail("cmc_base/tests/run_contract.py (K2 helper undeclared_run_outputs) is missing")
        self.assertEqual(run_contract.undeclared_run_outputs(self.env, "cmc_direct_costing"), [])
