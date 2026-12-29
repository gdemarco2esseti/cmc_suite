"""The cost (computed, not stored) has its group and total figures: the opposite of those of the analytic amount."""

from datetime import date

from odoo import Command
from odoo.tests.common import TransactionCase, new_test_user, tagged

MEASURES = ("sum", "avg", "sum_currency")


@tagged("post_install", "-at_install")
class TestCostAmountAggregate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Line = cls.env["account.analytic.line"]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.mine, cls.theirs = cls.env["account.analytic.account"].create([
            {"name": name, "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.env.company.id}
            for name in ("Aggregate mine", "Aggregate theirs")
        ])
        cls.Line.create([
            {"name": "aggregate", "account_id": center.id, "amount": amount, "date": date(2031, 3, 10)}
            for center, amount in ((cls.mine, -100.0), (cls.mine, -50.0), (cls.mine, 20.0), (cls.theirs, -900.0))
        ])
        cls.domain = [("account_id", "in", (cls.mine | cls.theirs).ids)]
        cls.analyst = new_test_user(cls.env, login="agg_analyst", groups="base.group_user,cmc_base.group_cmc_user")
        cls.responsible = new_test_user(cls.env, login="agg_responsible", groups="base.group_user,cmc_base.group_cmc_responsible")
        cls.env["cmc.responsibility.center"].create(
            {"name": "Aggregate own", "owner_id": cls.responsible.id, "center_ids": [Command.set(cls.mine.ids)]}
        )

    def _rows(self, user, field, groupby):
        specs = ["%s:%s" % (field, func) for func in MEASURES]
        return self.Line.with_user(user)._read_group(self.domain, groupby, specs)

    def test_fields_get(self):
        for user in (self.analyst, self.responsible):
            with self.subTest(user=user.login):
                description = self.Line.with_user(user).fields_get(["cmc_cost_amount"], ["aggregator"])
                self.assertEqual(description["cmc_cost_amount"].get("aggregator"), "sum")

    def test_groups_and_total(self):
        """The Analyst: 130.00 and 900.00, total 1,030.00. The Responsible: his centre only."""
        for user, groups, total in ((self.analyst, {self.mine: 130.0, self.theirs: 900.0}, 1030.0), (self.responsible, {self.mine: 130.0}, 130.0)):
            with self.subTest(user=user.login):
                rows = self._rows(user, "cmc_cost_amount", ["account_id"])
                self.assertEqual({account: values[0] for account, *values in rows}, groups)
                for (account, *costs), (other, *amounts) in zip(rows, self._rows(user, "amount", ["account_id"]), strict=True):
                    self.assertEqual((account, costs), (other, [-value for value in amounts]))
                (costs,), (amounts,) = self._rows(user, "cmc_cost_amount", []), self._rows(user, "amount", [])
                self.assertEqual((costs[0], costs), (total, tuple(-value for value in amounts)))

    def test_web_read_group_as_the_list(self):
        """The aggregates the list asks for a monetary column, on the groups it opens."""
        aggregates = ["cmc_cost_amount:sum", "currency_id:array_agg_distinct", "cmc_cost_amount:sum_currency"]
        result = self.Line.with_user(self.analyst).web_read_group(self.domain, ["account_id"], aggregates)
        self.assertEqual(
            {group["account_id"][0]: (group["cmc_cost_amount:sum"], group["cmc_cost_amount:sum_currency"]) for group in result["groups"]},
            {self.mine.id: (130.0, 130.0), self.theirs.id: (900.0, 900.0)},
        )

    def test_other_aggregates_are_refused_as_before(self):
        with self.assertRaises(ValueError):
            self.Line._read_group(self.domain, [], ["cmc_cost_amount:max"])
