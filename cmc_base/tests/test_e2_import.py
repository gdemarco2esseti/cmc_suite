"""Lot E2 - FS-0104 AC-06, RF-INT-022: measures imported from a file, row-level rejects with their reason.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §5 (wizard ``cmc.measure.import``, CSV
``driver_code,center_code,quantity,note``, data rows numbered from 1, header not counted).
"""

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import E2Mixin
from .f2_01_common import OCT


@tagged("post_install", "-at_install")
class TestE2Import(E2Mixin, TransactionCase):
    """FS-0104 US-03: an import never stops on the client's defects; each rejected row says why."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Imp")
        Driver = cls.env["cmc.cost.driver"]
        cls.drivers = cls.m2 | Driver.create([
            {"name": "E2 Imp %s" % code, "code": "E2IMP%s" % code, "company_id": cls.company.id, "source": "import"}
            for code in ("KWH", "PERS", "MQ2", "VAL")
        ])
        cls.centers = cls.mon | cls.ver | cls.mag | cls.amm

    def _wizard(self, rows, user=None):
        return self.env["cmc.measure.import"].with_user(user or self.analyst).with_context(lang="en_US").create({
            "company_id": self.company.id, "date": OCT, "file": self._csv(rows), "filename": "misure_ottobre.csv",
        })

    def _twenty_rows(self):
        # 5 drivers x 4 centres = 20 distinct keys; data row 14 names the centre "MONT"
        rows = [[driver.code, center.code, 10.0 * (index + 1), "Lettura %s" % index]
                for index, (driver, center) in enumerate((d, c) for d in self.drivers for c in self.centers)]
        rows[13][1] = "MONT"
        return rows

    def _imported(self):
        return self.env["cmc.measure.quantity"].search([("company_id", "=", self.company.id), ("date", "=", OCT)])

    def test_ac06_row_with_unknown_centre_rejected_the_others_imported(self):
        """AC-06: 20 rows, row 14 with centre «MONT» -> 19 measures with origin Imported, row 14 rejected with
        «Row 14: center 'MONT' not found», outcome 19 imported, 1 rejected."""
        wizard = self._wizard(self._twenty_rows())
        wizard.action_import()
        self.assertRecordValues(wizard, [{"imported_count": 19, "rejected_count": 1}])
        self.assertIn("Row 14: center 'MONT' not found", wizard.log)
        measures = self._imported()
        self.assertEqual(len(measures), 19)
        self.assertEqual(set(measures.mapped("origin")), {"imported"})
        self.assertEqual(measures.author_id, self.analyst)

    def test_ac06_unknown_driver_and_negative_quantity_rejected(self):
        """AC-06 / §11: an unknown driver and a negative quantity are rejected rows, not a failed import."""
        wizard = self._wizard([
            ["E2NOPE", "MON", 5.0, "x"],
            [self.m2.code, "VER", -3.0, "x"],
            [self.m2.code, "MAG", 400.0, "Planimetria"],
        ])
        wizard.action_import()
        self.assertRecordValues(wizard, [{"imported_count": 1, "rejected_count": 2}])
        self.assertIn("Row 1: driver 'E2NOPE' not found", wizard.log)
        self.assertIn("Row 2: the quantity of a measure cannot be negative", wizard.log)
        self.assertEqual(self._imported().center_id, self.mag)

    def test_ac06_existing_manual_measure_updated_with_history(self):
        """Contract §5: a row on the key of a manual measure updates it (origin Imported) and its history keeps the
        previous value."""
        measure = self._measure(self.m2, self.ver, 300.0)
        wizard = self._wizard([[self.m2.code, "VER", 350.0, "Planimetria rev. 2026"]])
        wizard.action_import()
        self.assertEqual(self._imported(), measure, "one measure per key: updated, not duplicated")
        self.assertRecordValues(measure, [{"quantity": 350.0, "origin": "imported"}])
        self.assertRecordValues(measure.history_ids, [{"quantity_before": 300.0, "quantity_after": 350.0}])

    def test_ac06_automatic_measure_not_overwritten(self):
        """FS-0104 §11: an import does not correct an automatic measure: the row is rejected with its reason."""
        self._engine_measure(self.m2, self.ver, 300.0, origin="automatic", feeder_key="e2_feed")
        wizard = self._wizard([[self.m2.code, "VER", 350.0, "x"]])
        wizard.action_import()
        self.assertRecordValues(wizard, [{"imported_count": 0, "rejected_count": 1}])
        self.assertIn(
            "Row 1: the measure of %s for VER in October 2026 is collected automatically" % self.m2.name, wizard.log,
        )

    def test_ac06_outsider_cannot_import(self):
        """FS-0104 §3: importing is the Analyst's job; an internal user without CdG group is refused."""
        with self.assertRaises(AccessError):
            self._wizard([[self.m2.code, "VER", 350.0, "x"]], user=self.outsider).action_import()
        self.assertFalse(self._imported())

    def test_ac06_import_query_count_independent_of_rows(self):
        """NFR / cost of access: the file size is the client's: 10 or 60 rows cost the same queries."""
        Center = self.env["account.analytic.account"]
        centers = Center.create([
            {"name": "E2 Imp C%s" % i, "code": "E2C%s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(70)
        ])
        small = self._wizard([[self.m2.code, center.code, 1.0, "x"] for center in centers[:10]])
        large = self._wizard([[self.m2.code, center.code, 1.0, "x"] for center in centers[10:]])
        few = self._count_queries(small.action_import)
        many = self._count_queries(large.action_import)
        self.assertEqual(large.imported_count, 60)
        self.assertLessEqual(many, few + 5, "60 rows must cost the queries of 10")
