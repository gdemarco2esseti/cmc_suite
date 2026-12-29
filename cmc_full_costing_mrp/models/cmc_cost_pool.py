from collections import defaultdict

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain


class CmcCostPool(models.Model):
    _inherit = "cmc.cost.pool"

    workcenter_id = fields.Many2one(
        "mrp.workcenter", string="Work Center", check_company=True, ondelete="restrict", tracking=True,
        help="The rate of the pool can be proposed as the hourly cost of this work center.",
    )

    def _cmc_product_use(self, run):
        """The machine hours are booked by work order: the product is the one of the order."""
        self.ensure_one()
        if self.driver_id != self.env.ref("cmc_mrp.cmc_measure_machine_hours", raise_if_not_found=False):
            return super()._cmc_product_use(run)
        absorbed = self.env.ref("cmc_mrp.cmc_element_absorbed_processing", raise_if_not_found=False)
        # why sudo: engine, scoped by company, center and period
        rows = self.env["account.analytic.line"].sudo()._read_group(
            Domain([
                ("cmc_workorder_id", "!=", False), ("cmc_cost_element_id", "=", absorbed.id if absorbed else 0), ("account_id", "=", self.center_id.id),
                ("company_id", "=", run.company_id.id), ("date", ">=", run.date_from), ("date", "<=", run.date_to),
            ]), ["cmc_workorder_id"], ["unit_amount:sum"],
        )
        use = defaultdict(float)
        for workorder, hours in rows:
            use[workorder.product_id.id] += hours
        return dict(use)

    def _cmc_standard_use(self, products):
        """What is typed on the pool, else the hours of the routing on the work centers of the center."""
        use = super()._cmc_standard_use(products)
        # why sudo: engine; an analyst has no right on the bills of materials
        boms = self.env["mrp.bom"].sudo()._bom_find(products.sudo(), company_id=self.company_id.id, bom_type="normal")
        for product, bom in boms.items():
            if product.id in use:
                continue
            operations = bom.operation_ids.filtered(
                lambda operation, product=product: operation.workcenter_id.cmc_center_id == self.center_id and not operation._skip_operation_line(product))
            quantity = bom.product_uom_id._compute_quantity(bom.product_qty, product.uom_id) or 1.0
            minutes = sum(operations.with_context(product=product, quantity=bom.product_qty, unit=bom.product_uom_id).mapped("time_total"))
            if minutes:
                use[product.id] = minutes / 60 / quantity
        return use

    def action_propose_hourly_cost(self):
        self.ensure_one()
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves the hourly cost of a work center."))
        row = self.env["cmc.costing.capacity"].search([("pool_id", "=", self.id), ("company_id", "=", self.company_id.id)], order="date_to desc, id desc", limit=1)
        if not self.workcenter_id or not row:
            raise UserError(self.env._("Indicate the work center of the pool and compute a costing run: the proposal starts from the last rate."))
        # why sudo: the figures come from the last computed rate only, nobody types them
        proposal = self.env["cmc.workcenter.rate"].sudo().create({
            "pool_id": self.id, "workcenter_id": self.workcenter_id.id, "capacity_id": row.id,
            # why sudo: a controller may have no right on manufacturing
            "current_cost": self.workcenter_id.sudo().costs_hour, "proposed_cost": round(row.coefficient, 2),
        })
        return {"type": "ir.actions.act_window", "res_model": proposal._name, "res_id": proposal.id, "view_mode": "form", "name": self.env._("Hourly Cost Proposal")}
