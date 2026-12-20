from odoo import models
from odoo.exceptions import UserError

REPORT_NAME = "cmc_process_costing.report_cost_of_production"


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        if self._get_report(report_ref).report_name == REPORT_NAME:
            ids = [res_ids] if isinstance(res_ids, int) else res_ids or []
            if self.env["cmc.process.run"].browse(ids).filtered(lambda run: run.state != "done"):
                raise UserError(self.env._("The cost of production report prints computed runs only: compute the run first."))
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
