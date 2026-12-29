"""Lot E1 - migration cmc_base 19.0.1.14.0 (post-migrate): old centre types and undated links (FS-0103, AD-210).

CONTRACT: docs/plans/2026-12-21-lotto-E1-contract.md §5.
- ``cmc_center_type`` auxiliary -> auxiliary / intermediate; intermediate -> productive / intermediate; final ->
  productive / final / product; ``cmc_is_period`` -> functional / final / period; only where the typology is empty.
- Each row of ``cmc_responsibility_center_account_rel`` without an assignment -> assignment from 01/01/1900, open; a
  centre linked to several responsibility centres keeps every link.

The «old» data are written as the old code left them: centre type only, link rows inserted in the relation table.
"""

import importlib.util
import os
from datetime import date

from odoo.modules import get_module_path
from odoo.modules.module import get_manifest
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import parse_version

MIGRATION_VERSION = "19.0.1.20.0"  # DL-224: the steps of lots D and E in one version
SINCE_EVER = date(1900, 1, 1)


def _migration_path():
    return os.path.join(get_module_path("cmc_base"), "migrations", MIGRATION_VERSION, "post-migrate.py")


def _load_migrate():
    # why: the migrations folder is named after a version, not importable
    spec = importlib.util.spec_from_file_location("cmc_base_post_migrate_1_14_0", _migration_path())
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.migrate


@tagged("post_install", "-at_install")
class TestE1Migration(TransactionCase):
    """AD-210 / FS-0103: the installed centres and links get the new typology and the dated assignments."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "E1M company"})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        Center = cls.env["account.analytic.account"]

        def center(code, **vals):
            return Center.create({"name": "E1M %s" % code, "code": code, "plan_id": cls.plan.id, "company_id": cls.company.id, **vals})

        cls.aux = center("MAN", cmc_center_type="auxiliary")
        cls.inter = center("SG", cmc_center_type="intermediate")
        cls.final = center("MON", cmc_center_type="final")
        cls.period = center("COM", cmc_is_period=True)
        cls.job = center("C-101")
        Resp = cls.env["cmc.responsibility.center"]
        cls.resp_a = Resp.create({"name": "E1M A", "company_id": cls.company.id, "owner_id": cls.env.user.id})
        cls.resp_b = Resp.create({"name": "E1M B", "company_id": cls.company.id, "owner_id": cls.env.user.id})

    def _old_link(self, resp, center):
        # the old m2m row, as 8693be6 left it: no assignment behind it
        self.env.cr.execute(
            "INSERT INTO cmc_responsibility_center_account_rel (responsibility_id, center_id) VALUES (%s, %s)",
            (resp.id, center.id),
        )

    def _migrate(self):
        self.assertTrue(os.path.isfile(_migration_path()), "cmc_base/migrations/%s/post-migrate.py is missing" % MIGRATION_VERSION)
        self.env.flush_all()
        _load_migrate()(self.env.cr, "19.0.1.13.0")
        self.env.invalidate_all()

    def _assignments(self, center):
        return self.env["cmc.responsibility.assignment"].search([("center_id", "=", center.id)], order="responsibility_id")

    def test_manifest_version_bumped(self):
        """AD-210: the migration runs only if the installed version moves to 19.0.1.14.0 or later."""
        self.assertGreaterEqual(parse_version(get_manifest("cmc_base")["version"]), parse_version(MIGRATION_VERSION))

    def test_old_center_types_get_typology_and_level(self):
        """FS-0103 §5.1: the old allocation role becomes typology x level (x product/period on final centres)."""
        self._migrate()
        self.assertRecordValues(self.aux | self.inter | self.final | self.period | self.job, [
            {"cmc_center_typology": "auxiliary", "cmc_center_level": "intermediate", "cmc_cost_destination": False,
             "cmc_center_type": "auxiliary", "cmc_is_period": False},
            {"cmc_center_typology": "productive", "cmc_center_level": "intermediate", "cmc_cost_destination": False,
             "cmc_center_type": "intermediate", "cmc_is_period": False},
            {"cmc_center_typology": "productive", "cmc_center_level": "final", "cmc_cost_destination": "product",
             "cmc_center_type": "final", "cmc_is_period": False},
            {"cmc_center_typology": "functional", "cmc_center_level": "final", "cmc_cost_destination": "period",
             "cmc_center_type": False, "cmc_is_period": True},
            {"cmc_center_typology": False, "cmc_center_level": False, "cmc_cost_destination": False,
             "cmc_center_type": False, "cmc_is_period": False},
        ])

    def test_typology_already_set_is_kept(self):
        """FS-0103: the migration fills only the centres without typology (idempotent)."""
        self.env.cr.execute(
            "UPDATE account_analytic_account SET cmc_center_typology = 'mixed' WHERE id = %s", (self.final.id,)
        )
        self._migrate()
        self.assertEqual(self.final.cmc_center_typology, "mixed")

    def test_old_link_becomes_an_assignment_since_ever(self):
        """AD-210: an undated link is valid from 01/01/1900, open; the current set is unchanged."""
        self._old_link(self.resp_a, self.final)
        self._migrate()
        self.assertRecordValues(self._assignments(self.final), [
            {"responsibility_id": self.resp_a.id, "date_from": SINCE_EVER, "date_to": False, "company_id": self.company.id},
        ])
        self.assertEqual(self.resp_a.center_ids, self.final)

    def test_migration_is_idempotent(self):
        """AD-210: a second run creates no second assignment."""
        self._old_link(self.resp_a, self.final)
        self._migrate()
        self._migrate()
        self.assertEqual(len(self._assignments(self.final)), 1)

    def test_center_in_two_responsibilities_keeps_both_links(self):
        """AD-210: the old N:M allowed two links at once; the migration keeps both, it does not choose."""
        self._old_link(self.resp_a, self.inter)
        self._old_link(self.resp_b, self.inter)
        self._migrate()
        self.assertEqual(self._assignments(self.inter).responsibility_id, self.resp_a | self.resp_b)
