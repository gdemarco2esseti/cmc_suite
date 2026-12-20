from odoo import api, fields, models


class CmcManualClassification(models.Model):
    _name = "cmc.manual.classification"
    _description = "CMC Manual Classification"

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
        "account.analytic.account", required=True, ondelete="cascade"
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

    _move_center_uniq = models.UniqueIndex("(move_line_id, center_id)")

    # ---- closed periods (DL-007) ----------------------------------------

    @api.model
    def _cmc_period_keys(self, move_lines):
        """(company, version, date) of the analytic lines these journal items fed (the first open month when
        they were moved there), the journal item's own date when it has none."""
        # why sudo: the date of a line is read to protect the data of every user
        dated = {}
        for line in self.env["account.analytic.line"].sudo().search_fetch(
            [("move_line_id", "in", move_lines.ids)], ["move_line_id", "date", "company_id"]
        ):
            dated[line.move_line_id.id] = (line.company_id.id, False, line.date)
        return [dated.get(ml.id, (ml.company_id.id, False, ml.date)) for ml in move_lines.sudo()]

    def _cmc_check_period(self, move_lines):
        self.env["cmc.control.period"]._cmc_check_open_many(self._cmc_period_keys(move_lines))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_period(self.env["account.move.line"].browse([vals["move_line_id"] for vals in vals_list]))
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_check_period(self.move_line_id)
        return super().write(vals)

    def unlink(self):
        self._cmc_check_period(self.move_line_id)
        return super().unlink()
