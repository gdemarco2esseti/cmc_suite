"""Lot F8: the bridges ``cmc_sale`` and ``cmc_account_asset`` are installed by an update of a database that already has CMC (RN-139).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F8: a post-migrate of cmc_account in
``migrations/19.0.1.16.0/`` marks the uninstalled bridges whose other dependency is installed; the loop of ``load_modules`` installs them.
The test writes the states inside its transaction, calls the script and reads the states: nothing is installed. Fixed here where the
contract leaves it open:
- a dependency "to upgrade" is an installed one: with ``-u all`` Sales is still in that state when cmc_account is migrated;
- a dependency the server does not have (Community has no ``account_asset``) stops neither the update nor the other bridge.
That the marked bridge is then really installed, with its hook, is not proved here: it takes an update from the command line.
"""

import glob
import importlib.util
import os
from unittest.mock import patch

from odoo.modules.module import get_module_path
from odoo.tests.common import TransactionCase, tagged

FOLDER = "19.0.1.16.0"
BRIDGES = {"cmc_sale": "sale", "cmc_account_asset": "account_asset"}


@tagged("post_install", "-at_install")
class TestF8BridgeInstall(TransactionCase):
    def setUp(self):
        super().setUp()
        names = [*BRIDGES, *BRIDGES.values(), "cmc_account"]
        self.modules = {module.name: module for module in self.env["ir.module.module"].search([("name", "in", names)])}
        missing = set(names) - set(self.modules)
        if missing:
            self.skipTest("not available on this server: %s" % ", ".join(sorted(missing)))
        # a test never installs a module: whoever tried fails here, loudly
        for method in ("button_immediate_install", "button_immediate_upgrade"):
            patcher = patch.object(self.env.registry["ir.module.module"], method, side_effect=AssertionError("%s called by the migration" % method))
            patcher.start()
            self.addCleanup(patcher.stop)

    def _set(self, **states):
        for name, state in states.items():
            self.modules[name].write({"state": state})
        self.env.flush_all()
        self.env.invalidate_all()

    def _reset(self):
        """An update of cmc_account on a server where both dependencies and both bridges are installed."""
        self._set(cmc_account="to upgrade", **dict.fromkeys(BRIDGES, "installed"), **dict.fromkeys(BRIDGES.values(), "installed"))

    def _states(self):
        self.env.flush_all()
        self.env.invalidate_all()
        return {module.id: (module.name, module.state) for module in self.env["ir.module.module"].search([])}

    def _migrate(self):
        """Run the post-migrate scripts of the version; {module: state} of the modules whose state changed."""
        paths = sorted(glob.glob(os.path.join(get_module_path("cmc_account"), "migrations", FOLDER, "post-*.py")))
        self.assertTrue(paths, "cmc_account/migrations/%s has no post-migrate script" % FOLDER)
        before = self._states()
        for path in paths:
            # why: the migrations folder is named after a version, not importable
            spec = importlib.util.spec_from_file_location("cmc_account_post_migrate_1_16_0", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.migrate(self.env.cr, "19.0.1.15.0")
        return dict(value for key, value in self._states().items() if before[key] != value)

    def test_bridge_marked_when_its_dependency_is_installed(self):
        """RN-139: the bridge is uninstalled, Sales (Assets) is there: the bridge is to install, and no other module changes."""
        for bridge in BRIDGES:
            with self.subTest(bridge=bridge):
                self._reset()
                self._set(**{bridge: "uninstalled"})
                self.assertEqual(self._migrate(), {bridge: "to install"})

    def test_both_bridges_together(self):
        """RN-139: both missing: both marked in one update."""
        self._reset()
        self._set(**dict.fromkeys(BRIDGES, "uninstalled"))
        self.assertEqual(self._migrate(), dict.fromkeys(BRIDGES, "to install"))

    def test_dependency_being_upgraded_is_installed(self):
        """``-u all``: the dependency is "to upgrade" when cmc_account is migrated: the bridge is marked."""
        for bridge, dependency in BRIDGES.items():
            with self.subTest(bridge=bridge):
                self._reset()
                self._set(**{bridge: "uninstalled", dependency: "to upgrade"})
                self.assertEqual(self._migrate(), {bridge: "to install"})

    def test_bridge_without_its_dependency_stays_uninstalled(self):
        """Contract F8: Sales (Assets) is not installed: the update installs neither it nor the bridge."""
        for bridge, dependency in BRIDGES.items():
            for state in ("uninstalled", "uninstallable"):
                with self.subTest(bridge=bridge, dependency=state):
                    self._reset()
                    self._set(**{bridge: "uninstalled", dependency: state})
                    self.assertEqual(self._migrate(), {})

    def test_dependency_unknown_to_the_server(self):
        """A server without ``account_asset`` (Community): the update goes on and marks the other bridge only."""
        self._reset()
        self._set(**dict.fromkeys(BRIDGES, "uninstalled"))
        self.modules["account_asset"].write({"name": "f8_not_available", "state": "uninstalled"})
        self.assertEqual(self._migrate(), {"cmc_sale": "to install"})

    def test_installed_bridge_does_not_change(self):
        """Contract F8: a bridge installed, or being upgraded, is left alone."""
        for state in ("installed", "to upgrade"):
            with self.subTest(state=state):
                self._reset()
                self._set(**dict.fromkeys(BRIDGES, state))
                self.assertEqual(self._migrate(), {})

    def test_second_run_changes_nothing(self):
        """Contract F8: the script run again finds nothing to do."""
        self._reset()
        self._set(**dict.fromkeys(BRIDGES, "uninstalled"))
        self.assertEqual(self._migrate(), dict.fromkeys(BRIDGES, "to install"))
        self.assertEqual(self._migrate(), {})
