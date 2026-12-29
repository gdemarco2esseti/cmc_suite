"""Lot F10, point 8: an accountant and an internal user open the form of an analytic account (an older defect).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after the browser check", point 8: the form opens without the parts the
user cannot read (attributes of the controlling, figures of the analytic lines). ``Form`` does what the browser does on opening:
``get_views``, then ``web_read`` of the fields of the form. Fixed here where the contract leaves it open:
- a part that cannot be read is not in the form the user receives, it is not an empty one;
- who may read a part keeps it: the attributes for the controlling profiles, the balance for whoever reads the analytic lines.
"""

from itertools import permutations

from odoo import Command
from odoo.tests import Form
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.tests.f10_common import F10Mixin

from .f2_01b_common import OCT_DAY, F201bCommon

ATTRIBUTES = "cmc_attribute_value_ids"


@tagged("post_install", "-at_install")
class TestF10AccountForm(F10Mixin, F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.internal = new_test_user(cls.env, login="f10_internal", name="F10 Utente interno", groups="base.group_user", **common)
        cls.bookkeeper = new_test_user(
            cls.env, login="f10_bookkeeper", name="F10 Contabile esperto", groups="base.group_user,account.group_account_user", **common,
        )
        cls.direction = new_test_user(
            cls.env, login="f10_form_direction", name="F10 Direzione", groups="base.group_user,cmc_base.group_cmc_direction", **common,
        )
        attribute = cls.env["cmc.attribute"].create({
            "name": "F10 Dimensione", "code": "F10DIM", "company_id": cls.company.id,
            "target_model_ids": [Command.set(cls.env["ir.model"]._get("account.analytic.account").ids)],
            "value_ids": [Command.create({"name": "F10 Grande"})],
        })
        cls.value = attribute.value_ids
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "F10 Ore", "code": "F10ORE", "company_id": cls.company.id})
        # a center with everything the form shows, a cost on it and a rule that points to it after its end
        cls.center = cls.env["account.analytic.account"].create({
            "name": "F10 Montaggio", "code": "F10MON", "plan_id": cls.plan.id, "company_id": cls.company.id,
            "cmc_center_typology": "productive", "cmc_center_level": "intermediate", "cmc_output_driver_id": cls.driver.id,
            "cmc_parent_id": cls.mon.id, "cmc_manager_id": cls.controller.id, ATTRIBUTES: [Command.set(cls.value.ids)],
        })
        cls.env["account.analytic.line"].create({
            "name": "F10 costo", "account_id": cls.center.id, "amount": -100.0, "date": OCT_DAY, "company_id": cls.company.id,
        })
        cls.outside = (cls.accountant, cls.bookkeeper, cls.internal)
        cls.controlling = (cls.direction, cls.analyst, cls.controller)

    def _reads(self, user, model):
        return self.env[model].with_user(user).has_access("read")

    def test_form_opens_for_every_reader_of_the_account(self):
        """Point 8: the center with attributes and costs, and a job without anything, open for who may read an analytic account."""
        for user in self.outside + self.controlling:
            for account in (self.center, self.c101):
                with self.subTest(user=user.login, account=account.code):
                    self.assertTrue(account.with_user(user).has_access("read"), "precondition: he may read the account")
                    self.env.invalidate_all()
                    form = Form(account.with_user(user))
                    self.assertEqual((form.name, form.code), (account.name, account.code))

    def test_attributes_only_for_the_controlling(self):
        """Point 8: the accountant and the internal user have no attributes in the form; the controlling profiles read them."""
        for user in self.outside:
            with self.subTest(user=user.login):
                self.assertFalse(self._reads(user, "cmc.attribute.value"), "precondition")
                self.assertFalse(self._arch("account.analytic.account", user).xpath("//field[@name='%s']" % ATTRIBUTES))
        for user in self.controlling:
            with self.subTest(user=user.login):
                self.env.invalidate_all()
                self.assertEqual(Form(self.center.with_user(user))[ATTRIBUTES].ids, self.value.ids)

    def test_balance_only_for_who_reads_the_lines(self):
        """Point 8: the balance is computed from the analytic lines: it is in the form of who reads them, and only there."""
        self.assertEqual([self._reads(user, "account.analytic.line") for user in (self.accountant, self.internal)], [True, False], "precondition")
        for user in self.outside + self.controlling:
            with self.subTest(user=user.login):
                shown = bool(self._arch("account.analytic.account", user).xpath("//field[@name='balance']"))
                self.assertEqual(shown, self._reads(user, "account.analytic.line"))

    def test_view_of_one_user_never_served_to_the_other(self):
        """Point 8: the server keeps one arch for all users and cuts it for each: whoever opens the form or the list first, after an
        empty cache, the next user has exactly the parts he has when he is the first."""

        def parts(user, view_type):
            arch = self._arch("account.analytic.account", user, view_type=view_type)
            names = [node.get("name") for node in arch.iter("field", "button")]
            return {name: names.count(name) for name in {*names, "balance", ATTRIBUTES}}

        def alone(user, view_type):
            self.env.registry.clear_all_caches()
            return parts(user, view_type)

        for view_type in ("form", "list"):
            expected = {user: alone(user, view_type) for user in (self.accountant, self.internal, self.controller)}
            # in the list the core gives the balance to the accounting groups alone
            self.assertTrue(expected[self.controller if view_type == "form" else self.accountant]["balance"], "precondition")
            self.assertFalse(expected[self.internal]["balance"], "precondition: the two views differ")
            if view_type == "form":
                self.assertTrue(expected[self.controller][ATTRIBUTES], "precondition")
                self.assertFalse(expected[self.accountant][ATTRIBUTES], "precondition: the two views differ")
            for order in permutations((self.accountant, self.internal, self.controller)):
                with self.subTest(view=view_type, order=[user.login for user in order]):
                    self.env.registry.clear_all_caches()
                    # twice: the second round reads the cache the first one filled
                    for user in order * 2:
                        self.assertEqual(parts(user, view_type), expected[user], user.login)

    def test_accountant_with_rights_saves_the_form(self):
        """Point 8: the accountant who manages the analytic accounts changes one; the attributes he does not see stay."""
        with Form(self.center.with_user(self.bookkeeper)) as form:
            form.name = "F10 Montaggio valvole"
        self.assertEqual((self.center.name, self.center[ATTRIBUTES]), ("F10 Montaggio valvole", self.value))
