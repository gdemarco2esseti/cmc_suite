from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CmcRateHolderMixin(models.AbstractModel):
    """One Reference over the `holder_model` / `holder_id` columns of rate-like records (AD-120).

    The columns stay on the consumer (they are NOT NULL there): this mixin only translates the Reference."""

    _name = "cmc.rate.holder.mixin"
    _description = "CMC rate holder"

    holder_ref = fields.Reference(
        selection="_selection_holder_ref", string="Holder", compute="_compute_holder_ref", inverse="_inverse_holder_ref"
    )

    def _cmc_rate_holder_models(self):
        return [
            ("account.analytic.account", self.env._("Cost Center")),
            ("cmc.cost.object", self.env._("Cost Object")),
        ]

    @api.model
    def _selection_holder_ref(self):
        return [(model, label) for model, label in self._cmc_rate_holder_models() if model in self.env]

    @api.depends("holder_model", "holder_id")
    def _compute_holder_ref(self):
        for rec in self:
            holder = rec.holder_model in self.env and rec.holder_id and self.env[rec.holder_model].browse(rec.holder_id)
            rec.holder_ref = holder and holder.exists() or False

    def _inverse_holder_ref(self):
        for rec in self:
            rec.holder_model = rec.holder_ref._name if rec.holder_ref else False
            rec.holder_id = rec.holder_ref.id if rec.holder_ref else False

    @api.constrains("holder_model")
    def _check_holder_model(self):
        allowed = {model for model, _label in self._cmc_rate_holder_models()}
        if any(rec.holder_model and rec.holder_model not in allowed for rec in self):
            raise ValidationError(self.env._("The holder must be one of: %s.", ", ".join(sorted(allowed))))

    @api.model
    def _cmc_holder_columns(self, vals):
        # why: create() INSERTs the stored columns before any inverse runs (NOT NULL on rates)
        if "holder_ref" not in vals:
            return vals
        vals = dict(vals)
        ref = vals.pop("holder_ref")
        if isinstance(ref, str):
            model, _sep, res_id = ref.partition(",")
            ref = self.env[model].browse(int(res_id)) if model in self.env and res_id else False
        vals["holder_model"] = ref._name if ref else False
        vals["holder_id"] = ref.id if ref else False
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._cmc_holder_columns(vals) for vals in vals_list])

    def write(self, vals):
        return super().write(self._cmc_holder_columns(vals))
