"""Reader of the documents the times are computed and measured on: the allow-list of cmc_abc (DL-368) plus tasks, tickets and opportunities."""
import ast
from collections import defaultdict

from odoo import api, models
from odoo.exceptions import ValidationError

TIME_DOCUMENT_MODELS = ("project.task", "helpdesk.ticket", "crm.lead")
# a time is never tied to a person (DL-500): no path through these records, nor through who created or changed one
PERSON_MODELS = ("res.users", "hr.employee", "hr.employee.public", "mail.message", "mail.followers", "mail.activity")
PERSON_FIELDS = ("create_uid", "write_uid", "message_partner_ids")


class CmcAbcTimeReader(models.AbstractModel):
    _name = "cmc.abc.time.reader"
    _inherit = ["cmc.abc.document.mixin"]
    _description = "ABC Time Document Reader"

    @api.model
    def _cmc_document_models(self):
        extra = [(model, self.env["ir.model"]._get(model).name) for model in TIME_DOCUMENT_MODELS if model in self.env]
        return super()._cmc_document_models() + extra

    @api.model
    def _cmc_can_read(self, model_name):
        return bool(model_name) and model_name in self.env and self.env[model_name].has_access("read")

    @api.model
    def _cmc_path_fields(self, model_name, path):
        """The fields a path goes through; empty when it is not one."""
        found = []
        for name in (path or "").split("."):
            field = self.env[model_name]._fields.get(name) if model_name in self.env else None
            if not field:
                return []
            found.append(field)
            model_name = field.comodel_name
        return found

    @api.model
    def _cmc_path_label(self, model_name, path):
        """The labels of the fields of a path, as the user reads them on screen; the path itself when it is not one."""
        labels = [field._description_string(self.env) for field in self._cmc_path_fields(model_name, path)]
        return " / ".join(labels) or path or False

    @api.model
    def _cmc_condition_label(self, model_name, domain):
        """A domain in words; the text itself when it cannot be read."""
        try:
            tokens = ast.literal_eval((domain or "[]").strip())
            parts = []
            while tokens:
                parts.append(self._cmc_condition_words(model_name, tokens))
        except (ValueError, SyntaxError, TypeError, IndexError, KeyError):
            return domain
        return self.env._(" and ").join(parts) or False

    @api.model
    def _cmc_condition_words(self, model_name, tokens):
        """One term of the prefix notation, taken off ``tokens``."""
        token = tokens.pop(0)
        if token == "!":
            return self.env._("not (%s)", self._cmc_condition_words(model_name, tokens))
        if token in ("&", "|"):
            first, second = self._cmc_condition_words(model_name, tokens), self._cmc_condition_words(model_name, tokens)
            return "(%s%s%s)" % (first, self.env._(" or ") if token == "|" else self.env._(" and "), second)
        path, operator, value = token
        label = self._cmc_path_label(model_name, path)
        if value is False and operator in ("=", "!="):
            return self.env._("%s is empty", label) if operator == "=" else self.env._("%s is set", label)
        words = {
            "=": self.env._("is"), "!=": self.env._("is not"), "in": self.env._("is one of"), "not in": self.env._("is none of"),
            "like": self.env._("contains"), "ilike": self.env._("contains"), "not like": self.env._("does not contain"),
            "not ilike": self.env._("does not contain"),
        }
        return "%s %s %s" % (label, words.get(operator, operator), self._cmc_value_label(model_name, path, value))

    @api.model
    def _cmc_value_label(self, model_name, path, value):
        found = self._cmc_path_fields(model_name, path)
        if not found:
            return value
        field, values = found[-1], value if isinstance(value, (list, tuple)) else [value]
        if field.type == "selection":
            labels = dict(field._description_selection(self.env))
            values = [labels.get(item, item) for item in values]
        elif field.relational and all(isinstance(item, int) for item in values):
            # why sudo: names of the values the Controller typed in the condition (never people, DL-500)
            values = self.env[field.comodel_name].sudo().browse(values).exists().mapped("display_name")
        return ", ".join(str(item) for item in values)

    @api.model
    def _cmc_walk_field(self, model, path, to_one=True):
        field = super()._cmc_walk_field(model, path, to_one=to_one)
        if field:
            self._cmc_check_no_person(model._name, path)
        return field

    @api.model
    def _cmc_check_no_person(self, model_name, path):
        if self._cmc_is_personal(model_name, path):
            raise ValidationError(self._cmc_person_message(path))

    @api.model
    def _cmc_person_message(self, path):
        return self.env._("A time is never tied to a person: users, employees and who created or changed a record cannot be used (%s).", path)

    @api.model
    def _cmc_is_personal(self, model_name, path):
        for name in path.split("."):
            field = self.env[model_name]._fields.get(name) if model_name else None
            if not field:
                return False
            # why related: a copy of something of a person (the salesperson on a line, his name) is the same person
            if name in PERSON_FIELDS or field.comodel_name in PERSON_MODELS or field.related and self._cmc_is_personal(model_name, field.related):
                return True
            model_name = field.comodel_name
        return False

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

    @api.model
    def _cmc_state_label(self, model_name, fname, value):
        """The label of a state or the name of a stage, instead of the value the history keeps."""
        field = self.env[model_name]._fields.get(fname or "") if model_name in self.env else None
        if not (field and value):
            return value or False
        if field.type == "selection":
            return dict(field._description_selection(self.env)).get(value, value)
        if field.type == "many2one" and value.isdigit():
            # why sudo: the name of a stage
            return self.env[field.comodel_name].sudo().browse(int(value)).exists().display_name or value
        return value

    def _cmc_check_tracked(self, fname):
        field = self.env[self.document_model]._fields.get(fname or "")
        if not field or not getattr(field, "tracking", False):
            label = dict(self._cmc_document_models())[self.document_model]
            return self.env._("The chosen state changes are not recorded in the history of the document %s.", label)
        if self._cmc_is_personal(self.document_model, fname):
            return self._cmc_person_message(fname)
        return False

    @api.model
    def _cmc_open_document(self, model_name, res_id):
        self.env[model_name].browse(res_id).check_access("read")
        return {"type": "ir.actions.act_window", "res_model": model_name, "res_id": res_id, "view_mode": "form"}
