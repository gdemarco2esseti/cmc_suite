"""FS-0307 - print and Excel of the decision document: from the snapshot when there is one."""

import base64
import io

import xlsxwriter

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date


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

    def _cmc_classification_labels(self):
        return dict(self.env["cmc.decision.entry"]._fields["classification"]._description_selection(self.env))

    def _cmc_xlsx_content(self):
        document = self._cmc_document()
        labels = self._cmc_classification_labels()
        names = [alternative["name"] for alternative in document["alternatives"]]
        rows = [
            [self.env._("Decision"), document["number"], document["title"]],
            [self.env._("Type"), document["type"]],
            [self.env._("Object"), document["object"]],
            [self.env._("Horizon"), document["horizon"]],
            [self.env._("Assumptions"), document["assumptions"]],
            [],
            [self.env._("Entry"), *names, self.env._("Classification"), self.env._("Reason")],
            *(
                [entry["name"], *entry["amounts"], labels[entry["classification"]], entry["classification_reason"]]
                for entry in document["entries"]
            ),
            [],
            [self.env._("Result"), *names],
            *(
                [label, *(alternative[key] for alternative in document["alternatives"])]
                for label, key in (
                    (self.env._("Benefits"), "benefits"), (self.env._("Costs"), "costs"),
                    (self.env._("Differential result"), "differential"), (self.env._("Excluded items"), "excluded_total"),
                )
            ),
            [],
            *([self.env._("Excluded"), item["name"], labels[item["classification"]], item["amount"]] for item in document["excluded"]),
            *([self.env._("Attached analysis"), link["name"]] for link in document["links"]),
            [self.env._("Qualitative aspects"), document["qualitative_aspects"]],
            [self.env._("Proposed outcome"), document["proposed_outcome"]],
            *(
                [self.env._("Approval"), approval.user_id.name, format_date(self.env, approval.date.date()), approval.reason]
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
