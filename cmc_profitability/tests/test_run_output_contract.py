"""M102 / K2 (AD-125): every stored engine output of the cmc_profitability runs is declared in ``_cmc_output_fields``.

``cmc.profit.run`` (OUTPUT_FIELDS, ``missing_cost_product_ids``, M105 ``abc_coverage_pct``) and
``cmc.transfer.charge`` (provider_cost ... internal_margin_total): a draft run refuses them over RPC.
"""

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.tests.run_contract import undeclared_run_outputs


@tagged("post_install", "-at_install")
class TestRunOutputContract(TransactionCase):
    def test_m102_outputs_declared(self):
        # M102 / AD-125: no undeclared stored read-only engine field in cmc_profitability
        self.assertEqual(undeclared_run_outputs(self.env, "cmc_profitability"), [])

    def test_m102_draft_run_refuses_output_write(self):
        # M102: the CMC user cannot slip a header total into a draft run over RPC
        company = self.env["res.company"].create({"name": "C8 contract"})
        user = new_test_user(self.env, login="c8_contract_user", groups="base.group_user,cmc_base.group_cmc_user",
                             company_id=company.id, company_ids=[Command.set(company.ids)])
        env = self.env(user=user, context=dict(self.env.context, allowed_company_ids=company.ids))
        run = env["cmc.profit.run"].create({"name": "C8 draft", "company_id": company.id,
                                            "date_from": "2027-03-01", "date_to": "2027-03-31"})
        for vals in ({"revenue_total": 1.0}, {"unassigned_cost": -1.0}, {"missing_cost_product_ids": [Command.clear()]}):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                run.write(vals)
