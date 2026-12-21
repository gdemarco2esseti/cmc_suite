from odoo import api, fields, models
from odoo.exceptions import UserError


class CmcForceClassificationWizard(models.TransientModel):
    _name = "cmc.force.classification.wizard"
    _description = "Force the Classification of a Journal Item"

    item_id = fields.Many2one("cmc.unclassified.item", string="Queue Item")
    move_line_id = fields.Many2one("account.move.line", string="Journal Item", compute="_compute_move_line_id", store=True, readonly=False)
    destination_id = fields.Many2one(
        "account.analytic.account", string="Destination", required=True, domain="[('cmc_child_ids', '=', False), ('cmc_is_grouping', '=', False)]",
    )
    element_id = fields.Many2one("cmc.cost.element", string="Nature")
    cmc_behavior = fields.Selection(
        selection=lambda self: self.env["account.analytic.line"]._fields["cmc_behavior"]._description_selection(self.env),
        string="Cost Behavior",
    )
    cmc_directness = fields.Selection(
        selection=lambda self: self.env["account.analytic.line"]._fields["cmc_directness"]._description_selection(self.env),
        string="Imputation",
    )
    reason = fields.Text(string="Reason")

    @api.depends("item_id")
    def _compute_move_line_id(self):
        for wizard in self:
            wizard.move_line_id = wizard.item_id.move_line_id

    def action_apply(self):
        self.ensure_one()
        if not (self.reason or "").strip():
            raise UserError(self.env._("Give the reason for the forcing."))
        # DL-068: the item is the one picked, or the smallest of the line
        # why sudo: the Analyst reads the queue item of a line he has no accounting right on
        item = self.item_id or self.env["cmc.unclassified.item"].sudo().search([("move_line_id", "=", self.move_line_id.id)], order="amount", limit=1)
        # DL-063: a negative item is a correction of a closed month, with no destination to force
        if item and item.currency_id.compare_amounts(item.amount, 0.0) < 0:
            raise UserError(self.env._(
                "A negative item corrects a closed month and cannot be forced: it does not block the closing of the month."
            ))
        # a line without an item that lives in a closed month cannot be forced either (DL-090)
        month = item.date if item else self.move_line_id.sudo().cmc_month
        self.env["cmc.control.period"]._cmc_check_open_many([(self.move_line_id.company_id.id, False, month)] if month else [])
        # why sudo: the Analyst forces journal items he has no accounting right on; the forcing stays his (create_uid)
        move_line = self.move_line_id.sudo()
        Manual = self.env["cmc.manual.classification"]
        # a new forcing replaces the active one of the line: the old stays in the history
        Manual.search([("move_line_id", "=", move_line.id), ("forced_destination", "=", True)]).write(
            {"active": False, "cancelled_by_id": self.env.uid, "cancelled_on": fields.Datetime.now()}
        )
        # why: the Analyst forcing a line only reads the mapping to record its nature; the record rules are company-based
        Mapping = self.env["cmc.account.mapping"].sudo()
        candidates = Mapping._cmc_mappings_for(move_line.company_id, move_line.account_id).get(move_line.account_id.id, ())
        mapping = Mapping._cmc_pick(candidates, move_line._cmc_reference_months()[move_line.id][1])
        Manual.create({
            "move_line_id": move_line.id, "center_id": self.destination_id.id, "reason": self.reason.strip(), "forced_destination": True,
            "cmc_cost_element_id": self.element_id.id or (mapping.element_id.id if mapping.outcome == "mapped" else False),
            "cmc_behavior": self.cmc_behavior or False, "cmc_directness": self.cmc_directness or "indirect",
        })
        move_line._cmc_rebuild_suite_lines()
        return {"type": "ir.actions.act_window_close"}
