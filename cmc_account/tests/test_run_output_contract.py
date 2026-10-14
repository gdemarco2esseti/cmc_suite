"""K2 / AD-125 - every run of cmc_account declares the stored header fields its engine writes."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractAccount(TransactionCase):

    def test_cmc_account_runs_declare_their_outputs(self):
        # K2 / AD-125: no stored read-only engine field of cmc_account is left writable over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_account"), [])

    def test_reconciliation_declares_excluded_amount(self):
        # K2 / M30: the new term of the reconciliation is an engine output, refused to a client write
        self.assertIn("excluded_amount", self.env["cmc.coge.reconciliation"]._cmc_output_fields)
