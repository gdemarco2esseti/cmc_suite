from odoo import api, models


class CmcDecisionRowMixin(models.AbstractModel):
    """Input row of the document: refused before anything is written when the document is closed."""

    _name = "cmc.decision.row.mixin"
    _inherit = ["cmc.decision.guard.mixin", "cmc.run.line.mixin"]
    _description = "Decision document row"
    _cmc_run_field = "decision_id"

    def _cmc_decisions_of(self, vals_list):
        return self.env["cmc.decision"].browse({vals["decision_id"] for vals in vals_list if vals.get("decision_id")})

    @api.model_create_multi
    def create(self, vals_list):
        if not self._cmc_engine():
            self._cmc_decisions_of(vals_list)._cmc_check_document_open()
        return super().create(vals_list)
