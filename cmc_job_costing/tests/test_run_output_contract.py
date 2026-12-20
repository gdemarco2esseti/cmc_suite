"""AD-125 / K2: every stored readonly field written by the job costing engines is a declared output of its run."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContractJob(TransactionCase):
    def test_ad125_job_runs_outputs_declared(self):
        # AD-125 / K2: cmc.job.cost.run (overhead and WIP totals) and cmc.evm.run (BAC, PV, EV, AC, indices) totals
        # must not be writable via RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_job_costing"), [])
