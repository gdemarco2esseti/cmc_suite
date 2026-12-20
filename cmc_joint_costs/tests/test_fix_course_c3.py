"""Corsia C3 (fix anomalie pre-corso) - cmc_joint_costs: red tests written before the fix.

Sources: video-guide/cmc/corso/ADR_fix.md (F33, M74, M75, M77) and DISPATCH_fix.md section 1 (K1, K13).

CONTRACT (for the model-dev of the lane)
- F33: ``cmc.joint.run`` refuses ``date_from > date_to`` (SQL CHECK or ValidationError). The constant-margin
  error names the product with the negative share and blames ITS separable cost against its sales value net of
  the average margin (no more "the total cost exceeds the total sales value", false when only one product is
  negative).
- M74 / K13: results are created by the engine in sudo; ACL of ``group_cmc_user`` on ``cmc.joint.result`` =
  ``1,0,0,0``. Compute and reset keep working for the user.
- M75 / K1: card ``joint_costs.run`` follows the period rule (intersecting run first, ``date_to desc, id desc``;
  else the latest, ``scope = 'out_of_period'``).
- M77: a by-product with NEGATIVE NRV is a disposal cost of the joint process: ``-NRV`` is ADDED to the pool of the
  main products; the by-product result row carries ``allocated_joint_cost = NRV`` (negative, the explanatory
  row) so that Σ allocated_joint_cost of all rows = ``joint_cost``. ``test_byproduct_netting`` unchanged.
"""

from datetime import date

import psycopg2

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE


@tagged("post_install", "-at_install")
class TestFixC3Joint(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"]
        cls.pA, cls.pB, cls.pC = Product.create([{"name": "C3 A"}, {"name": "C3 B"}, {"name": "C3 C"}])
        cls.user = new_test_user(cls.env, login="c3_joint_user", groups="base.group_user,cmc_base.group_cmc_user")

    def _run(self, method, joint_cost, lines, compute=True, env=None):
        run = (env or self.env)["cmc.joint.run"].create({
            "name": "C3 JC", "method": method, "joint_cost": joint_cost, "line_ids": [(0, 0, ln) for ln in lines],
        })
        if compute:
            run.action_compute()
        return run

    def _res(self, run, product):
        return run.result_ids.filtered(lambda r: r.product_id == product)

    # ---- F33 ----------------------------------------------------------------

    def test_f33_dates_ordered(self):
        # F33: a start date after the end date is refused, as in every other run of the suite
        # why not assertRaises((A, B)): Odoo's _assertRaises rejects a tuple; a SQL CHECK or a constraint both pass
        try:
            with self.env.cr.savepoint(), mute_logger("odoo.sql_db"):
                self.env["cmc.joint.run"].create({
                    "name": "C3 bad dates", "joint_cost": 100, "date_from": date(2026, 3, 31), "date_to": date(2026, 3, 1),
                })
                self.env.flush_all()
        except (ValidationError, psycopg2.errors.CheckViolation):
            return
        self.fail("a joint run ending before it starts was accepted")

    def test_f33_constant_gm_message_blames_the_product(self):
        # F33: total cost 9,750 + 11,900 = 21,650 < sales 22,000, yet A gets a negative share: the message must
        # name A and its separable cost, not claim the total cost exceeds the total sales
        with self.assertRaises(UserError) as caught:
            self._run("constant_gm", 9750, [
                {"product_id": self.pA.id, "quantity": 1, "unit_sales_value": 1000, "separable_cost": 990},
                {"product_id": self.pB.id, "quantity": 1, "unit_sales_value": 21000, "separable_cost": 10910},
            ])
        message = str(caught.exception)
        self.assertIn(self.pA.display_name, message)
        self.assertNotIn(self.pB.display_name, message)
        self.assertIn("separable cost", message.lower())
        self.assertNotIn("exceeds the total sales value", message)

    # ---- M74 ----------------------------------------------------------------

    def _main_lines(self):
        return [{"product_id": self.pA.id, "quantity": 60}, {"product_id": self.pB.id, "quantity": 40}]

    def test_m74_user_computes_results_in_sudo(self):
        # M74: the CMC user computes and resets; the result rows are the engine's
        run = self._run("physical", 1000, self._main_lines(), compute=False).with_user(self.user)
        run.action_compute()
        self.assertEqual(len(run.result_ids), 2)
        run.action_reset_to_draft()
        self.assertFalse(run.result_ids)

    def test_m74_user_results_acl_read_only(self):
        # M74 / K13: results are read-only for the user (ACL 1,0,0,0), as in every other module of the suite
        Result = self.env["cmc.joint.result"].with_user(self.user)
        self.assertTrue(Result.has_access("read"))
        for operation in ("write", "create", "unlink"):
            with self.subTest(operation=operation):
                self.assertFalse(Result.has_access(operation), "user still has %s on cmc.joint.result" % operation)

    # ---- M77 ----------------------------------------------------------------

    def test_m77_negative_nrv_byproduct_charges_the_mains(self):
        # M77: C sells 10 but costs 50 to finish: NRV -40 is a disposal cost of the joint process, added to the
        # pool of the mains (1,040 split 60/40), and the by-product row carries the -40 that explains it
        run = self._run("physical", 1000, [
            *self._main_lines(),
            {"product_id": self.pC.id, "quantity": 10, "unit_sales_value": 1, "separable_cost": 50, "is_byproduct": True},
        ])
        self.assertEqual(self._res(run, self.pA).allocated_joint_cost, 624.0)
        self.assertEqual(self._res(run, self.pB).allocated_joint_cost, 416.0)
        byproduct = self._res(run, self.pC)
        self.assertRecordValues(byproduct, [{"is_byproduct": True, "allocated_joint_cost": -40.0, "separable_cost": 50.0}])
        self.assertEqual(sum(run.result_ids.mapped("allocated_joint_cost")), 1000.0)  # conservation

    def test_m77_negative_nrv_without_main_product_raises(self):
        # M77: a disposal cost needs a main product to bear it
        with self.assertRaises(UserError):
            self._run("physical", 0, [
                {"product_id": self.pC.id, "quantity": 10, "unit_sales_value": 1, "separable_cost": 50, "is_byproduct": True},
            ])


@tagged("post_install", "-at_install")
class TestFixC3JointDashboard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "C3 Dash Joint"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="c3_dash_joint_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    def _data(self):
        # frozen-clock free: a closed past year, so "today" is never inside the period
        return self.env["cmc.cockpit"].with_user(self.user).with_context(
            allowed_company_ids=[self.company.id]).get_dashboard_data({"kind": "year", "ref": "2025-06-15"})

    def _make_run(self, joint_cost, date_from, date_to):
        run = self.env["cmc.joint.run"].create({
            "name": "C3 JOINT %s" % joint_cost, "company_id": self.company.id, "joint_cost": joint_cost,
            "date_from": date_from, "date_to": date_to,
        })
        run.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": "done"})
        return run

    def _card(self):
        return next(item for item in self._data()["cards"] if item["key"] == "joint_costs.run")

    def test_m75_card_prefers_the_run_of_the_period(self):
        # M75 / AD-123: an older-id run of the period wins over a newer-id run of another year
        self._make_run(2025.0, date(2025, 1, 1), date(2025, 12, 31))
        self._make_run(2026.0, date(2026, 1, 1), date(2026, 3, 31))
        card = self._card()
        self.assertIn(2025.0, [f["raw"] for f in card["figures"]])
        self.assertEqual(card.get("scope"), "period")

    def test_m75_card_flags_out_of_period(self):
        # M75 / K1: only a run of another year -> shown, flagged out of period
        self._make_run(2026.0, date(2026, 1, 1), date(2026, 3, 31))
        card = self._card()
        self.assertEqual(card.get("scope"), "out_of_period")
        self.assertFalse(card["in_period"])
