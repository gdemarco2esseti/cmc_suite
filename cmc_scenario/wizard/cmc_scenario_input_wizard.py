from odoo import fields, models
from odoo.exceptions import UserError


class CmcScenarioInputWizard(models.TransientModel):
    _name = "cmc.scenario.input.wizard"
    _description = "Add Uncertain Inputs"

    simulation_id = fields.Many2one("cmc.scenario.simulation", required=True, ondelete="cascade")
    line_ids = fields.One2many("cmc.scenario.input.wizard.line", "wizard_id", string="Inputs")

    def action_confirm(self):
        self.ensure_one()
        selected = self.line_ids.filtered("selected")
        if not selected:
            raise UserError(self.env._("Tick at least one input."))
        self.env["cmc.scenario.variable"].create([
            {
                "simulation_id": self.simulation_id.id, "name": line.label, "input_path": line.input_path,
                "distribution": "normal", "mean": line.base_value,
            }
            for line in selected
        ])
        return {"type": "ir.actions.act_window_close"}


class CmcScenarioInputWizardLine(models.TransientModel):
    _name = "cmc.scenario.input.wizard.line"
    _description = "Add Uncertain Inputs Line"
    _order = "id"

    wizard_id = fields.Many2one("cmc.scenario.input.wizard", required=True, ondelete="cascade")
    input_path = fields.Char(required=True, readonly=True)
    label = fields.Char(readonly=True)
    base_value = fields.Float(digits=(16, 4), readonly=True)
    selected = fields.Boolean()
