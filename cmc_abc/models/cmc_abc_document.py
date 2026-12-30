"""One reader of the Odoo documents, limited to an allow-list (DL-368): counting rules, and later time equations and event logs."""
import ast
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import company_bounds, company_day

DOCUMENT_MODELS = (
    "sale.order", "sale.order.line", "purchase.order", "purchase.order.line", "stock.picking", "stock.move", "account.move",
    "account.move.line", "mrp.production", "mrp.workorder", "mrp.bom", "account.analytic.line",
)
# model a path may end on -> type of its cost object
OBJECT_MODELS = {
    "product.product": "product", "res.partner": "customer", "project.project": "project", "crm.team": "channel", "sale.order": "order",
}
ANY_OPERATORS = ("any", "not any")


class CmcAbcDocumentMixin(models.AbstractModel):
    _name = "cmc.abc.document.mixin"
    _description = "ABC Document Reader"

    document_model = fields.Selection(selection="_cmc_document_models", string="Document Type")
    document_domain = fields.Char(string="Filter", default="[]")
    date_field = fields.Char(string="Reference Date", help="Stored date of the document, e.g. date_order or order_id.date_order.")

    @api.model
    def _cmc_document_models(self):
        return [(model, self.env["ir.model"]._get(model).name) for model in DOCUMENT_MODELS if model in self.env]

    @api.constrains("document_model", "document_domain", "date_field")
    def _check_reader(self):
        for reader in self:
            # why: the ORM does not refuse an unlisted Selection value at create
            if reader.document_model not in dict(reader._cmc_document_models()):
                raise ValidationError(self.env._("The document type is not valid: choose one of the list."))
            model = reader._cmc_document_env()
            field = reader._cmc_walk_field(model, reader.date_field)
            if not field or field.type not in ("date", "datetime") or not field.store:
                raise ValidationError(self.env._("The reference date is not valid: give a stored date of the document."))
            try:
                domain = ast.literal_eval((reader.document_domain or "[]").strip())
                if not isinstance(domain, list) or not reader._cmc_domain_allowed(model, domain):
                    raise ValueError(reader.document_domain)
                Domain(domain).validate(model.sudo())
            except (ValueError, SyntaxError, TypeError, KeyError, AssertionError, NotImplementedError) as error:
                raise ValidationError(self.env._("The document filter is not valid: %s", reader.document_domain)) from error

    def _cmc_document_env(self):
        # why sudo(False): constraints run as superuser, field groups must be those of who writes the rule
        return self.env[self.document_model].sudo(False)

    @api.model
    def _cmc_walk_field(self, model, path, to_one=True):
        """Last field of a dotted path the user may read, None when the path is not valid."""
        field = None
        for name in (path or "").split("."):
            if field:
                if not field.relational or (to_one and field.type != "many2one"):
                    return None
                model = self.env[field.comodel_name].sudo(False)
            field = model._fields.get(name)
            if not field or not model._has_field_access(field, "read"):
                return None
        return field

    @api.model
    def _cmc_domain_allowed(self, model, domain):
        """Every field of the raw filter, dotted paths and ``any`` sub-domains included, is one the user may read."""
        for item in domain:
            if isinstance(item, str):
                continue
            path, operator, value = item
            if not isinstance(path, str) or not isinstance(operator, str):
                return False
            operator = operator.lower()  # why: the ORM takes "ANY" for "any"
            if operator.endswith("!") and operator != "!=":
                return False
            field = self._cmc_walk_field(model, path, to_one=False)
            if not field:
                return False
            # why: the filter runs in sudo: a sub-filter that is not walked here is refused ("id any" needs no relation)
            if operator in ANY_OPERATORS and not (
                    field.relational and isinstance(value, (list, tuple))
                    and self._cmc_domain_allowed(self.env[field.comodel_name].sudo(False), value)):
                return False
        return True

    def _cmc_documents(self, date_from, date_to, company):
        """Documents of ``company`` dated in the span (last day included, in the timezone of the company); cancelled ones never."""
        self.ensure_one()
        if self.document_model not in self.env:
            return self.browse()  # the module of the documents was uninstalled
        # why sudo: the figure is read by users with no right on the documents; type and fields are checked at save
        model = self.env[self.document_model].sudo().with_context(active_test=False)
        domain = Domain(ast.literal_eval((self.document_domain or "[]").strip())) & Domain("company_id", "=", company.id)
        if self._cmc_walk_field(model, self.date_field).type == "datetime":
            start, stop = company_bounds(company, date_from, date_to)
            domain &= Domain(self.date_field, ">=", start) & Domain(self.date_field, "<", stop)
        else:
            domain &= Domain(self.date_field, ">=", date_from) & Domain(self.date_field, "<=", date_to)
        state = "parent_state" if model._name == "account.move.line" else "state"
        if state in model._fields:
            domain &= Domain(state, "!=", "cancel")
        return model.search(domain)

    @api.model
    def _cmc_value(self, document, path):
        """Value of a field reached through Many2one fields."""
        value = document
        for name in path.split("."):
            value = value[name]
        return value

    def _cmc_document_day(self, document, company):
        """Reference day of a document: that of the company when the field holds a date and time (DL-547)."""
        self.ensure_one()
        value = self._cmc_value(document, self.date_field)
        return company_day(company, value) if isinstance(value, datetime) else value

    @api.model
    def _cmc_path_records(self, document, path):
        """Records at the end of the path, one per row crossed (repetitions are the weight of a shared document)."""
        records = [document]
        for name in path.split("."):
            records = [child for record in records for child in record[name]]
        return records

    def _cmc_object_type(self, model):
        return getattr(self, "object_type", False) or OBJECT_MODELS[model]

    def _cmc_document_object(self, document, path):
        """Cost objects the path of one document leads to (created the first time), empty when it leads nowhere."""
        self.ensure_one()
        records = self._cmc_path_records(document.sudo(), path)  # why sudo: as for the documents
        if not records:
            return self.env["cmc.cost.object"]
        targets = records[0].browse(list(dict.fromkeys(record.id for record in records)))
        return self.env["cmc.cost.object"]._cmc_ensure_objects(
            targets, company=document.sudo().company_id, object_type=self._cmc_object_type(targets._name))
