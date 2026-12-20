from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero, float_round

from odoo.addons.cmc_base.models.cmc_utils import qty_rounding, spread


class CmcJointRun(models.Model):
    _name = "cmc.joint.run"
    _inherit = ["cmc.run.mixin"]
    _description = "Joint Cost Allocation Run"
    _check_company_auto = True

    name = fields.Char(required=True, default=lambda self: self.env._("Joint Run"))
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, index=True,
        required=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    joint_cost = fields.Monetary(
        string="Joint Cost", help="Common cost incurred up to the split-off "
        "point, to be allocated across the joint products.",
    )
    method = fields.Selection(
        selection=[
            ("physical", "Physical Units"),
            ("sales_value", "Sales Value at Split-off"),
            ("nrv", "Net Realizable Value"),
            ("constant_gm", "Constant Gross Margin"),
        ],
        required=True, default="physical",
    )
    date_from = fields.Date()
    date_to = fields.Date()
    line_ids = fields.One2many("cmc.joint.line", "run_id")
    result_ids = fields.One2many("cmc.joint.result", "run_id")

    _cmc_input_fields = (
        "company_id", "joint_cost", "method", "date_from", "date_to", "line_ids",
    )
    _cmc_result_fields = ("result_ids",)

    _dates_ok = models.Constraint(
        "CHECK(date_from IS NULL OR date_to IS NULL OR date_to >= date_from)",
        "End date must be on/after start date.",
    )
    _joint_cost_non_negative = models.Constraint(
        "CHECK(joint_cost >= 0)",
        "The joint cost pool cannot be negative.",
    )

    def _cmc_compute(self):
        """By-products are recognised at their NRV, which reduces the joint cost
        pool (a negative NRV is a disposal cost that increases it, M77); the net
        pool is then allocated to the main joint products by the chosen method,
        conserved to the cent."""
        self.ensure_one()
        rounding = self.company_id.currency_id.rounding
        mains = self.line_ids.filtered(lambda l: not l.is_byproduct)
        byproducts = self.line_ids.filtered(lambda l: l.is_byproduct)
        # M77: unclamped, so that a negative NRV loads the pool of the main products and
        # the by-product row carries it: the sum of the allocated costs stays the joint cost
        byproduct_nrv = {
            line: line.quantity * line.unit_sales_value - line.separable_cost
            for line in byproducts
        }
        net_joint = self.joint_cost - sum(byproduct_nrv.values())
        if float_compare(net_joint, 0.0, precision_rounding=rounding) < 0:
            raise UserError(self.env._(
                "By-product NRV (%(nrv)s) exceeds the joint cost pool (%(pool)s); "
                "the excess is a gain, not a negative cost on the main products.",
                nrv=sum(byproduct_nrv.values()), pool=self.joint_cost,
            ))
        if not mains and not float_is_zero(net_joint, precision_rounding=rounding):
            raise UserError(self.env._(
                "Add at least one main (non by-product) product to absorb the "
                "joint cost."
            ))

        alloc = self._allocate(net_joint, mains, rounding)

        vals = []
        for line in mains:
            vals.append(self._result_vals(line, alloc.get(line, 0.0), rounding, False))
        for line in byproducts:
            vals.append(self._result_vals(
                line, byproduct_nrv[line], rounding, True))
        # why sudo: the results are the engine's; the CMC user has read access only (M74)
        self.env["cmc.joint.result"].sudo().create(vals)

    def _allocate(self, net_joint, mains, rounding):
        """Return {line: allocated_joint_cost}, summing exactly to net_joint."""
        method = self.method
        if method == "constant_gm":
            return self._allocate_constant_gm(net_joint, mains, rounding)
        weights = self._weights(mains)
        # why: the physical base is a quantity, not an amount, so it is tested
        # against the quantity precision
        base_rounding = qty_rounding(self.env) if method == "physical" else rounding
        base = sum(weights.values())
        if float_compare(base, 0.0, precision_rounding=base_rounding) <= 0:
            if float_is_zero(net_joint, precision_rounding=rounding):
                return {}
            # why: name the line column the user must fill, as labelled on screen
            Line = self.env["cmc.joint.line"]
            columns = {"physical": ("quantity",), "sales_value": ("quantity", "unit_sales_value")}.get(
                method, ("quantity", "unit_sales_value", "separable_cost"))
            raise UserError(self.env._(
                "No positive allocation base for the '%(method)s' method: the joint cost "
                "cannot be split. Fill %(columns)s on the main (non by-product) lines.",
                method=dict(self._fields["method"]._description_selection(self.env))[method],
                columns=", ".join(f"'{Line._fields[name]._description_string(self.env)}'" for name in columns),
            ))
        return spread(net_joint, weights, rounding)

    def _weights(self, mains):
        """{line: allocation weight} of the main products for the run method
        (physical, sales value or NRV)."""
        if self.method == "physical":
            return {line: line.quantity for line in mains}
        if self.method == "sales_value":
            return {line: line.quantity * line.unit_sales_value for line in mains}
        # nrv: clamp per-line NRV at 0 (consistent with by-product NRV)
        return {
            line: max(line.quantity * line.unit_sales_value - line.separable_cost, 0.0)
            for line in mains
        }

    def _allocate_constant_gm(self, net_joint, mains, rounding):
        """Each product keeps the same gross-margin %; the joint cost assigned is
        sales*(1-gm) - separable. Sums to net_joint analytically; the rounding
        residual is placed on the largest-sales product."""
        total_sales = sum(line.quantity * line.unit_sales_value for line in mains)
        if float_compare(total_sales, 0.0, precision_rounding=rounding) <= 0:
            if float_is_zero(net_joint, precision_rounding=rounding):
                return {}
            raise UserError(self.env._(
                "Constant-margin allocation needs a positive total sales value."
            ))
        total_sep = sum(line.separable_cost for line in mains)
        total_cost = net_joint + total_sep
        gm = (total_sales - total_cost) / total_sales
        rounded = {}
        for line in mains:
            sales = line.quantity * line.unit_sales_value
            rounded[line] = float_round(
                sales * (1 - gm) - line.separable_cost, precision_rounding=rounding
            )
        # why: gm is unbounded below; a product whose separable cost is large
        # relative to its sales value would absorb a NEGATIVE share of the pool,
        # which is not a cost allocation at all.
        offenders = [
            line.product_id.display_name for line in mains
            if float_compare(rounded[line], 0.0, precision_rounding=rounding) < 0
        ]
        if offenders:
            raise UserError(self.env._(
                "Constant-margin allocation would assign a negative joint cost to "
                "%(products)s: its separable cost is too high against its sales value "
                "net of the average margin (joint pool %(pool)s, total separable cost "
                "%(separable)s, total sales value %(sales)s). Use the Net Realizable "
                "Value or Sales Value at Split-off method instead.",
                products=", ".join(offenders),
                pool=net_joint, separable=total_sep, sales=total_sales,
            ))
        residual = float_round(
            net_joint - sum(rounded.values()), precision_rounding=rounding
        )
        if mains and not float_is_zero(residual, precision_rounding=rounding):
            # why: product_id as tie-break keeps the placement stable instead of
            # letting it depend on the order the lines happen to be created in.
            top = max(
                mains,
                key=lambda l: (l.quantity * l.unit_sales_value, l.product_id.id),
            )
            rounded[top] = float_round(
                rounded[top] + residual, precision_rounding=rounding
            )
        return rounded

    def _result_vals(self, line, allocated, rounding, is_byproduct):
        total = float_round(allocated + line.separable_cost, precision_rounding=rounding)
        # quantity > 0 is guaranteed by the _qty_positive CHECK on cmc.joint.line
        return {
            "run_id": self.id,
            "product_id": line.product_id.id,
            "allocated_joint_cost": float_round(allocated, precision_rounding=rounding),
            "separable_cost": line.separable_cost,
            "total_cost": total,
            "unit_cost": total / line.quantity,
            "is_byproduct": is_byproduct,
        }


class CmcJointLine(models.Model):
    _name = "cmc.joint.line"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Joint Product Input Line"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.joint.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    product_id = fields.Many2one(
        "product.product", required=True, index=True, check_company=True
    )
    quantity = fields.Float(required=True, default=1.0)
    unit_sales_value = fields.Monetary(
        string="Unit Sales Value",
        help="Selling price per unit (at split-off for the sales-value method, "
        "final price for NRV / constant-margin).",
    )
    separable_cost = fields.Monetary(
        string="Separable Cost",
        help="Cost to process this product beyond the split-off point.",
    )
    is_byproduct = fields.Boolean(
        string="By-product",
        help="By-products are valued at NRV and netted off the joint cost pool "
        "instead of receiving an allocation.",
    )

    _uniq = models.Constraint(
        "UNIQUE(run_id, product_id)",
        "One line per product in a joint run.",
    )
    _qty_positive = models.Constraint(
        "CHECK(quantity > 0)",
        "Quantity must be greater than zero.",
    )
    _sales_value_non_negative = models.Constraint(
        "CHECK(unit_sales_value >= 0)",
        "The unit sales value cannot be negative.",
    )
    _separable_cost_non_negative = models.Constraint(
        "CHECK(separable_cost >= 0)",
        "The separable cost cannot be negative.",
    )


class CmcJointResult(models.Model):
    _name = "cmc.joint.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Joint Cost Result"
    _order = "is_byproduct, product_id"

    run_id = fields.Many2one(
        "cmc.joint.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, index=True)
    allocated_joint_cost = fields.Monetary()
    separable_cost = fields.Monetary()
    total_cost = fields.Monetary()
    # why: a unit cost is a rate, not an amount; the currency's 2 decimals would
    # collapse small unit costs (a 4200 pool over 1M units) to zero.
    unit_cost = fields.Float(digits="Product Price")
    is_byproduct = fields.Boolean()
