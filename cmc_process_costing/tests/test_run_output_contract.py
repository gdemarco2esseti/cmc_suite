"""K2 / AD-125 - the process run declares the stored header fields its engine writes (``_cmc_output_fields``)."""

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestProcessRunOutputContract(TransactionCase):
    def test_k2_process_runs_declare_their_outputs(self):
        # K2 / AD-125: no stored read-only engine field of cmc_process_costing is left writable over RPC on a draft run
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_process_costing"), [])

    def test_k2_user_cannot_write_an_output_on_a_draft_run(self):
        # K2 / AD-125: a CMC user cannot type a header total on a draft run (only Compute writes it)
        company = self.env.company
        user = new_test_user(
            self.env, login="c5_k2_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=company.id, company_ids=[Command.set(company.ids)],
        )
        plan = self.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        center = self.env["account.analytic.account"].create(
            {"name": "C5 K2 dept", "plan_id": plan.id, "cmc_center_type": "final", "company_id": company.id}
        )
        product = self.env["product.product"].create({"name": "C5 K2 output"})
        run = self.env["cmc.process.run"].with_user(user).create({
            "name": "C5 K2", "company_id": company.id, "center_id": center.id, "product_id": product.id,
            "date_from": "2026-03-01", "date_to": "2026-03-31",
        })
        with self.assertRaises(UserError):
            run.write({"transferred_out_cost": 999.0})
