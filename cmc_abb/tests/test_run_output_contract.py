"""AD-125 / K2 / M19: every stored readonly field written by the ABB engines is a declared output of its run.

``cmc.abb.run`` must wire ``OUTPUT_FIELDS`` (plus ``extrapolation_warning``, ``bottleneck_resource_id`` and the
F13 ``compute_warning``) into ``_cmc_output_fields``; ``cmc.abb.variance.run`` declares its header totals."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractAbb(TransactionCase):
    def test_ad125_abb_run_outputs_declared(self):
        # M19 / AD-125 / K2: an undeclared header total can be written via RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_abb"), [])
