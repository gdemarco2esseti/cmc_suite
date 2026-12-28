"""Shared checks of the Lot F10 tests: an action opened as the web client opens it (contract: docs/plans/2026-12-28-lotto-F-contract.md,
"Addendum after the browser check"). A plain class, no test methods: cmc_account reuses it."""

import json

from lxml import etree

from odoo.tools import json_default

HIDDEN = ("True", "1")


class F10Mixin:
    def _arch(self, model, user, view_id=False, view_type="form", **context):
        """The arch of a view as `user` receives it."""
        context = {"lang": "en_US", **context}
        views = self.env[model].with_user(user).with_context(**context).get_views([(view_id, view_type)])
        return etree.fromstring(views["views"][view_type]["arch"])

    def _assert_cost_list(self, action, user):
        """`action` opens analytic lines in the cost list of the suite, amount visible, nothing to create."""
        self.assertEqual((action["type"], action["res_model"]), ("ir.actions.act_window", "account.analytic.line"))
        json.dumps(action, default=json_default)  # the action travels to the browser
        views = [(view_id, mode) for view_id, mode in action.get("views") or []]
        self.assertTrue(views, "without explicit views the browser takes the default list, the one of the timesheets")
        self.assertEqual(views[0], (self.env.ref("cmc_base.view_cmc_cost_entry_list").id, "list"))
        forms = [view_id for view_id, mode in views if mode == "form"]
        self.assertIn(forms, ([], self.env.ref("cmc_base.view_cmc_cost_entry_form").ids), "a line opens in the form of the suite")
        context = action.get("context") or {}
        self.assertIsInstance(context, dict)
        self.assertIs(context.get("create"), False, "no «New»")
        arch = self._arch("account.analytic.line", user, view_id=views[0][0], view_type="list", **context)
        shown = [node.get("name") for node in arch.iter("field") if node.get("column_invisible") not in HIDDEN and node.get("optional") != "hide"]
        self.assertIn("cmc_cost_amount", shown, "the amount is visible")

    def _records(self, action, user=None):
        """What the action lists: with the rights of `user`, or whoever reads it."""
        Model = self.env[action["res_model"]]
        # why sudo: without a user the domain is checked, not the rights
        Model = Model.with_user(user) if user else Model.sudo()
        return Model.with_context(**(action.get("context") or {})).search(action["domain"])
