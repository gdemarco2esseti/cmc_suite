from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start


# context sentinel: only the server marks a preview as done (DL-057 W3)
CMC_PREVIEW = object()


class CmcReclassifyWizard(models.TransientModel):
    _name = "cmc.reclassify.wizard"
    _description = "Reclassify a Period"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Month", required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    preview_done = fields.Boolean(readonly=True)
    preview_line_ids = fields.One2many("cmc.reclassify.preview.line", "wizard_id", string="Changes")
    line_count = fields.Integer(compute="_compute_totals")
    total_amount = fields.Monetary(compute="_compute_totals")

    @api.depends("preview_line_ids.amount")
    def _compute_totals(self):
        for wizard in self:
            wizard.line_count = len(wizard.preview_line_ids)
            wizard.total_amount = sum(wizard.preview_line_ids.mapped("amount"))

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([
            {**{k: v for k, v in vals.items() if k != "preview_done"}, **({"date": month_start(fields.Date.to_date(vals["date"]))} if vals.get("date") else {})}
            for vals in vals_list
        ])

    def write(self, vals):
        server = self.env.context.get("cmc_preview") is CMC_PREVIEW
        vals = {k: v for k, v in vals.items() if server or k != "preview_done"}
        if vals.get("date"):
            vals["date"] = month_start(fields.Date.to_date(vals["date"]))
        if vals.keys() & {"date", "company_id"} and not server:
            # the preview belongs to one period: another period needs its own
            vals = {**vals, "preview_done": False, "preview_line_ids": [Command.clear()]}
        return super().write(vals)

    def _cmc_check_company(self):
        # why before any sudo: the readers below run in sudo, where the company gate of the Controller no longer applies
        if self.company_id not in self.env.companies:
            raise AccessError(self.env._("You are not allowed to reclassify %s.", self.company_id.display_name))

    def action_preview(self):
        self.ensure_one()
        self._cmc_check_company()
        rows = self.env["account.move.line"]._cmc_reclassify_diff(self.company_id, self.date, month_end(self.date))
        self.with_context(cmc_preview=CMC_PREVIEW).write({
            "preview_done": True, "preview_line_ids": [Command.clear()] + [Command.create(row) for row in rows],
        })
        return {
            "type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id, "view_mode": "form", "target": "new",
            "name": self.env._("Reclassify the period"),
        }

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controller can apply a reclassification."))
        self._cmc_check_company()
        if not self.preview_done:
            raise UserError(self.env._("Run the preview of the same period before applying."))
        self.env["cmc.control.period"]._cmc_check_open(self.company_id, [self.date])
        # the diff is computed again, as the user: it must be the one he saw
        rows = self.env["account.move.line"]._cmc_reclassify_diff(self.company_id, self.date, month_end(self.date))
        seen = {(line.move_line_id.id, line.before, line.after) for line in self.preview_line_ids}
        if seen != {(row["move_line_id"], row["before"], row["after"]) for row in rows}:
            raise UserError(self.env._("The classification changed after the preview: run the preview again before applying."))
        # why sudo: the Controller who applies has no accounting right; the preview he saw is the contract
        MoveLine = self.env["account.move.line"].sudo()
        MoveLine._cmc_reclassify_apply(self.company_id, self.date, month_end(self.date), move_lines=MoveLine.browse([row["move_line_id"] for row in rows]))
        return {"type": "ir.actions.act_window_close"}


class CmcReclassifyPreviewLine(models.TransientModel):
    _name = "cmc.reclassify.preview.line"
    _description = "Reclassification Preview Line"
    _order = "id"

    wizard_id = fields.Many2one("cmc.reclassify.wizard", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    move_line_id = fields.Many2one("account.move.line", string="Journal Item")
    amount = fields.Monetary()
    before = fields.Char()
    after = fields.Char()
    rule_id = fields.Many2one("cmc.classification.rule", string="Rule")
