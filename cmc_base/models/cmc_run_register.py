from collections import defaultdict

from odoo import api, fields, models


class CmcRunRegister(models.Model):
    """One row per computed run (RF-BAS-029): number, method, period, state, input snapshot. Written by the
    engine only (sentinel), read by the controlling users."""

    _name = "cmc.run.register"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Run Register"
    _order = "date_from desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Number", readonly=True, copy=False, index=True)
    res_model = fields.Char(required=True, index=True)
    res_id = fields.Many2oneReference(model_field="res_model", required=True, index=True)
    run_display_name = fields.Char(string="Run")
    method = fields.Char(string="Method (technical)", help="Description of the run model, stored for grouping.")
    method_label = fields.Char(string="Method", compute="_compute_method_label")
    company_id = fields.Many2one("res.company", required=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    version_id = fields.Many2one("cmc.plan.version", string="Plan Version", ondelete="cascade", index=True)
    date_from = fields.Date()
    date_to = fields.Date()
    state = fields.Selection(
        selection=[("draft", "Draft"), ("done", "Computed"), ("confirmed", "Confirmed")], default="draft", required=True,
    )
    computed_by_id = fields.Many2one("res.users")
    computed_on = fields.Datetime()
    confirmed_by_id = fields.Many2one("res.users")
    confirmed_on = fields.Datetime()
    snapshot_ids = fields.One2many("cmc.run.snapshot", "register_id", string="Input Snapshot")
    # why the group: both add up the costs of every center, past the perimeter of the Responsible
    snapshot_total = fields.Monetary(
        compute="_compute_snapshot_total", store=True, currency_field="currency_id", groups="cmc_base.group_cmc_direction")
    input_delta = fields.Monetary(compute="_compute_input_delta", currency_field="currency_id", groups="cmc_base.group_cmc_direction")
    upstream_changed = fields.Boolean(compute="_compute_input_delta")
    measures_changed = fields.Boolean(compute="_compute_measures_changed")
    assumptions = fields.Text()
    reopen_note = fields.Char()
    upstream_register_ids = fields.Many2many("cmc.run.register", compute="_compute_upstream_register_ids")

    _run_uniq = models.UniqueIndex("(res_model, res_id)")

    def _compute_method_label(self):
        # why: `method` stores the run model's description in English (the register row is written in sudo);
        # the label shown is the model name in the reader's language, one query for the whole page
        names = {
            model.model: model.name
            for model in self.env["ir.model"].sudo().search([("model", "in", list(set(self.mapped("res_model"))))])
        }
        for register in self:
            register.method_label = names.get(register.res_model) or register.method

    @api.depends("snapshot_ids.amount")
    def _compute_snapshot_total(self):
        for register in self:
            register.snapshot_total = sum(register.snapshot_ids.mapped("amount"))

    def _cmc_runs(self):
        """{register id: its run (sudo: the figure is read-only and company-scoped)}"""
        return {
            register.id: self.env[register.res_model].sudo().browse(register.res_id)
            for register in self
            if register.res_model in self.env
        }

    @api.depends("res_model", "res_id", "state", "snapshot_total")
    def _compute_input_delta(self):
        runs = self._cmc_runs()
        for register in self:
            run = runs.get(register.id)
            run = run if run and run.exists() else False
            register.input_delta = run.cmc_input_delta if run else 0.0
            register.upstream_changed = run.cmc_upstream_changed if run else False

    @api.depends("res_model", "res_id", "state", "snapshot_ids.quantity")
    def _compute_measures_changed(self):
        self.measures_changed = False
        for model in set(self.mapped("res_model")) & set(self.env):
            registers = self.filtered(lambda register: register.res_model == model)
            runs = self.env[model].sudo().browse(registers.mapped("res_id")).exists()
            flagged = set(runs.filtered("cmc_measures_changed").ids)
            for register in registers:
                register.measures_changed = register.res_id in flagged

    @api.depends("res_model", "res_id")
    def _compute_upstream_register_ids(self):
        # one usage search and one register search for the whole batch
        usages = self.env["cmc.run.usage"].sudo().search_fetch(
            [("consumer_model", "in", self.mapped("res_model")), ("consumer_id", "in", self.mapped("res_id"))],
            ["consumer_model", "consumer_id", "origin_model", "origin_id"],
        )
        origins = defaultdict(set)
        for usage in usages:
            origins[(usage.consumer_model, usage.consumer_id)].add((usage.origin_model, usage.origin_id))
        rows = self.sudo().search_fetch(
            [("res_model", "in", usages.mapped("origin_model")), ("res_id", "in", usages.mapped("origin_id"))],
            ["res_model", "res_id"],
        )
        by_key = {(row.res_model, row.res_id): row for row in rows}
        for register in self:
            keys = origins.get((register.res_model, register.res_id), ())
            register.upstream_register_ids = self.browse([by_key[key].id for key in keys if key in by_key])

    # ---- buttons: they delegate to the run, with the user's own rights ------

    def _cmc_run(self):
        self.ensure_one()
        return self.env[self.res_model].browse(self.res_id)

    def action_open_run(self):
        return self._cmc_run().get_formview_action()

    def action_confirm(self):
        for register in self:
            register._cmc_run().action_cmc_confirm()
        return True

    def action_unconfirm(self):
        for register in self:
            register._cmc_run().action_cmc_unconfirm()
        return True


class CmcRunSnapshot(models.Model):
    """The cost the run read when it was computed, per cost center and element (RF-BAS-028)."""

    _name = "cmc.run.snapshot"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Run Input Snapshot"
    _order = "register_id, center_id, element_id"

    register_id = fields.Many2one("cmc.run.register", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="register_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", ondelete="cascade", index=True)
    element_id = fields.Many2one("cmc.cost.element", ondelete="set null")
    driver_id = fields.Many2one("cmc.cost.driver", ondelete="cascade", index="btree_not_null", help="Set on a measure row; a cost row has none.")
    quantity = fields.Float(digits="Product Unit", help="Quantity of the measure photographed (measure rows only).")
    amount = fields.Monetary(currency_field="currency_id")

