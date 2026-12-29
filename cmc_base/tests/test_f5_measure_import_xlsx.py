"""Lot F, piece F5 - FS-0104 AC-06, RF-INT-022: measures imported from an Excel file, as from the CSV.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5. ``cmc.measure.import`` accepts a ``.xlsx`` (recognised by ``filename``):
first sheet, header ``driver_code,center_code,quantity,note``, numbers as numbers, same messages and row numbers as the CSV
(empty rows are not counted); a file that is not a workbook raises «The file is not a readable xlsx file.».
The CSV behaviour is covered by test_e2_import.py, which does not change.
"""

import base64
import io
import zipfile

import xlsxwriter

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import E2Mixin
from .f2_01_common import OCT

HEADER = ["driver_code", "center_code", "quantity", "note"]
BROKEN = r"The file is not a readable xlsx file\."


@tagged("post_install", "-at_install")
class TestF5MeasureImportXlsx(E2Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Xls")

    # ---- helpers ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _xlsx(rows, header=HEADER, before=None):
        """An .xlsx with `rows` on the first sheet and a decoy second sheet, the one left open by whoever saved it.
        `before(sheet)` writes extra cells on the first sheet."""
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet, decoy = book.add_worksheet("Measures"), book.add_worksheet("Notes")
        for number, row in enumerate([header, *rows]):
            for column, cell in enumerate(row):
                if cell is not None:
                    sheet.write(number, column, cell)
        if before:
            before(sheet)
        decoy.write_row(0, 0, ["not", "the", "measures"])
        decoy.activate()
        book.close()
        return base64.b64encode(output.getvalue())

    def _wizard(self, content, filename="misure_ottobre.xlsx"):
        return self.env["cmc.measure.import"].with_user(self.analyst).with_context(lang="en_US").create({
            "company_id": self.company.id, "date": OCT, "file": content, "filename": filename,
        })

    def _import(self, content, **kwargs):
        wizard = self._wizard(content, **kwargs)
        wizard.action_import()
        return wizard

    def _imported(self):
        return self.env["cmc.measure.quantity"].search([
            ("company_id", "=", self.company.id), ("date", "=", OCT), ("origin", "=", "imported"),
        ])

    def _facts(self):
        return sorted((m.driver_id.code, m.center_id.code, m.quantity, m.note or "", m.author_id.id) for m in self._imported())

    # ---- tests -----------------------------------------------------------------------------------------------------

    def test_same_result_and_messages_as_the_csv(self):
        """AC-06: one defect of each kind, a decimal and an empty row: the two formats give the same measures, counts and log."""
        self._engine_measure(self.hours, self.amm, 7.0, origin="automatic", feeder_key="f5_feed")
        code = self.m2.code
        rows = [
            [code, "MON", 600, "Planimetria"],
            [code, "MONT", 10, "x"],
            ["E2NOPE", "MON", 5, "x"],
            [None, None, None, None],
            [code, "VER", -3, "x"],
            [code, "MAG", "abc", "x"],
            [code, "MON", 610, "again"],
            [self.hours.code, "AMM", 9, "x"],
            [code, "VER", 12.5, "Rilievo"],
        ]
        csv_wizard = self._import(self._csv([["" if cell is None else cell for cell in row] for row in rows]), filename="m.csv")
        csv_facts = self._facts()
        self.assertEqual([fact[1:4] for fact in csv_facts], [("MON", 600.0, "Planimetria"), ("VER", 12.5, "Rilievo")], "precondition")
        self._imported().unlink()

        wizard = self._import(self._xlsx(rows))
        self.assertEqual(self._facts(), csv_facts)
        self.assertEqual(wizard.log, csv_wizard.log)
        self.assertRecordValues(wizard, [{"imported_count": 2, "rejected_count": 6}])
        self.assertIn("Row 2: center 'MONT' not found", wizard.log)
        self.assertIn("Row 4: the quantity of a measure cannot be negative", wizard.log, "the empty row is not counted, as in the CSV")

    def test_numbers_are_numbers(self):
        """Contract F5: 1234.5 is not read as text with the separators of a locale; a text «12,5» is read as in the CSV; a formula
        gives the value Excel saved."""
        def formula(sheet):
            sheet.write_formula(3, 2, "=300+50", None, 350)

        code = self.m2.code
        self._import(self._xlsx(
            [[code, "MON", 1234.5, "a"], [code, "VER", "12,5", "b"], [code, "MAG", None, "c"]], before=formula,
        ))
        self.assertEqual({m.center_id.code: m.quantity for m in self._imported()}, {"MON": 1234.5, "VER": 12.5, "MAG": 350.0})

    def test_numeric_codes_match(self):
        """A center coded 101 is a number for Excel: it is the center «101», and an unknown one is named 999, not 999.0."""
        center = self.env["account.analytic.account"].create({
            "name": "F5 reparto 101", "code": "101", "plan_id": self.plan.id, "company_id": self.company.id,
        })
        wizard = self._import(self._xlsx([[self.m2.code, 101, 40, "x"], [self.m2.code, 999, 40, "x"]]))
        self.assertEqual(self._imported().center_id, center)
        self.assertEqual(wizard.log, "Row 2: center '999' not found")

    def test_empty_cells_are_empty(self):
        """An empty cell reads as in the CSV: no center «None», no note «None»."""
        wizard = self._import(self._xlsx([[self.m2.code, None, 40, "x"], [self.m2.code, "MON", None, "x"], [self.m2.code, "VER", 40, None]]))
        self.assertEqual(wizard.log.splitlines(), ["Row 1: center '' not found", "Row 2: the quantity is not a number"])
        self.assertEqual(self._imported().center_id, self.ver)
        self.assertFalse(self._imported().note)

    def test_uppercase_extension(self):
        """Windows writes MISURE.XLSX as well."""
        self._import(self._xlsx([[self.m2.code, "MON", 600, "x"]]), filename="MISURE.XLSX")
        self.assertEqual(self._imported().quantity, 600.0)

    def test_wrong_header_refused(self):
        """Same message as the CSV when the first line is not the expected one."""
        wizard = self._wizard(self._xlsx([[self.m2.code, "MON", 600, "x"]], header=["driver", "center", "qty", "note"]))
        with self.assertRaisesRegex(UserError, "The first line of the file must be: driver_code,center_code,quantity,note"):
            wizard.action_import()

    def test_broken_file_refused(self):
        """Contract F5: whatever is not a workbook is refused with a readable message, never with a traceback."""
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("readme.txt", "a zip, not a workbook")
        good = base64.b64decode(self._xlsx([[self.m2.code, "MON", 600, "x"]]))
        for label, content in (
            ("text", b"driver_code,center_code,quantity,note\n"), ("truncated", good[: len(good) // 2]), ("other zip", archive.getvalue()),
        ):
            with self.subTest(content=label):
                wizard = self._wizard(base64.b64encode(content))
                with self.assertRaisesRegex(UserError, BROKEN):
                    wizard.action_import()
        self.assertFalse(self._imported())

    def test_query_count_independent_of_rows(self):
        """Cost of access: the size of the file is the client's: 60 rows cost the queries of 10."""
        centers = self.env["account.analytic.account"].create([
            {"name": "F5 C%s" % i, "code": "F5C%s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(70)
        ])
        small = self._wizard(self._xlsx([[self.m2.code, center.code, 1, "x"] for center in centers[:10]]))
        large = self._wizard(self._xlsx([[self.m2.code, center.code, 1, "x"] for center in centers[10:]]))
        few = self._count_queries(small.action_import)
        many = self._count_queries(large.action_import)
        self.assertEqual(large.imported_count, 60)
        self.assertLessEqual(many, few + 5)
