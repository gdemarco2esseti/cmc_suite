"""Lot E3 - migration cmc_base 19.0.1.16.0 (post-migrate): the installed cost functions keep feeding the runs.

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md §5.
- Rows without ``number``: a number from the sequence, ``state = approved``, ``valid_from = 1900-01-01`` (today every
  function applies to every month; the history start would drop the split of the months before it).
- Several on one (company, centre, nature-or-empty): the first by (name, id) approved (the one today's split picks),
  the others ``draft``.
Old rows are simulated by emptying the new columns inside the test transaction (rolled back with it).
"""

import importlib.util
import os
from datetime import date

from odoo.modules import get_module_path
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import SQL

from .e3_common import NUMBER, E3Mixin

MIGRATION_VERSION = "19.0.1.20.0"  # DL-224: the steps of lots D and E in one version


def _load_migrate():
    # why: the migrations folder is named after a version, not importable
    path = os.path.join(get_module_path("cmc_base"), "migrations", MIGRATION_VERSION, "post-migrate.py")
    spec = importlib.util.spec_from_file_location("cmc_base_post_migrate_1_16_0", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.migrate


@tagged("post_install", "-at_install")
class TestE3Migration(E3Mixin, TransactionCase):
    """AD-208: after the upgrade the existing functions are approved and valid, so no run changes its figures."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e3_setup("Mig")

    def _installed(self, functions):
        """Make `functions` look like rows created before E3: no number, Proposed (the ORM default), no validity."""
        self.env.flush_all()
        self.env.cr.execute(SQL(
            "UPDATE cmc_cost_function SET number = NULL, state = 'draft', valid_from = NULL, valid_to = NULL WHERE id IN %s",
            tuple(functions.ids),
        ))
        functions.invalidate_recordset()

    def _plain(self, name, center, element=None):
        return self.env["cmc.cost.function"].create({
            "name": name, "company_id": self.company.id, "center_id": center.id, "element_id": element.id if element else False,
            "driver_id": self.mh.id, "behavior": "semi_variable", "fixed_amount": 4000.0, "variable_rate": 10.0,
        })

    def test_installed_functions_approved_since_ever(self):
        """AD-208: an installed function becomes Approved, valid from 1900-01-01, with its own number."""
        energy_sg = self._plain("Energia SG", self.sg, self.energy)
        any_mon = self._plain("MON all", self.mon_e3)
        self._installed(energy_sg | any_mon)
        _load_migrate()(self.env.cr, "19.0.1.15.0")
        (energy_sg | any_mon).invalidate_recordset()
        self.assertRecordValues(energy_sg | any_mon, [
            {"state": "approved", "valid_from": date(1900, 1, 1), "valid_to": False},
            {"state": "approved", "valid_from": date(1900, 1, 1), "valid_to": False},
        ])
        self.assertRegex(energy_sg.number, NUMBER)
        self.assertRegex(any_mon.number, NUMBER)
        self.assertNotEqual(energy_sg.number, any_mon.number)

    def test_duplicates_keep_the_first_approved(self):
        """AD-208 / §11: one approved per nature x centre; the one today's split already picks stays approved."""
        first = self._plain("A energy", self.sg, self.energy)
        second = self._plain("B energy", self.sg, self.energy)
        self._installed(first | second)
        _load_migrate()(self.env.cr, "19.0.1.15.0")
        (first | second).invalidate_recordset()
        self.assertEqual((first.state, second.state), ("approved", "draft"))

    def test_split_unchanged_after_migration(self):
        """AD-208: a semi-variable row splits as before the upgrade (K 4,000 + v 10 x 900 h)."""
        fn = self._plain("Energia SG", self.sg, self.energy)
        self._installed(fn)
        _load_migrate()(self.env.cr, "19.0.1.15.0")
        month = date(2026, 10, 1)  # history: 1,020 h in October 2026
        split = self.env["cmc.cost.function"]._cmc_split_semi_variable([(self.sg, self.energy, month, 14000.0)], self.company)
        self.assertAlmostEqual(split["split"][(self.sg.id, self.energy.id, month)]["variable"], 10200.0, places=2)

    def test_idempotent_and_new_rows_untouched(self):
        """§5: a second run changes nothing; a function created after the upgrade (with a number) stays Proposed."""
        old = self._plain("Energia SG", self.sg, self.energy)
        self._installed(old)
        migrate = _load_migrate()
        migrate(self.env.cr, "19.0.1.15.0")
        old.invalidate_recordset()
        number = old.number
        new = self._plain("New proposal", self.mon_e3, self.energy)
        migrate(self.env.cr, "19.0.1.15.0")
        (old | new).invalidate_recordset()
        self.assertEqual(old.number, number)
        self.assertRecordValues(old | new, [{"state": "approved"}, {"state": "draft"}])
