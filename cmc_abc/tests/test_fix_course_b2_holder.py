"""Fix pre-corso, corsia B2 - cmc_abc extends the rate holder registry (K7 / AD-120, H8).

CONTRACT (DISPATCH_fix.md par. 1, K7)
- cmc_abc registers ``("cmc.abc.activity", Activity)`` and ``("cmc.abc.resource", Resource)`` in
  ``cmc.rate._cmc_rate_holder_models()`` (file ``cmc_abc/models/cmc_rate_holder.py``, written by B2 before C1),
  so the ``_check_holder_model`` constraint of cmc_base does not refuse the ABC/ABB rates (H8).
"""

from datetime import date

from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestFixCourseB2AbcHolder(TransactionCase):
    """K7 / H8: activities and resources are rate holders as soon as cmc_abc is installed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rate = cls.env["cmc.rate"]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "B2 ABC holder center", "plan_id": plan.id, "cmc_center_type": "final"}
        )
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "B2 ABC setups", "code": "B2ABC_SET"})
        cls.activity = cls.env["cmc.abc.activity"].create({"name": "B2 Setup", "code": "B2SETUP"})
        cls.resource = cls.env["cmc.abc.resource"].create({"name": "B2 Staff", "code": "B2STAFF", "center_id": cls.center.id})
        cls.version = cls.env["cmc.plan.version"].create({
            "name": "B2 ABC budget", "version_type": "budget", "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31),
        })
        cls.user = new_test_user(cls.env, login="b2_abc_holder_user", groups="cmc_base.group_cmc_user")

    def test_k7_selection_contains_abc_activity_and_resource(self):
        # K7: with cmc_abc installed the holder selector offers activities and resources
        registered = {model for model, _label in self.Rate._cmc_rate_holder_models()}
        selection = {model for model, _label in self.Rate._selection_holder_ref()}
        for model in ("cmc.abc.activity", "cmc.abc.resource"):
            self.assertIn(model, registered)
            self.assertIn(model, selection)

    def test_h8_rates_on_abc_holders_pass_the_registry_constraint(self):
        # H8: ABC/ABB publish rates on activities and resources: the K7 constraint must accept them
        rates = self.Rate._cmc_publish(self.version, [
            {"holder": self.activity, "driver": self.driver, "date": date(2026, 3, 1), "value": 25.0},
            {"holder": self.resource, "driver": self.driver, "date": date(2026, 3, 1), "value": 40.0},
        ])
        self.assertEqual(rates.mapped("holder_ref"), [self.activity, self.resource])

    def test_k7_user_creates_rate_on_activity_with_holder_ref(self):
        # K7: a Controlling User picks the activity in the Reference
        rate = self.Rate.with_user(self.user).create({
            "holder_ref": "cmc.abc.activity,%d" % self.activity.id, "driver_id": self.driver.id,
            "date": date(2026, 4, 1), "value": 30.0, "origin_model": "cmc.plan.version", "origin_id": self.version.id,
        })
        self.assertRecordValues(rate, [{"holder_model": "cmc.abc.activity", "holder_id": self.activity.id}])
