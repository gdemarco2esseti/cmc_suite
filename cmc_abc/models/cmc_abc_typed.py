"""Records whose results the system alone writes: values sent by a client and ``default_*`` of the context are both refused."""
from odoo import api, models
from odoo.exceptions import UserError


class CmcAbcTyped(models.AbstractModel):
    _name = "cmc.abc.typed"
    _description = "ABC Typed Record"
    # stored fields, not computed, that only the system sets
    _cmc_system_fields = ()

    def _cmc_system_message(self):
        return self.env._("The results of a prototype are computed, not typed.")

    def _cmc_check_typed(self, vals_list):
        if not self.env.su and any(self._fields[name].readonly for vals in vals_list for name in vals if name in self._fields):
            raise UserError(self._cmc_system_message())

    def _cmc_check_born(self):
        """On the records, whatever the values came from."""
        for field in self._fields.values():
            if field.store and field.compute and field.readonly:
                self.env.add_to_compute(field, self)
        if any(record[name] != "draft" if name == "state" else record[name] for record in self for name in self._cmc_system_fields):
            raise UserError(self._cmc_system_message())

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_typed(vals_list)
        records = super().create(vals_list)
        if not self.env.su:
            records._cmc_check_born()
        return records

    def write(self, vals):
        self._cmc_check_typed([vals])
        return super().write(vals)
