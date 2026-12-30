"""FS-0407 US-06: the paths the documents follow through their tracked states, with their frequencies."""
from collections import Counter

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command


class CmcAbcTimePath(models.Model):
    _name = "cmc.abc.time.path"
    _inherit = ["cmc.abc.time.reader"]
    _description = "Process Variants"
    _order = "date_from desc, id desc"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    document_model = fields.Selection(required=True)
    tracked_field = fields.Char(string="Tracked Field", required=True, default="state")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    document_count = fields.Integer(string="Documents", readonly=True, copy=False)
    line_ids = fields.One2many("cmc.abc.time.path.line", "analysis_id", string="Variants", readonly=True)

    @api.constrains("document_model", "tracked_field")
    def _check_tracked_field(self):
        for analysis in self:
            message = analysis._cmc_check_tracked(analysis.tracked_field)
            if message:
                raise ValidationError(message)

    @api.model_create_multi
    def create(self, vals_list):
        analyses = super().create(vals_list)
        # checked on the records: a default_document_count in the context fills vals only inside super()
        analyses._cmc_check_computed_only(any(analysis.document_count or analysis.line_ids for analysis in analyses))
        return analyses

    def write(self, vals):
        self._cmc_check_computed_only(bool({"document_count", "line_ids"} & vals.keys()))
        return super().write(vals)

    def _cmc_check_computed_only(self, typed):
        # Compute writes them in sudo
        if typed and not self.env.su:
            raise UserError(self.env._("The variants are written by Compute only."))

    def action_cmc_compute(self):
        self.ensure_one()
        self.check_access("write")
        documents = self._cmc_documents(self.date_from, self.date_to, self.company_id)
        fname = self.tracked_field
        history = self._cmc_history(self.document_model, documents.ids, [fname])
        field = self.env[self.document_model]._fields[fname]
        if field.type == "many2one":
            # why sudo: names of the stages the documents went through
            stages = self.env[field.comodel_name].sudo().browse({value for changes in history.values() for c in changes for value in c[2:4]})
            labels = {stage.id: stage.display_name for stage in stages.exists()}
        else:
            labels = dict(field._description_selection(self.env))
        paths = Counter()
        for changes in history.values():
            steps = [changes[0][2], *(change[3] for change in changes)]
            if steps[0] == "draft":
                steps = steps[1:]
            paths[tuple(steps)] += 1
        total = sum(paths.values())
        # why sudo: the variants are written by the system, users only read them
        self.sudo().line_ids.unlink()
        self.sudo().write({"document_count": total, "line_ids": [
            Command.create({"path": " → ".join(str(labels.get(step, step or "")) for step in steps), "frequency": count,
                            "share": count / total * 100.0})
            for steps, count in paths.most_common()
        ]})
        return True


class CmcAbcTimePathLine(models.Model):
    _name = "cmc.abc.time.path.line"
    _description = "Process Variant"
    _order = "frequency desc, id"

    analysis_id = fields.Many2one("cmc.abc.time.path", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="analysis_id.company_id", store=True, index=True)
    path = fields.Char(required=True)
    frequency = fields.Integer()
    share = fields.Float(string="Share (%)", aggregator=None)
