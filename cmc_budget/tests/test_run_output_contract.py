"""K2 / AD-125 - every run of cmc_budget declares the stored header fields its engine writes."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractBudget(TransactionCase):
    def test_cmc_budget_runs_declare_their_outputs(self):
        # K2 / AD-125: no stored read-only engine field of cmc_budget is left writable over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_budget"), [])
