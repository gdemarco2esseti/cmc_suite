import base64
import io
from collections import defaultdict

import xlsxwriter

from odoo import api, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import format_date

ROW_GROUPS = ("nature", "group", "behavior")
COLUMN_GROUPS = ("center", "root", "typology", "responsibility")


class CmcClosingRun(models.Model):
    """FS-0202: the cost analysis sheet (natures x centers, closings, first and second total) of a computed closing."""

    _inherit = "cmc.closing.run"

    @api.model
    def _cmc_qac_scope(self):
        """The centers the user may see: None = all, for Direction and above; a Responsible sees his perimeter."""
        user = self.env.user
        if self.env.su or user.has_group("cmc_base.group_cmc_direction"):
            return None
        if user.has_group("cmc_base.group_cmc_responsible"):
            return set(user.cmc_perimeter_center_ids.ids)
        raise AccessError(self.env._("The cost analysis sheet is open to the controlling profiles only."))

    @api.model
    def _cmc_qac_run(self, run_id):
        # why sudo: a Responsible has no access to the runs; the company is checked here, the centers by _cmc_qac_scope
        run = self.sudo().browse(run_id).exists()
        if not run or run.company_id not in self.env.companies or run.state != "done":
            raise UserError(self.env._("Choose a computed closing run."))
        return run

    @api.model
    def cmc_qac_runs(self):
        """[{id, name}] of the computed closings of the companies of the user, the latest first."""
        self._cmc_qac_scope()
        # why sudo: see _cmc_qac_run; only names and dates leave
        runs = self.sudo().search([("state", "=", "done"), ("company_id", "in", self.env.companies.ids)])
        return [
            {"id": run.id, "name": "%s · %s - %s · %s" % (
                run.name, format_date(self.env, run.date_from), format_date(self.env, run.date_to), run.version_id.name or self.env._("Actual"))}
            for run in runs
        ]

    def _cmc_qac_column(self, center, columns):
        if columns == "root":
            while center.cmc_parent_id:
                center = center.cmc_parent_id
        elif columns == "typology":
            label = dict(center._fields["cmc_center_typology"]._description_selection(self.env)).get(center.cmc_center_typology)
            return "t:%s" % (center.cmc_center_typology or ""), label or self.env._("No typology")
        elif columns == "responsibility":
            area = center.cmc_responsibility_ids[:1]
            return "r:%s" % area.id, area.display_name or self.env._("No responsibility center")
        return "c:%s" % center.id, self._cmc_label(center)

    def _cmc_qac_row(self, element, rows):
        if rows == "group":
            element = element.parent_id or element
        return "e:%s" % element.id, element.name or self.env._("No nature")

    def _cmc_qac_values(self, rows, columns, scope):
        """(columns {key: label}, rows [{key, label, kind, values}]) of one closing."""
        def visible(center):
            return bool(center) and (scope is None or center.id in scope)

        column_of, labels = {}, {}
        for center in self.line_ids.center_id.filtered(visible).sorted(lambda c: (c.cmc_is_period, c.cmc_center_type != "final", c.code or "", c.id)):
            key, label = self._cmc_qac_column(center, columns)
            column_of[center.id] = key
            labels.setdefault(key, label)
        natures, names = defaultdict(lambda: defaultdict(float)), {}
        for cell in self.cost_analysis_ids.filtered(lambda cell: cell.state == "pre" and cell.center_id.id in column_of):
            column = column_of[cell.center_id.id]
            if rows == "behavior":
                names.update({"b:variable": self.env._("Variable costs"), "b:fixed": self.env._("Fixed costs")})
                natures["b:variable"][column] += cell.amount_variable
                natures["b:fixed"][column] += cell.amount - cell.amount_variable
            else:
                key, names[key] = self._cmc_qac_row(cell.element_id, rows)
                natures[key][column] += cell.amount
        result = [{"key": key, "label": names[key], "kind": "plain", "values": natures[key]} for key in sorted(natures, key=lambda k: names[k])]
        first, second = defaultdict(float), defaultdict(float)
        for line in self.line_ids.filtered(lambda line: line.center_id.id in column_of):
            first[column_of[line.center_id.id]] += line.cost_initial
            second[column_of[line.center_id.id]] += line.cost_residual
        result.append({"key": "first", "label": self.env._("First total"), "kind": "subtotal", "values": first})
        products = defaultdict(float)
        for provider, quotas in self.quota_ids.filtered(lambda quota: quota.kind == "closing").grouped("provider_id").items():
            values = defaultdict(float)
            for quota in quotas.filtered(lambda quota: quota.receiver_id.id in column_of):
                values[column_of[quota.receiver_id.id]] += quota.amount
            if provider.id in column_of:
                values[column_of[provider.id]] -= sum(quotas.mapped("amount"))
                products[column_of[provider.id]] += sum(quotas.filtered("product_id").mapped("amount"))
            if any(values.values()):
                result.append({"key": "p:%s" % provider.id, "label": self.env._("Closing of %s", self._cmc_label(provider)), "kind": "closing", "values": values})
        result.append({"key": "second", "label": self.env._("Second total"), "kind": "result", "values": second})
        if any(products.values()):
            result.append({"key": "products", "label": self.env._("Charged to the products"), "kind": "plain", "values": products})
        return labels, result

    @api.model
    def cmc_qac_data(self, run_id, compare_id=False, rows="nature", columns="center"):
        """The sheet for the client. Totals across the centers are only given to who sees every center (AC-10)."""
        if rows not in ROW_GROUPS or columns not in COLUMN_GROUPS:
            raise UserError(self.env._("Unknown grouping of the cost analysis sheet."))
        scope = self._cmc_qac_scope()
        run = self._cmc_qac_run(run_id)
        labels, lines = run._cmc_qac_values(rows, columns, scope)
        other = {}
        if compare_id:
            compared = self._cmc_qac_run(compare_id)
            other_labels, other_lines = compared._cmc_qac_values(rows, columns, scope)
            labels = {**labels, **{key: label for key, label in other_labels.items() if key not in labels}}
            other = {line["key"]: line for line in other_lines}
            known = {line["key"] for line in lines}
            at = next(i for i, line in enumerate(lines) if line["key"] == "first")
            lines[at:at] = [{**line, "values": {}} for line in other_lines if line["key"] not in known and line["kind"] == "plain" and line["key"] != "products"]
            at = next(i for i, line in enumerate(lines) if line["key"] == "second")
            lines[at:at] = [{**line, "values": {}} for line in other_lines if line["key"] not in known and line["kind"] == "closing"]
        currency = run.currency_id
        payload = []
        for line in lines:
            values = {key: currency.round(line["values"].get(key, 0.0)) for key in labels}
            row = {**line, "values": values, "total": currency.round(sum(values.values())) if scope is None else None}
            if compare_id:
                base = other.get(line["key"], {"values": {}})["values"]
                row["compare"] = {key: currency.round(base.get(key, 0.0)) for key in labels}
                row["difference"] = {key: currency.round(values[key] - row["compare"][key]) for key in labels}
                if scope is None:
                    row["compare_total"] = currency.round(sum(row["compare"].values()))
                    row["difference_total"] = currency.round(row["total"] - row["compare_total"])
            payload.append(row)
        total = {row["key"]: row["total"] or 0.0 for row in payload}
        return {
            "id": run.id, "title": run.name, "currency_id": currency.id,
            "period": "%s - %s" % (format_date(self.env, run.date_from), format_date(self.env, run.date_to)),
            "version": run.version_id.name or self.env._("Actual"),
            "state": self.env._("Confirmed") if run.cmc_confirmed else self.env._("Computed"),
            "columns": [{"key": key, "label": label} for key, label in labels.items()], "rows": payload,
            "warnings": (run.warning_text or "").split("\n") if scope is None and run.warning_text else [],
            # why None: the balance is a figure of the whole company
            "balance": currency.round(total["first"] - total["second"] - total.get("products", 0.0)) if scope is None else None,
        }

    @api.model
    def cmc_qac_open_cell(self, run_id, row, column, rows="nature", columns="center"):
        """What is behind a cell: the charges (rule, base, coefficient) or the cost lines, read with the user's rights."""
        scope = self._cmc_qac_scope()
        run = self._cmc_qac_run(run_id)
        centers = run.line_ids.center_id.filtered(lambda center: (scope is None or center.id in scope) and run._cmc_qac_column(center, columns)[0] == column)
        domain = Domain("run_id", "=", run.id)
        if row.startswith("p:"):
            provider = int(row[2:])
            charges = domain & Domain("kind", "=", "closing") & Domain("provider_id", "=", provider)
            return self._cmc_qac_open_charges(charges if provider in centers.ids else charges & Domain("receiver_id", "in", centers.ids))
        cells = run.cost_analysis_ids.filtered(lambda cell: cell.state == "pre" and cell.center_id in centers)
        if row.startswith("e:"):
            cells = cells.filtered(lambda cell: run._cmc_qac_row(cell.element_id, rows)[0] == row)
        elif row != "first":
            return self._cmc_qac_open_charges(domain & Domain("receiver_id", "in", centers.ids))
        if cells and all(cell.localization_rule_id for cell in cells):
            return self._cmc_qac_open_charges(
                domain & Domain("kind", "=", "localization") & Domain("receiver_id", "in", centers.ids) & Domain("element_id", "in", cells.element_id.ids)
            )
        if len(cells) == 1:
            return cells.action_open_cost_lines()
        if self.env["cmc.cost.analysis.line"].has_access("read"):
            return cells._cmc_open_cells()
        return self._cmc_qac_open_charges(domain & Domain("receiver_id", "in", centers.ids))

    @api.model
    def _cmc_qac_open_charges(self, domain):
        return {
            "type": "ir.actions.act_window", "name": self.env._("Charges"), "res_model": "cmc.closing.quota", "views": [(False, "list"), (False, "form")],
            "domain": list(domain), "context": {"create": False},
        }

    @api.model
    def cmc_qac_export(self, run_id, compare_id=False, rows="nature", columns="center"):
        """{name, content (base64)} of the sheet as shown."""
        data = self.cmc_qac_data(run_id, compare_id, rows, columns)
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = book.add_worksheet(self.env._("Cost analysis")[:31])
        bold, number = book.add_format({"bold": True}), book.add_format({"num_format": "#,##0.00"})
        strong = book.add_format({"num_format": "#,##0.00", "bold": True})
        sheet.write(0, 0, "%s · %s · %s · %s" % (data["title"], data["period"], data["version"], data["state"]), bold)
        parts = [("values", "total", "")]
        if compare_id:
            parts += [("compare", "compare_total", self.env._(" (compared)")), ("difference", "difference_total", self.env._(" (difference)"))]
        header = [(part, key["key"], key["label"] + suffix) for key in data["columns"] for part, _total, suffix in parts]
        with_total = data["balance"] is not None
        sheet.write_row(2, 0, [self.env._("Item")] + [label for _part, _key, label in header] + ([self.env._("Total") + suffix for _p, _t, suffix in parts] if with_total else []), bold)
        for index, row in enumerate(data["rows"], start=3):
            style = strong if row["kind"] in ("subtotal", "result") else number
            sheet.write(index, 0, row["label"], bold if style == strong else None)
            figures = [row[part][key] for part, key, _label in header] + ([row[total] for _part, total, _suffix in parts] if with_total else [])
            for position, figure in enumerate(figures, start=1):
                sheet.write_number(index, position, figure, style)
        sheet.set_column(0, 0, 34)
        sheet.set_column(1, len(header) + len(parts), 15)
        book.close()
        return {"name": "%s.xlsx" % data["title"], "content": base64.b64encode(output.getvalue()).decode()}
