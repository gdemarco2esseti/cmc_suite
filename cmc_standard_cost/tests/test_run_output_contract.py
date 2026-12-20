"""K2 / AD-125 - every run of cmc_standard_cost declares the stored header fields its engine writes."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractStandardCost(TransactionCase):
    def test_cmc_standard_cost_runs_declare_their_outputs(self):
        # K2 / AD-125: no stored read-only engine field of cmc_standard_cost is left writable over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_standard_cost"), [])

    def test_m120_compute_warning_is_an_output(self):
        # K2 / M120: the semi-variable warning of the standard variance run is an engine output
        self.assertIn("compute_warning", self.env["cmc.standard.variance.run"]._cmc_output_fields)
