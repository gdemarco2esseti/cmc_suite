from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CmcManualClassification(models.Model):
    _name = "cmc.manual.classification"
    _description = "CMC Manual Classification"
    _check_company_auto = True

    # Durable home of a MANUAL cost classification.
    #
    # account.move.button_draft unlinks every analytic line of the entry and
    # re-posting recreates brand-new records, so the override cannot live on the
    # (derived) analytic line. The journal item survives, but it fans out 1:N to
    # analytic lines (split distribution): the key is therefore the pair
    # (journal item, cost center of the analytic line).
    move_line_id = fields.Many2one(
        "account.move.line", required=True, index=True, ondelete="cascade"
    )
    center_id = fields.Many2one(
        "account.analytic.account", required=True, ondelete="cascade", check_company=True
    )
    company_id = fields.Many2one(
        related="move_line_id.company_id", store=True, index=True
    )
    cmc_cost_element_id = fields.Many2one(
        "cmc.cost.element", string="Cost Element", ondelete="set null"
    )
    cmc_behavior = fields.Selection(
        selection=lambda self: self.env["account.analytic.line"]._fields["cmc_behavior"]._description_selection(self.env),
        string="Cost Behavior",
    )
    cmc_directness = fields.Selection(
        selection=lambda self: self.env["account.analytic.line"]._fields["cmc_directness"]._description_selection(self.env),
        string="Imputation",
    )

    reason = fields.Text(help="Why the cost was forced: asked by the forcing wizard.")
    forced_destination = fields.Boolean(
        copy=False, help="The center is the destination chosen for the undistributed share (FS-0106), not an inline edit.",
    )
    active = fields.Boolean(default=True)
    cancelled_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    cancelled_on = fields.Datetime(readonly=True, copy=False)

    # the history stays: a cancelled forcing does not block a new one
    _move_center_uniq = models.UniqueIndex("(move_line_id, center_id) WHERE active")

    # ---- closed periods (DL-007) ----------------------------------------

    @api.model
    def _cmc_period_keys(self, move_lines):
        """(company, version, effective month) of these journal items (DL-052)."""
        months = move_lines._cmc_reference_months()
        # why sudo: the guard protects the data of every user
        return [(ml.company_id.id, False, months[ml.id][0]) for ml in move_lines.sudo()]

    @api.model
    def _cmc_check_destinations(self, centers):
        # DL-053: same rule and message as the classification rule (FS-0106 §11); before the write, nothing is kept
        for center in centers:
            if center._cmc_is_summary_only():
                raise ValidationError(self.env._(
                    "Center %(center)s only sums its children and receives no cost: choose a child center.",
                    center=center.display_name,
                ))

    def _cmc_check_period(self, move_lines):
        self.env["cmc.control.period"]._cmc_check_open_many(self._cmc_period_keys(move_lines))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_period(self.env["account.move.line"].browse([vals["move_line_id"] for vals in vals_list]))
        self._cmc_check_destinations(self.env["account.analytic.account"].browse([v["center_id"] for v in vals_list if v.get("forced_destination")]))
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_check_period(self.move_line_id)
        if "center_id" in vals and self.filtered("forced_destination"):
            self._cmc_check_destinations(self.env["account.analytic.account"].browse(vals["center_id"]))
        return super().write(vals)

    def unlink(self):
        self._cmc_check_period(self.move_line_id)
        return super().unlink()

    def action_cancel(self):
        """Cancel the forcing: the cost goes back to the rules or to the queue, the forcing stays in the history."""
        self.write({"active": False, "cancelled_by_id": self.env.uid, "cancelled_on": fields.Datetime.now()})
        # why sudo: the Analyst who cancels has no right on the analytic lines of other users
        self.move_line_id.sudo()._cmc_rebuild_suite_lines()
        return True
