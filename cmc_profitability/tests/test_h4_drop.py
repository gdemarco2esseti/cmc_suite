"""FS-0308 AC-08 / AC-09: a decision that drops a customer or a channel takes its figures from a profitability run."""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .h4_common import H4Case


@tagged("post_install", "-at_install")
class TestProfitDrop(H4Case):
    def _drop(self, run, records, dimension="customer", **vals):
        decision = self.env["cmc.decision"].with_user(self.cmc_user).create({
            "name": "Drop", "decision_type": "drop_line", "company_id": self.company.id, "profit_run_id": run.id,
            "drop_dimension": dimension,
            "drop_object_ids": [Command.create({"res_model": record._name, "res_id": record.id}) for record in records], **vals,
        })
        decision.action_propose_entries()
        return decision

    def _from_row(self, row):
        action = row.with_user(self.cmc_user).action_cmc_evaluate_drop()
        return self.env["cmc.decision"].with_user(self.cmc_user).browse(action["res_id"])

    def _declare(self, decision, **amounts):
        for row in decision.drop_cost_ids:
            row.write({"avoidable_amount": amounts[row.source_key], "avoidable_reason": "Contracts that can be ended"})

    def test_ac08_customer_from_the_layered_profitability(self):
        run = self._h4_run()
        decision = self._from_row(self._row(run, "C5"))
        self.assertRecordValues(decision, [{"decision_type": "drop_line", "drop_dimension": "customer", "state": "draft"}])
        self.assertEqual(decision.profit_run_id, run)
        self.assertEqual(decision.drop_object_ids.mapped("res_id"), self.partners["C5"].ids)
        self.assertEqual({row.source_key: row.amount for row in decision.drop_cost_ids}, {"distribution": 35000.0, "service": 20000.0})
        self._declare(decision, distribution=10000, service=5000)
        decision.action_compute()
        self.assertRecordValues(decision, [{
            "lost_margin": 30000.0, "differential": -15000.0, "idle_capacity_cost": 40000.0, "verdict": "current",
            "company_cm1": run.contribution_total, "result_with": run.operating_profit, "result_without": run.operating_profit - 15000.0,
        }])

    def test_ac09_caution_label(self):
        self.partners["C5"].cmc_caution_label = "new"
        run = self._h4_run()
        decision = self._drop(run, self.partners["C5"])
        self.assertEqual(decision.caution_warning, 'Customer marked "new": evaluate the life cycle before dropping it.')
        self.assertFalse(self._drop(run, self.partners["C1"]).caution_warning)

    def test_channel_specific_costs(self):
        run = self._h4_run()
        decision = self._from_row(run.channel_ids.filtered(lambda row: row.channel_value_id == self.ecommerce))
        self.assertEqual(decision.drop_object_ids.mapped("res_id"), self.ecommerce.ids)
        self.assertEqual(decision.drop_cost_ids.mapped("amount"), [25000.0])
        decision.action_compute()
        # C4 + C5: revenue 250,000, variable 175,000
        self.assertRecordValues(decision, [{"lost_margin": 75000.0, "differential": -75000.0, "idle_capacity_cost": 25000.0}])

    def test_source_used_and_not_confirmed(self):
        run = self._h4_run()
        decision = self._drop(run, self.partners["C5"])
        self.assertEqual(decision.source_warning, "The source run is not confirmed.")
        decision.action_compute()
        with self.assertRaises(UserError):
            run.action_reset_to_draft()

    def test_one_source_only(self):
        run = self._h4_run()
        margin = self.env["cmc.margin.run"].create({
            "name": "M", "company_id": self.company.id, "date_from": run.date_from, "date_to": run.date_to,
            "scheme_id": self.env["cmc.margin.scheme"].search([("company_id", "=", self.company.id)], limit=1).id,
        })
        with self.assertRaisesRegex(ValidationError, "one source"):
            self._drop(run, self.partners["C5"], margin_run_id=margin.id)

    def test_other_dimensions_refused(self):
        run = self._h4_run()
        with self.assertRaisesRegex(UserError, "customers and channels"):
            self._drop(run, self.products["PA"], dimension="product")

    def test_draft_run_refused(self):
        run = self._h4_run(compute=False)
        with self.assertRaises(UserError):
            self._drop(run, self.partners["C5"])

    def test_direction_cannot_evaluate(self):
        run = self._h4_run()
        with self.assertRaises(AccessError):
            self._row(run, "C5").with_user(self.direction_user).action_cmc_evaluate_drop()
