from odoo import fields, models


class CmcLabourTransferRead(models.Model):
    """One timesheet line as a computed labour transfer read it: the rows exist while the run is computed."""

    _name = "cmc.labour.transfer.read"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Hours Read by a Labour Transfer"
    _order = "date, id"

    transfer_id = fields.Many2one("cmc.labour.transfer", required=True, ondelete="cascade", index=True, readonly=True)
    # emptied when the line is deleted: the hours read stay, the checks report the difference
    line_id = fields.Many2one("account.analytic.line", string="Timesheet Line", ondelete="set null", readonly=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    date = fields.Date(string="Month", required=True, readonly=True)
    hours = fields.Float(readonly=True)
    project_id = fields.Many2one("project.project", readonly=True)
    employee_id = fields.Many2one("hr.employee", readonly=True)

    # one executed transfer reads a line; also the index of the reverse lookup
    _line_uniq = models.UniqueIndex("(line_id) WHERE line_id IS NOT NULL", "These hours are already read by a labour transfer.")
    _company_month_idx = models.Index("(company_id, date)")
