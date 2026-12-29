import base64
import csv
import io
from collections import defaultdict

import openpyxl

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from .cmc_quality_check import month_label
from .cmc_utils import month_start

HEADER = ["driver_code", "center_code", "quantity", "note"]


class CmcMeasureImport(models.TransientModel):
    """FS-0104 AC-06: measures from a CSV or xlsx file; a row with a defect is rejected and logged, the others go in."""

    _name = "cmc.measure.import"
    _description = "Import Measures"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date = fields.Date(string="Month", required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    version_id = fields.Many2one("cmc.plan.version", string="Plan Version", help="Empty = the Actual.")
    file = fields.Binary(required=True)
    filename = fields.Char()
    imported_count = fields.Integer(string="Rows imported", readonly=True)
    rejected_count = fields.Integer(string="Rows rejected", readonly=True)
    log = fields.Text(readonly=True)

    def _cmc_read_rows(self):
        """[(row number, {column: text})] of the file: numbered from 1, header and empty rows not counted."""
        is_xlsx = (self.filename or "").lower().endswith(".xlsx")
        lines = self._cmc_xlsx_lines() if is_xlsx else self._cmc_csv_lines()
        if [cell.strip() for cell in next(lines, [])] != HEADER:
            raise UserError(self.env._("The first line of the file must be: %s", ",".join(HEADER)))
        return [(number, dict(zip(HEADER, (cell.strip() for cell in row)))) for number, row in enumerate((r for r in lines if any(r)), 1)]

    def _cmc_csv_lines(self):
        try:
            text = base64.b64decode(self.file).decode("utf-8-sig")
        except ValueError as error:
            raise UserError(self.env._("The file is not a UTF-8 text file.")) from error
        return csv.reader(io.StringIO(text))

    def _cmc_xlsx_lines(self):
        """The first sheet as texts, as a CSV gives them; a formula gives the value saved with it."""
        try:
            book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(self.file)), read_only=True, data_only=True)
            sheet = book.worksheets[0]
            sheet.reset_dimensions()  # why: some writers declare a wrong size and read-only mode trusts it
            rows = list(sheet.iter_rows(values_only=True))
        except Exception as error:  # why: openpyxl lets through whatever zipfile or the XML parser raise
            raise UserError(self.env._("The file is not a readable xlsx file.")) from error
        lines = []
        for row in rows:
            # why int: Excel stores numbers only, the code 101 must not read «101.0»
            cells = ["" if cell is None else str(int(cell) if isinstance(cell, float) and cell.is_integer() else cell) for cell in row]
            while cells and not cells[-1]:
                cells.pop()
            # a short row has empty cells; the header keeps its own length, so a wrong one is refused
            lines.append(cells + [""] * (len(HEADER) - len(cells)) if lines else cells)
        return iter(lines)

    def action_import(self):
        self.ensure_one()
        month = month_start(self.date)
        rows = self._cmc_read_rows()
        Measure, scope = self.env["cmc.measure.quantity"], [("company_id", "in", [False, self.company_id.id])]
        drivers = {d.code: d for d in self.env["cmc.cost.driver"].search(Domain("code", "in", [r["driver_code"] for _n, r in rows]) & Domain(scope))}
        centers = {c.code: c for c in self.env["account.analytic.account"].search(Domain("code", "in", [r["center_code"] for _n, r in rows]) & Domain(scope))}
        existing = {
            tuple(fact._cmc_grain_vals().values()): fact
            for fact in Measure.search([
                ("company_id", "=", self.company_id.id), ("version_id", "=", self.version_id.id or False), ("date", "=", month),
                ("cost_object_id", "=", False), ("driver_id", "in", [d.id for d in drivers.values()]),
            ])
        }
        log, seen, updates, creates = [], set(), defaultdict(lambda: Measure), []
        for number, row in rows:
            driver, center = drivers.get(row["driver_code"]), centers.get(row["center_code"])
            try:
                quantity = float(row["quantity"].replace(",", "."))
            except ValueError:
                quantity = None
            grain = Measure._cmc_grain_vals(
                company_id=self.company_id.id, driver_id=driver.id if driver else False, date=month, center_id=center.id if center else False,
            )
            fact = existing.get(tuple(grain.values()))
            if not center:
                log.append(self.env._("Row %(row)s: center '%(code)s' not found", row=number, code=row["center_code"]))
            elif not driver:
                log.append(self.env._("Row %(row)s: driver '%(code)s' not found", row=number, code=row["driver_code"]))
            elif quantity is None:
                log.append(self.env._("Row %(row)s: the quantity is not a number", row=number))
            elif quantity < 0:
                log.append(self.env._("Row %(row)s: the quantity of a measure cannot be negative", row=number))
            elif (driver, center) in seen:
                log.append(self.env._("Row %(row)s: the measure is already in a previous row of the file", row=number))
            elif fact and fact.origin == "automatic":
                log.append(self.env._(
                    "Row %(row)s: the measure of %(driver)s for %(entity)s in %(month)s is collected automatically",
                    row=number, driver=driver.name, entity=center.code or center.name, month=month_label(self.env, month),
                ))
            else:
                seen.add((driver, center))
                if fact:
                    updates[(quantity, row["note"])] |= fact
                else:
                    creates.append({
                        "driver_id": driver.id, "center_id": center.id, "company_id": self.company_id.id, "date": month,
                        "version_id": self.version_id.id, "quantity": quantity, "note": row["note"], "origin": "imported",
                    })
        for (quantity, note), facts in updates.items():
            facts.write({"quantity": quantity, "origin": "imported", **({"note": note} if note else {})})
        Measure.create(creates)
        self.write({
            "imported_count": len(creates) + sum(len(facts) for facts in updates.values()), "rejected_count": len(log), "log": "\n".join(log),
        })
        return {
            "type": "ir.actions.act_window", "name": self.env._("Import Measures"), "res_model": self._name, "res_id": self.id,
            "view_mode": "form", "target": "new",
        }
