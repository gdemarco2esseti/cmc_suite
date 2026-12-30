from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from .cmc_abc_extend import LEVELS


class CmcAbcActivityCost(models.Model):
    _name = "cmc.abc.activity.cost"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Activity Cost (stage results)"
    _order = "process_id, activity_id"
    _rec_name = "activity_id"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    activity_id = fields.Many2one("cmc.abc.activity", required=True, index=True)
    # snapshots: the dictionary can change after the run
    process_id = fields.Many2one("cmc.abc.activity", string="Process", index=True)
    cost_level = fields.Selection(LEVELS)
    center_id = fields.Many2one("account.analytic.account", string="Center", index=True)
    macro_id = fields.Many2one("cmc.abc.macro", string="Macro-activity", index=True)
    center_share = fields.Float(string="Share of the Center (%)", digits=(16, 4), aggregator=None)
    materiality_warning = fields.Char()
    driver_id = fields.Many2one("cmc.cost.driver")
    driver_type = fields.Selection(
        [("transaction", "Transaction"), ("duration", "Duration"), ("intensity", "Intensity")]
    )
    resource_cost = fields.Monetary(help="Stage 1: resources and tags.")
    received_cost = fields.Monetary(help="Cost reassigned by other activities.")
    total_cost = fields.Monetary()
    fixed_cost = fields.Monetary()
    variable_cost = fields.Monetary()
    used_qty = fields.Float(aggregator=None)
    # the unit of used_qty and of the rates is decided once, by the engine (table of the cases in DL-535)
    in_minutes = fields.Boolean(help="The used quantity is in minutes and the rate is per minute; otherwise both are in units of the activity driver.")
    driver_unit_qty = fields.Float(
        string="Used Quantity in Driver Units", aggregator=None,
        help="For an activity in minutes only: the same quantity in units of its driver. Empty when minutes cannot be told in that unit.")
    driver_unit_assumed = fields.Boolean(
        help="One unit is one document, not one unit of the driver: the driver has no quantities in the period, or some documents have no cost "
             "object. Not compared with other runs.")
    practical_capacity = fields.Float(aggregator=None)
    rate = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    fixed_rate = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    variable_rate = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    charged_cost = fields.Monetary(help="Rate x used quantity: what the consumers are charged.")
    unused_cost = fields.Monetary(help="Unused practical capacity x fixed rate: reported, never charged.")
    period = fields.Date(related="run_id.date_from", store=True, string="Period")
    responsibility_id = fields.Many2one("cmc.responsibility.center", string="Owner of the Unused Capacity", index=True)
    supplied_cost = fields.Monetary(help="Reference spending: the budget of the capacity sheet, or the actual cost.")
    unused_planned_cost = fields.Monetary(string="Unused, Planned")
    unused_unplanned_cost = fields.Monetary(string="Unused, Unplanned")
    spending_variance = fields.Monetary(help="Reference spending minus actual cost: positive is favourable.")
    volume_variance = fields.Monetary(help="Charged minus reference spending, rate not at practical capacity: positive is favourable.")
    utilization_rate = fields.Float(string="Usage (%)", digits=(16, 4), aggregator=None)
    rate_note = fields.Char(related="run_id.rate_note")
    # the figures of the reports: units of the driver, minutes only when they have none
    shown_qty = fields.Float(string="Quantity", compute="_compute_shown", aggregator=None)
    shown_rate = fields.Float(string="Unit Rate", compute="_compute_shown", digits=(16, 4), aggregator=None)
    shown_unit = fields.Char(string="Unit", compute="_compute_shown")
    # snapshots of the activity attributes, frozen at compute (AD-106 inv.3)
    va_class_value_id = fields.Many2one("cmc.attribute.value", string="Value-Added Class", index=True)
    coq_value_id = fields.Many2one("cmc.attribute.value", string="Cost of Quality", index=True)
    efficiency_value_id = fields.Many2one("cmc.attribute.value", string="Efficiency")
    pareto_rank = fields.Integer(help="1 = costliest activity of the run (stage-1 cost).", aggregator=None)
    cost_share = fields.Float(digits=(16, 4), help="% of the total activity cost.", aggregator=None)
    cumulative_share = fields.Float(digits=(16, 4), help="% of the total activity cost up to this rank.", aggregator=None)
    pareto_class = fields.Selection([("A", "A (up to 80%)"), ("B", "B (up to 95%)"), ("C", "C")])

    @api.depends("in_minutes", "driver_unit_qty", "driver_unit_assumed", "used_qty", "rate", "driver_id")
    @api.depends_context("lang")
    def _compute_shown(self):
        for row in self:
            driver = row.driver_id
            row.shown_qty = row._cmc_driver_qty() or row.used_qty
            row.shown_rate = row._cmc_unit_cost()
            if row.in_minutes and not row.driver_unit_qty:
                row.shown_unit = self.env._("min")
            elif row.in_minutes and (row.driver_unit_assumed or not driver):
                row.shown_unit = self.env._("documents")
            else:
                row.shown_unit = driver.uom_id.name or driver.name

    def _cmc_driver_qty(self):
        """The used quantity in units of the activity driver; 0 for minutes that have no driver unit."""
        return self.driver_unit_qty if self.in_minutes else self.used_qty

    def _cmc_unit_cost(self):
        """Cost of one unit of the activity driver; of one minute when minutes have no driver unit."""
        quantity = self._cmc_driver_qty()
        return self.rate * self.used_qty / quantity if quantity else self.rate

    def _cmc_comparable_qty(self, other):
        """The used quantities of the activity in two runs, in one unit: driver units when only one of them is in minutes.
        None when those minutes have no sure driver unit: the two runs cannot be compared, which is not a quantity of 0."""
        if self and other and self.in_minutes != other.in_minutes:
            if any(row.used_qty and (row.driver_unit_assumed or not row._cmc_driver_qty()) for row in (self, other)):
                return None
            return self._cmc_driver_qty(), other._cmc_driver_qty()
        return self.used_qty, other.used_qty


class CmcAbcFlow(models.Model):
    _name = "cmc.abc.flow"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Cost Flow (drill-back)"
    _order = "run_id, id"
    _check_company_auto = True

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    stage = fields.Selection(
        [
            ("resource", "Resource to activity"),
            ("tag", "Activity tag to activity"),
            ("trace", "Direct trace to object"),
            ("activity", "Activity to activity"),
            ("object", "To object"),
            ("unused", "Unused capacity"),
            ("sustaining", "Business-sustaining"),
            ("unallocated", "Unallocated"),
            ("peak", "Peak capacity held"),
            ("spending_variance", "Spending variance"),
            ("volume_variance", "Volume variance"),
        ],
        required=True, index=True,
    )
    center_id = fields.Many2one("account.analytic.account", string="Center", index=True, help="Center the cost came from.")
    source_resource_id = fields.Many2one("cmc.abc.resource")
    cost_element_id = fields.Many2one("cmc.cost.element")
    source_activity_id = fields.Many2one("cmc.abc.activity", index=True)
    source_object_id = fields.Many2one("cmc.cost.object")
    target_activity_id = fields.Many2one("cmc.abc.activity", index=True)
    target_object_id = fields.Many2one("cmc.cost.object", index=True)
    driver_qty = fields.Float(aggregator=None)
    rate = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    amount = fields.Monetary()
    fixed_amount = fields.Monetary()
    variable_amount = fields.Monetary()

    def action_cmc_open_entries(self):
        """The analytic lines of the resource (or of the activity tag) of this flow, in the period of the run."""
        self.ensure_one()
        self.check_access("read")
        if self.stage not in ("resource", "tag") or not self.center_id:
            raise UserError(self.env._("Only a cost coming from a resource or from an activity tag has analytic entries."))
        run = self.run_id
        Line = self.env["account.analytic.line"]
        column = self.center_id.sudo().plan_id._column_name()
        domain = (Domain(Line._cmc_cost_base_domain()) & Domain("company_id", "in", [False, run.company_id.id])
                  & Domain(column, "=", self.center_id.id) & Domain("cmc_cost_element_id", "=", self.cost_element_id.id))
        if self.stage == "tag":
            domain &= Domain("cmc_activity_id", "!=", False)
        else:
            domain &= Domain("cmc_activity_id", "=", False) & ~Domain([("cmc_directness", "=", "direct"), ("cmc_cost_object_id", "!=", False)])
        if run.date_from:
            domain &= Domain("date", ">=", fields.Date.to_string(run.date_from))
        if run.date_to:
            domain &= Domain("date", "<=", fields.Date.to_string(run.date_to))
        return {
            "type": "ir.actions.act_window", "name": self.env._("Analytic Entries"), "res_model": "account.analytic.line",
            "view_mode": "list", "domain": list(domain), "context": {"create": False, "edit": False},
            # the default list of the analytic lines is the timesheet one: no amount there
            "views": [(self.env.ref("cmc_base.view_cmc_cost_entry_list").id, "list")],
        }


class CmcAbcRun(models.Model):
    _name = "cmc.abc.run"
    _inherit = ["cmc.abc.run", "cmc.reference.run.mixin"]

    @api.model
    def _cmc_reference_domain(self):
        return ["|", ("total_resource_cost", "!=", 0), ("total_traced_cost", "!=", 0)]


class CmcAbcResult(models.Model):
    _inherit = "cmc.abc.result"

    def action_cmc_bill_of_activities(self):
        self.ensure_one()
        self.check_access("read")
        return {
            "type": "ir.actions.act_window", "name": self.env._("Bill of Activities"), "res_model": "cmc.abc.bill.line",
            "view_mode": "list,pivot,form",
            "domain": [("run_id", "=", self.run_id.id), ("cost_object_id", "=", self.cost_object_id.id)],
        }


class CmcAbcBillLine(models.Model):
    _name = "cmc.abc.bill.line"
    _inherit = ["cmc.run.result.mixin"]
    _description = "ABC Bill of Activities"
    _order = "cost_object_id, activity_id, cost_element_id, id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    cost_object_id = fields.Many2one("cmc.cost.object", required=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", index=True)
    cost_element_id = fields.Many2one("cmc.cost.element", help="Direct costs only.")
    cost_level = fields.Selection(LEVELS)
    driver_qty = fields.Float(string="Driver Quantity", aggregator=None)
    rate = fields.Float(min_display_digits=2, digits=(16, 6), aggregator=None)
    amount = fields.Monetary()

    def action_cmc_open_pool(self):
        self.ensure_one()
        self.check_access("read")
        pool = self.run_id.activity_cost_ids.filtered(lambda row: row.activity_id == self.activity_id)
        if not pool:
            raise UserError(self.env._("A direct cost has no activity pool."))
        # form first: the web client opens the first view of the list, whatever res_id says
        return {"type": "ir.actions.act_window", "res_model": pool._name, "res_id": pool.id, "view_mode": "form"}
