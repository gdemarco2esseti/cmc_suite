from odoo import api, fields, models
from odoo.exceptions import UserError


class CmcScenarioRunMixin(models.AbstractModel):
    """Run of WP-11: header outputs written by Compute only, plan figures read through the version evaluator (AD-102)."""

    _name = "cmc.scenario.run.mixin"
    _inherit = ["cmc.run.mixin"]
    _description = "CMC scenario run"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    evaluator_key = fields.Selection(
        selection="_selection_evaluator_key", required=True, help="Evaluator that turns a plan version into profit amounts.",
    )
    evaluator_param_ref = fields.Reference(
        selection="_selection_evaluator_param", string="Evaluator Parameter",
        help="Record the evaluator reads besides the version (e.g. the cost-volume-profit analysis).",
    )
    evaluator_needs_param = fields.Boolean(compute="_compute_evaluator_needs_param")

    @api.depends("evaluator_key")
    def _compute_evaluator_needs_param(self):
        # why: the views show/require the parameter from the evaluator registry, never from a hard-coded key
        needing = {entry["key"] for entry in self.env["cmc.plan.version"]._cmc_scenario_evaluators() if entry.get("param_model")}
        for run in self:
            run.evaluator_needs_param = run.evaluator_key in needing

    @api.model
    def _selection_evaluator_key(self):
        return self.env["cmc.plan.version"]._cmc_scenario_evaluator_selection()

    @api.model
    def _selection_evaluator_param(self):
        models = {entry["param_model"] for entry in self.env["cmc.plan.version"]._cmc_scenario_evaluators() if entry.get("param_model")}
        return [(model, self.env[model]._description) for model in sorted(models) if model in self.env]

    def _scenario_prepare(self, version):
        """The evaluator of the run for `version`: one batched read, then pure `evaluate(values)`."""
        entry = version._cmc_scenario_evaluator(self.evaluator_key)
        if not entry.get("param_model"):
            return entry["prepare"](version)
        param = self.evaluator_param_ref
        if not param or param._name != entry["param_model"]:
            raise UserError(self.env._("The evaluator %(name)s needs a %(model)s to read.", name=entry["name"], model=self.env[entry["param_model"]]._description))
        return entry["prepare"](version, param)

    def _scenario_amounts(self, version):
        """{(center_id, element_id, month): amount in company currency} of `version` at its own inputs."""
        entry = version._cmc_scenario_evaluator(self.evaluator_key)
        if not entry.get("versioned"):
            raise UserError(self.env._(
                "The evaluator %s does not depend on the version: comparing or consolidating versions with it is meaningless.",
                entry["name"],
            ))
        prepared = self._scenario_prepare(version)
        return {key: version._cmc_to_company_currency(amount) for key, amount in prepared["evaluate"](prepared["inputs"]).items()}

    @staticmethod
    def _scenario_sorted(keys):
        return sorted(keys, key=lambda key: (key[2], key[0] or 0, key[1] or 0))
