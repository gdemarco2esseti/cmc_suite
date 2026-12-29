from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from .cmc_cost_pool import CAPACITY_LEVELS, LEVELS

PRECISE = (16, 6)


class CmcPricePolicy(models.Model):
    """FS-0211: cost-plus prices from the cost sheets, always with the volume and the capacity they hold for."""

    _name = "cmc.price.policy"
    _inherit = ["mail.thread"]
    _description = "Cost-plus Policy"
    _order = "name, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    product_ids = fields.Many2many("product.product", string="Products", check_company=True)
    categ_ids = fields.Many2many("product.category", string="Product Lines")
    level = fields.Selection([level for level in LEVELS if level[0] in ("industrial", "commercial", "full")], string="Cost Level", required=True, default="full", tracking=True)
    markup_percent = fields.Float(string="Mark-up %", required=True, tracking=True)
    reference_capacity = fields.Selection(CAPACITY_LEVELS, string="Required Capacity", required=True, default="practical", tracking=True)
    costing_run_id = fields.Many2one(
        "cmc.costing.run", string="Cost Sheets Of", check_company=True, ondelete="restrict", domain="[('state', '=', 'done')]", help="Empty: the last confirmed run of each product.",
    )
    line_ids = fields.One2many("cmc.price.policy.line", "policy_id", string="Prices", readonly=True, copy=False)

    _markup_positive = models.Constraint("CHECK(markup_percent > -100)", "The mark-up must leave a price above zero.")

    @api.constrains("product_ids", "categ_ids")
    def _check_scope(self):
        if self.filtered(lambda policy: not policy.product_ids and not policy.categ_ids):
            raise UserError(self.env._("Indicate the products or the product lines of the policy."))

    def _cmc_sheets(self):
        self.ensure_one()
        scope = Domain("product_id", "in", self.product_ids.ids) | Domain("product_id.categ_id", "child_of", self.categ_ids.ids)
        if self.costing_run_id:
            return self.env["cmc.costing.result"].search(scope & Domain([("run_id", "=", self.costing_run_id.id), ("unit_full", ">", 0)]))
        return self.env["cmc.costing.result"]._cmc_confirmed_sheets(self.company_id, scope)

    def action_compute_prices(self):
        self.ensure_one()
        if not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only an analyst computes the prices of a policy."))
        self.check_access("read")
        sheets = self._cmc_sheets()
        if not sheets:
            raise UserError(self.env._("No product of the policy %s has a confirmed cost sheet: compute and confirm the full costing.", self.name))
        currency, field, factor = self.company_id.currency_id, "unit_%s" % self.level, 1 + self.markup_percent / 100
        practical, vals_list = {}, []
        for sheet in sheets:
            run, price = sheet.run_id, currency.round(sheet[field] * factor)
            # why sudo: the capacity the figures hold for, whatever centers the user follows
            levels = set(run.sudo().capacity_ids.mapped("reference_level"))
            vals = {
                "policy_id": self.id, "product_id": sheet.product_id.id, "result_id": sheet.id, "unit_cost": sheet[field], "price": price, "sale_price": sheet.sale_price,
                "volume_note": self.env._("Reference volume %(volume)g units, %(capacity)s", volume=sheet.produced_qty, capacity=run._cmc_capacity_text()),
            }
            if "actual" in levels and self.reference_capacity != "actual" and run.base == "pools":
                if run not in practical:
                    practical[run] = run._cmc_sheet_solve(run.base, reference=self.reference_capacity)["sheets"]
                other = practical[run].get(sheet.product_id.id)
                vals["reference_price"] = currency.round(other["unit"][self.level] * factor) if other else 0.0
                vals["warning"] = self.env._(
                    "The cost includes the unused capacity: with falling volumes the price would rise (spiral). Use the practical capacity.")
            elif levels - {self.reference_capacity}:
                vals["warning"] = self.env._("The cost sheet uses the %s, not the capacity the policy asks for.", run._cmc_capacity_text())
            vals_list.append(vals)
        # why sudo: the prices are written by the computation only, an analyst reads them
        lines = self.env["cmc.price.policy.line"].sudo()
        lines.search([("policy_id", "=", self.id)]).unlink()
        lines.create(vals_list)
        self.invalidate_recordset(["line_ids"])
        return True


class CmcPricePolicyLine(models.Model):
    _name = "cmc.price.policy.line"
    _description = "Cost-plus Price"
    _rec_name = "product_id"
    _order = "policy_id, product_id"

    policy_id = fields.Many2one("cmc.price.policy", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="policy_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, ondelete="cascade")
    result_id = fields.Many2one("cmc.costing.result", string="Cost Sheet", ondelete="cascade")
    unit_cost = fields.Float(digits=PRECISE)
    price = fields.Monetary(string="Suggested Price")
    sale_price = fields.Float(string="Average Price Sold", digits=PRECISE)
    reference_price = fields.Monetary(string="On the Required Capacity")
    volume_note = fields.Char(string="Reference Volume")
    warning = fields.Char()


class CmcCostingResult(models.Model):
    _inherit = "cmc.costing.result"

    @api.model
    def _cmc_confirmed_sheets(self, company, domain):
        """The last confirmed sheet of each product."""
        sheets = self.search(
            Domain(domain) & Domain([("company_id", "=", company.id), ("run_id.cmc_confirmed", "=", True), ("sheet_line_ids", "!=", False), ("unit_full", ">", 0)]),
            order="date_to desc, id desc",
        )
        return self.union(*(rows[:1] for rows in sheets.grouped("product_id").values()))


class CmcOfferCheck(models.Model):
    """FS-0211: the price of an offer against the levels of the last confirmed cost sheet, and the free capacity it needs."""

    _name = "cmc.offer.check"
    _description = "Offer Check"
    _order = "id desc"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, check_company=True, ondelete="restrict", index=True)
    quantity = fields.Float(digits="Product Unit", required=True)
    price = fields.Float(string="Unit Price", digits=PRECISE, required=True, help="Net of taxes and discounts, in the currency of the company.")
    result_id = fields.Many2one("cmc.costing.result", string="Cost Sheet", readonly=True, copy=False, ondelete="set null")
    volume_note = fields.Char(related="result_id.volume_note")
    level_ids = fields.One2many("cmc.offer.check.level", "check_id", string="Cost Levels", readonly=True, copy=False)
    capacity_ids = fields.One2many("cmc.offer.check.capacity", "check_id", string="Capacity", readonly=True, copy=False)
    contribution = fields.Monetary(string="Contribution Margin", readonly=True, copy=False)
    outcome = fields.Selection([("green", "Green"), ("yellow", "Yellow"), ("red", "Red")], readonly=True, copy=False)
    message = fields.Text(readonly=True, copy=False)
    outcome_message = fields.Text(readonly=True, copy=False, help="The message without any figure of cost, for who sees the outcome only.")

    _quantity_positive = models.Constraint("CHECK(quantity > 0)", "The quantity of the offer must be greater than zero.")
    _price_positive = models.Constraint("CHECK(price >= 0)", "The price of the offer cannot be negative.")

    @api.depends("product_id", "quantity", "price")
    def _compute_display_name(self):
        for check in self:
            check.display_name = "%s x %g @ %g" % (check.product_id.display_name or "", check.quantity, check.price)

    @api.model
    def _cmc_engine_fields(self):
        """What the check writes: refused to every user, an analyst included."""
        return set(self._cmc_empty_outcome())

    def _cmc_refuse_engine_fields(self, names):
        if not self.env.su and self._cmc_engine_fields() & set(names):
            raise AccessError(self.env._("The outcome of an offer check is written by the check only."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_refuse_engine_fields({
            *(name for vals in vals_list for name in vals), *(key.removeprefix("default_") for key in self.env.context if key.startswith("default_"))})
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_refuse_engine_fields(vals)
        result = super().write(vals)
        if {"product_id", "quantity", "price", "company_id"} & vals.keys():
            # an outcome holds for the figures it was read on
            self._cmc_store_outcome(self._cmc_empty_outcome())
        return result

    def _cmc_store_outcome(self, vals):
        # why sudo: the outcome is read only for every user, see _cmc_refuse_engine_fields
        return super(CmcOfferCheck, self.sudo()).write(vals)

    @staticmethod
    def _cmc_empty_outcome():
        return {
            "result_id": False, "level_ids": [(5, 0, 0)], "capacity_ids": [(5, 0, 0)], "contribution": 0.0, "outcome": False, "message": False, "outcome_message": False,
        }

    def _cmc_together(self):
        """The checks whose quantities use the same free capacity (the lines of one quotation)."""
        return self

    def action_check(self):
        self.check_access("write")
        sheets = {}
        for check in self:
            # why sudo: the sheet and the capacity of the company, whatever centers the user follows
            sheet = self.env["cmc.costing.result"].sudo()._cmc_confirmed_sheets(check.company_id, [("product_id", "=", check.product_id.id)])
            if not sheet:
                raise UserError(self.env._("%s has no confirmed cost sheet: compute the full costing.", check.product_id.display_name))
            sheets[check] = sheet
        self._cmc_store_outcome(self._cmc_empty_outcome())
        for check, sheet in sheets.items():
            check._cmc_store_outcome({"result_id": sheet.id})
        for check in self:
            check._cmc_store_outcome(check._cmc_outcome())
        return True

    def _cmc_outcome(self):
        self.ensure_one()
        currency, sheet = self.currency_id, self.result_id.sudo()  # why sudo: see action_check
        names = dict(self.env["cmc.offer.check.level"]._fields["level"]._description_selection(self.env))
        levels = [(0, 0, {
            "level": level, "unit_cost": sheet["unit_%s" % level], "difference": self.price - sheet["unit_%s" % level],
            "total": currency.round((self.price - sheet["unit_%s" % level]) * self.quantity),
        }) for level in names]
        gap = {vals["level"]: vals["difference"] for _command, _id, vals in levels}
        contribution = currency.round(gap["variable"] * self.quantity)
        outcome = "green" if gap["full"] >= -1e-6 else "yellow" if gap["variable"] >= -1e-6 else "red"
        capacity = self._cmc_capacity_rows()
        short = [vals["name"] for vals in capacity if vals["missing"] > 1e-6]
        reasons = []
        if outcome == "yellow":
            reasons.append(self.env._("the price does not cover the full cost"))
        if short:
            reasons.append(self.env._("%s has not enough free capacity", ", ".join(short)))
        message = self.env._("Assess it with the relevant costs (special order): %s.", self.env._("; ").join(reasons)) if reasons else self.env._("The price covers the full cost.")
        public = message
        if outcome == "red":
            loss = self.env._(
                "The price does not even cover the variable costs: the order reduces the result by %(amount)s %(currency)s.",
                amount="%.2f" % -contribution, currency=currency.symbol)
            public = self.env._("The price does not even cover the variable costs: the order reduces the result.")
            message, public = ("\n".join([text, message] if reasons else [text]) for text in (loss, public))
        return {
            "level_ids": levels, "capacity_ids": [(0, 0, vals) for vals in capacity], "contribution": contribution, "outcome": outcome, "message": message,
            "outcome_message": public,
        }

    def _cmc_capacity_rows(self):
        """One row per center and base: hours the order asks for against the practical capacity still free."""
        run = self.result_id.sudo().run_id  # why sudo: see action_check
        needs = {}
        for check in self._cmc_together():
            lines = check.result_id.sudo().sheet_line_ids.filtered(lambda line: line.kind == "center" and line.pool_id.base_type == "quantity")
            for key, rows in lines.grouped(lambda line: (line.center_id, line.driver_id)).items():
                # two pools of a center on one base ask for the same hours
                needs[key] = needs.get(key, 0.0) + rows[0].base_quantity * check.quantity
        own = {(line.center_id, line.driver_id) for line in self.result_id.sudo().sheet_line_ids}
        result = []
        for (center, driver), required in needs.items():
            row = run.capacity_ids.filtered(lambda row: row.center_id == center and row.driver_id == driver)[:1]
            if not row or (center, driver) not in own:
                continue
            practical = row.capacity_practical if row.reference_level == "practical" else row.pool_id._cmc_reference_capacity(run, "practical")
            free = max(practical - row.capacity_used, 0.0)
            result.append({"name": center.display_name, "center_id": center.id, "driver_id": driver.id, "required": required, "practical": practical, "free": free, "missing": max(required - free, 0.0)})
        return result


class CmcOfferCheckLevel(models.Model):
    _name = "cmc.offer.check.level"
    _description = "Offer Check: Cost Level"
    _order = "check_id, id"

    check_id = fields.Many2one("cmc.offer.check", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="check_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="check_id.currency_id")
    level = fields.Selection([
        ("variable", "Variable industrial cost"), ("industrial", "Industrial cost"), ("full", "Full cost"), ("economic", "Economic-technical cost")], required=True)
    unit_cost = fields.Float(digits=PRECISE)
    difference = fields.Float(string="Price - Cost", digits=PRECISE)
    total = fields.Monetary(string="Whole Order")


class CmcOfferCheckCapacity(models.Model):
    _name = "cmc.offer.check.capacity"
    _description = "Offer Check: Capacity"
    _order = "check_id, id"

    check_id = fields.Many2one("cmc.offer.check", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="check_id.company_id", store=True, index=True)
    name = fields.Char(string="Center Name", required=True)
    center_id = fields.Many2one("account.analytic.account", string="Center", ondelete="cascade")
    driver_id = fields.Many2one("cmc.cost.driver", string="Base", ondelete="cascade")
    required = fields.Float()
    practical = fields.Float(string="Practical Capacity")
    free = fields.Float()
    missing = fields.Float()
