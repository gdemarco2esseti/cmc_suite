"""RN-004 / RN-006 (DL-028): a production user whose work order rewrites the analytic line of a closed month is
refused, and the message tells them who can reopen the month (the core writes those lines in sudo).

FS-0108 (lotto E5) RN-111: the shop floor is never refused: the closed line is not rewritten, the difference is a line of the
first open month (AD-206)."""

from odoo import Command
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestF201ClosedPeriodMrp(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # why its own company: the checks of the close would read the entries of the database, whatever they are
        company = cls.env["res.company"].create({"name": "F201 MRP Company"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids))
        company.cmc_unclassified_threshold = 10**12
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)], limit=1)
        center = cls.env["account.analytic.account"].create({"name": "F201 MRP WC", "plan_id": plan.id, "company_id": company.id})
        workcenter = cls.env["mrp.workcenter"].create({
            "name": "F201 MRP WC", "costs_hour": 100, "analytic_distribution": {str(center.id): 100}, "company_id": company.id,
        })
        product = cls.env["product.product"].create({"name": "F201 MRP P", "is_storable": True})
        component = cls.env["product.product"].create({"name": "F201 MRP C", "is_storable": True})
        bom = cls.env["mrp.bom"].create({
            "product_tmpl_id": product.product_tmpl_id.id, "product_qty": 1,
            "bom_line_ids": [Command.create({"product_id": component.id, "product_qty": 1})],
            "operation_ids": [Command.create({"name": "op", "workcenter_id": workcenter.id, "time_cycle_manual": 60})],
        })
        production = cls.env["mrp.production"].create({"product_id": product.id, "bom_id": bom.id, "product_qty": 1})
        production.action_confirm()
        cls.workorder = production.workorder_ids
        cls.workorder.duration = 60
        cls.line = cls.workorder.wc_analytic_account_line_ids
        cls.operator = new_test_user(
            cls.env, login="f201_mrp_operator", name="F201 MRP Operator", groups="base.group_user,mrp.group_mrp_user",
            company_id=company.id, company_ids=[(6, 0, company.ids)],
        )
        month = cls.line[:1].date.replace(day=1)
        Period = cls.env["cmc.control.period"]
        period = Period.search([("company_id", "=", company.id), ("version_id", "=", False), ("date", "=", month)])
        (period or Period.create({"company_id": company.id, "date": month})).action_close()

    def test_rn006_operator_is_sent_to_the_controller(self):
        # FS-0108 (lotto E5) RN-111: no error any more; no pair on this work centre, so the closed line is kept as it was
        self.assertEqual(len(self.line), 1, "precondition: the work order wrote one analytic line")
        self.workorder.with_user(self.operator).duration = 90
        self.env.flush_all()
        self.assertAlmostEqual(self.line.amount, -100.0, places=2)
        added = self.workorder.sudo().wc_analytic_account_line_ids - self.line
        self.assertAlmostEqual(sum(added.mapped("amount")), -50.0, places=2)
        self.assertGreater(added.date, self.line.date)
