"""K2 / AD-125 - every run of cmc_base declares the stored header fields its engine writes."""

from odoo.tests.common import TransactionCase, tagged

from .run_contract import _run_models, undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContract(TransactionCase):

    def test_cmc_base_runs_declare_their_outputs(self):
        # K2 / AD-125: no stored read-only engine field of cmc_base is left writable over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_base"), [])

    def test_helper_sees_the_run_models(self):
        # K2: the helper examines every concrete model inheriting cmc.run.mixin (closing and allocation of cmc_base)
        names = {model._name for model in _run_models(self.env)}
        self.assertTrue({"cmc.closing.run", "cmc.allocation", "cmc.plan.version"} <= names)
        self.assertNotIn("cmc.run.mixin", names)
