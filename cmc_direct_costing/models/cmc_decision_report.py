"""FS-0307 - print and Excel of the decision document: from the snapshot when there is one."""

import base64
import io

import xlsxwriter

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from odoo.addons.cmc_base.models.cmc_utils import company_day


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    def _cmc_document(self):
        """What is printed: the frozen figures once submitted, the current ones for a draft."""
        self.ensure_one()
        self.check_access("read")
        if self._cmc_awaits_compute():
            raise UserError(self.env._("Compute the decision before printing or exporting it: its inputs may have changed."))
        # why sudo: the frozen document is of the Direction, the figures of the company are left out below for the others
        document = self.sudo().snapshot or self._cmc_document_vals()
        if self._has_field_access(self._fields["snapshot"], "read"):
            return document
        results = {
            name: value for name, value in document.get("results", {}).items() if self._has_field_access(self._fields[name], "read")
        }
        return {key: value for key, value in {**document, "results": results}.items() if key != "with_without"}

    def _cmc_printed_day(self, moment):
        """The day of a signature is that of the company, whoever prints (DL-547)."""
        self.ensure_one()
        return format_date(self.env, company_day(self.company_id, moment))

    def _cmc_classification_labels(self):
        return dict(self.env["cmc.decision.entry"]._fields["classification"]._description_selection(self.env))

    def _cmc_xlsx_type_rows(self):
        """Verdict and results of the types that compute from their own rows, as printed."""
        self.ensure_one()
        if self.state != "done":
            return []
        rows = []
        if self.verdict_label:
            rows += [[], [self.env._("Verdict"), self.verdict_label], [self._cmc_verdict_amount_label(), self.verdict_amount]]
        if self.mix_result_ids:
            rows += [
                [], [self.env._("Product"), self.env._("Unit contribution"), self.env._("Planned quantity"), self.env._("Contribution")],
                *([row.mix_line_id.name, row.mc_unit, row.planned_qty, row.contribution] for row in self.mix_result_ids),
                [self.env._("Total contribution of the mix"), self.mix_total_mc],
                [], [self.env._("Constraint"), self.env._("Capacity"), self.env._("Used"), self.env._("Saturation %")],
                *([row.resource_id.name or self.env._("Revenue cap"), row.capacity, row.used_qty, row.saturation] for row in self.mix_resource_result_ids),
            ]
        if self.cash_flow_result_ids:
            rows += [
                [], [self.env._("Year"), self.env._("Differential flow"), self.env._("Present value"), self.env._("Cumulative present value")],
                *([row.year, row.net_flow, row.present_value, row.cumulative_pv] for row in self.cash_flow_result_ids),
            ]
        return rows

    def _cmc_xlsx_content(self):
        document = self._cmc_document()
        labels = self._cmc_classification_labels()
        names = [alternative["name"] for alternative in document["alternatives"]]
        figures = any(alternative["benefits"] or alternative["costs"] or alternative["excluded_total"] for alternative in document["alternatives"])
        rows = [
            [self.env._("Decision"), document["number"], document["title"]],
            [self.env._("Type"), document["type"]],
            [self.env._("Object"), document["object"]],
            *([[self.env._("Customer"), document["customer"]]] if document.get("customer") else []),
            [self.env._("Horizon"), document["horizon"]],
            [self.env._("Assumptions"), document["assumptions"]],
            [],
            *([[self.env._("Entry"), *names, self.env._("Classification"), self.env._("Reason")]] if document["entries"] else []),
            *([label, amount] for label, amount, _kind in document.get("quote", [])),
            *(
                [entry["name"], *entry["amounts"], labels[entry["classification"]], entry["classification_reason"]]
                for entry in document["entries"]
            ),
            [],
            *([[self.env._("Result"), *names]] if figures else []),
            *(
                [label, *(alternative[key] for alternative in document["alternatives"])]
                for label, key in (
                    (self.env._("Benefits"), "benefits"), (self.env._("Costs"), "costs"),
                    (self.env._("Differential result"), "differential"), (self.env._("Excluded items"), "excluded_total"),
                )
                # a type that computes from its own rows has nothing here: a row of zeros would read as a result
                if figures and any(alternative[key] for alternative in document["alternatives"])
            ),
            *self._cmc_xlsx_type_rows(),
            [],
            *([self.env._("Excluded"), item["name"], labels[item["classification"]], item["amount"]] for item in document["excluded"]),
            *([self.env._("Attached analysis"), link["name"]] for link in document["links"]),
            [self.env._("Qualitative aspects"), document["qualitative_aspects"]],
            [self.env._("Proposed outcome"), document["proposed_outcome"]],
            *(
                [self.env._("Approval"), approval.user_id.name, self._cmc_printed_day(approval.date), approval.reason]
                for approval in self.approval_ids
            ),
        ]
        output = io.BytesIO()
        # why strings_to_formulas off: typed texts stay texts
        book = xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False})
        sheet = book.add_worksheet(self.env._("Decision"))
        for index, row in enumerate(rows):
            sheet.write_row(index, 0, row)
        sheet.set_column(0, 0, 32)
        sheet.set_column(1, len(names) + 2, 20)
        book.close()
        return output.getvalue()

    def action_export_xlsx(self):
        self.ensure_one()
        content = self._cmc_xlsx_content()
        name = "%s.xlsx" % self.number
        # why sudo: the Direction reads the decision and cannot write it, and an attachment asks for write access
        Attachment = self.env["ir.attachment"].sudo()
        # only the earlier export: a file of the user may carry the same name
        Attachment.search([("res_model", "=", self._name), ("res_id", "=", self.id), ("cmc_decision_export", "=", True)]).unlink()
        attachment = Attachment.create(
            {"name": name, "res_model": self._name, "res_id": self.id, "datas": base64.b64encode(content), "cmc_decision_export": True}
        )
        return {"type": "ir.actions.act_url", "url": "/web/content/%s?download=true" % attachment.id, "target": "self"}


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    cmc_decision_export = fields.Boolean(string="Decision Export", readonly=True, copy=False)


class ReportCmcDecision(models.AbstractModel):
    _name = "report.cmc_direct_costing.report_cmc_decision"
    _description = "Decision document report"

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["cmc.decision"].browse(docids)
        documents = {doc.id: doc._cmc_document() for doc in docs}
        return {
            "doc_ids": docids, "doc_model": "cmc.decision", "docs": docs, "documents": documents,
            "labels": docs._cmc_classification_labels(), "format_date": lambda day: format_date(self.env, day),
        }
