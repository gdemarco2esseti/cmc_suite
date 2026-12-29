"""Lot E2 - migration cmc_base 19.0.1.15.0 (pre-migrate): origin of the installed measures and method of the installed
capacities, filled before the ORM creates the required columns.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §10.
- ``cmc_measure_quantity.origin`` empty -> ``automatic`` where ``feeder_key`` is set, else ``manual``.
- ``cmc_capacity_analysis.practical_method`` empty -> ``manual`` (the old practical was typed: the new percent method
  must not recompute it).
Old rows are simulated by dropping the NOT NULL inside the test transaction (rolled back with it) and emptying the columns.
"""

import importlib.util
import os
from datetime import date

from odoo.modules import get_module_path
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import SQL

from .e2_common import E2Mixin
from .f2_01_common import OCT

MIGRATION_VERSION = "19.0.1.20.0"  # DL-224: the steps of lots D and E in one version


def _load_migrate():
    # why: the migrations folder is named after a version, not importable
    path = os.path.join(get_module_path("cmc_base"), "migrations", MIGRATION_VERSION, "pre-migrate.py")
    spec = importlib.util.spec_from_file_location("cmc_base_pre_migrate_1_15_0", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.migrate


@tagged("post_install", "-at_install")
class TestE2Migration(E2Mixin, TransactionCase):
    """AD-209 / FS-0104: the installed data get their origin and method without changing a figure."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Mig")

    def _empty(self, table, column, records):
        self.env.flush_all()
        self.env.cr.execute(SQL("ALTER TABLE %s ALTER COLUMN %s DROP NOT NULL", SQL.identifier(table), SQL.identifier(column)))
        self.env.cr.execute(SQL("UPDATE %s SET %s = NULL WHERE id IN %s", SQL.identifier(table), SQL.identifier(column), tuple(records.ids)))
        records.invalidate_recordset()

    def test_measure_origin_from_feeder_key(self):
        """AD-209: a fact loaded by a feeder becomes Automatic, a typed one Manual; a set origin is left alone."""
        fed = self._engine_measure(self.hours, self.mon, 1150.0, feeder_key="timesheet_hours", origin="automatic")
        typed = self._engine_measure(self.m2, self.mon, 600.0, origin="manual")
        imported = self._engine_measure(self.m2, self.ver, 300.0, origin="imported")
        self._empty("cmc_measure_quantity", "origin", fed | typed)
        _load_migrate()(self.env.cr, "19.0.1.14.0")
        (fed | typed | imported).invalidate_recordset()
        self.assertEqual((fed.origin, typed.origin, imported.origin), ("automatic", "manual", "imported"))

    def test_capacity_method_manual_and_practical_unchanged(self):
        """FS-0104 §5.3: an installed capacity keeps its typed practical: method Manual, figure untouched."""
        capacity = self.env["cmc.capacity.analysis"].create({
            "company_id": self.company.id, "center_id": self.mon.id, "date_from": OCT, "date_to": date(2026, 10, 31),
            "capacity_theoretical": 1500.0, "practical_method": "manual", "capacity_practical": 1300.0,
        })
        self._empty("cmc_capacity_analysis", "practical_method", capacity)
        _load_migrate()(self.env.cr, "19.0.1.14.0")
        capacity.invalidate_recordset()
        self.assertRecordValues(capacity, [{"practical_method": "manual", "capacity_practical": 1300.0}])
