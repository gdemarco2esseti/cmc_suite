"""Lot F7: the external ID of "Stock Consumptions" goes from window action to server action on an upgrade.

The pre-migrate of cmc_stock removes the window action by external ID, whatever a user made of its name and domain.
"""

import importlib.util
import os

from odoo.modules.module import get_module_path
from odoo.tests.common import TransactionCase, tagged

XMLID = "cmc_stock.action_cmc_stock_consumption"


@tagged("post_install", "-at_install")
class TestF7ActionMigration(TransactionCase):
    def _migrate(self):
        path = os.path.join(get_module_path("cmc_stock"), "migrations", "19.0.1.3.0", "pre-migrate.py")
        # why: the migrations folder is named after a version, not importable
        spec = importlib.util.spec_from_file_location("cmc_stock_pre_migrate_1_3_0", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.1.1.0")

    def _data(self):
        module, name = XMLID.split(".")
        return self.env["ir.model.data"].search([("module", "=", module), ("name", "=", name)])

    def test_changed_window_action_is_removed(self):
        """A window action renamed and with another domain, still under the external ID: record and external ID go."""
        action = self.env["ir.actions.act_window"].create({
            "name": "Renamed by the customer", "res_model": "account.analytic.line", "domain": "[('amount', '<', 0)]",
        })
        self._data().write({"model": action._name, "res_id": action.id})
        # why: the lookup of an external ID reads the table and is cached
        self.env.flush_all()
        self.env.registry.clear_cache()
        self.addCleanup(self.env.registry.clear_cache)
        self.assertEqual(self.env.ref(XMLID), action, "precondition")
        self._migrate()
        self.assertFalse(action.exists())
        self.assertFalse(self._data())
        self._migrate()

    def test_server_action_is_left_alone(self):
        """Already a server action: nothing happens."""
        action = self.env.ref(XMLID)
        self.assertEqual(action._name, "ir.actions.server", "precondition")
        self._migrate()
        self.assertTrue(action.exists())
        self.assertEqual(self.env.ref(XMLID), action)
