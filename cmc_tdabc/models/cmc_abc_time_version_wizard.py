"""FS-0406: the date a new version of a time equation starts from is chosen by the user."""
from odoo import fields, models


class CmcAbcTimeVersionWizard(models.TransientModel):
    _name = "cmc.abc.time.version.wizard"
    _description = "New Version of a Time Equation"

    equation_id = fields.Many2one("cmc.abc.time.equation", string="Time Equation", required=True, readonly=True, ondelete="cascade")
    date_from = fields.Date(string="Valid From", required=True)

    def action_cmc_create_version(self):
        self.ensure_one()
        return self.equation_id.action_cmc_new_version(self.date_from)
