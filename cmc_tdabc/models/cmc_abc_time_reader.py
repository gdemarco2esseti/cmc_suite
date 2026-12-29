"""Reader of the documents the times are computed and measured on: the allow-list of cmc_abc (DL-368) plus tasks, tickets and opportunities."""
from collections import defaultdict

from odoo import api, models

TIME_DOCUMENT_MODELS = ("project.task", "helpdesk.ticket", "crm.lead")


class CmcAbcTimeReader(models.AbstractModel):
    _name = "cmc.abc.time.reader"
    _inherit = ["cmc.abc.document.mixin"]
    _description = "ABC Time Document Reader"

    @api.model
    def _cmc_document_models(self):
        extra = [(model, self.env["ir.model"]._get(model).name) for model in TIME_DOCUMENT_MODELS if model in self.env]
        return super()._cmc_document_models() + extra

    @api.model
    def _cmc_history(self, model_name, res_ids, fnames):
        """{document id: [(date, field name, old value, new value, user id)]} of the tracked changes, oldest first.

        Values are technical: the history keeps selection labels in the language of who acted, mapped back through every installed language."""
        if not res_ids:
            return {}
        model = self.env[model_name]
        fields_by_id = {self.env["ir.model.fields"]._get(model_name, name).id: name for name in fnames}
        keys = {}
        for name in fields_by_id.values():
            field = model._fields[name]
            if field.type != "selection":
                continue
            keys[name] = {}
            for code, _label in self.env["res.lang"].get_installed():
                selection = field._description_selection(self.with_context(lang=code).env)
                keys[name].update({label: key for key, label in selection})

        def technical(value, side, name):
            if model._fields[name].type == "many2one":
                return value["%s_value_integer" % side]
            label = value["%s_value_char" % side]
            return keys.get(name, {}).get(label, label)

        # why sudo: the history of the documents is engine input, only figures leave the callers
        values = self.env["mail.tracking.value"].sudo().search([
            ("mail_message_id.model", "=", model_name), ("mail_message_id.res_id", "in", res_ids), ("field_id", "in", list(fields_by_id)),
        ])
        history = defaultdict(list)
        for value in values.sorted(lambda v: (v.mail_message_id.date, v.mail_message_id.id, v.id)):
            message = value.mail_message_id
            name = fields_by_id[value.field_id.id]
            history[message.res_id].append(
                (message.date, name, technical(value, "old", name), technical(value, "new", name), message.create_uid.id))
        return history

    def _cmc_check_tracked(self, fname):
        field = self.env[self.document_model]._fields.get(fname or "")
        if not field or not getattr(field, "tracking", False):
            label = dict(self._cmc_document_models())[self.document_model]
            return self.env._("The chosen state changes are not recorded in the history of the document %s.", label)
        return False

    @api.model
    def _cmc_open_document(self, model_name, res_id):
        self.env[model_name].browse(res_id).check_access("read")
        return {"type": "ir.actions.act_window", "res_model": model_name, "res_id": res_id, "view_mode": "form"}
