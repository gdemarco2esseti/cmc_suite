"""K2 / AD-125: every stored read-only field the engine of a cmc_fin_analysis run writes is a declared output."""

from odoo.tests import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContract(TransactionCase):
    def test_k2_run_outputs_declared(self):
        # K2 / AD-125: an undeclared header output could be written over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_fin_analysis"), [])
