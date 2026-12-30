"""FS-0310 - special order, price levels and share of the sales below the full cost (``h6_common`` §4)."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import date_utils, float_compare

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .cmc_decision_proposal import CLEARED, FIGURE_SOURCES, OPTIONAL_FIGURES, TYPED
from .cmc_margin_run import TOTAL_GROUPS


class CmcDecision(models.Model):
    _inherit = "cmc.decision"

    _cmc_output_fields = ("price_advice", "below_cost_share", "below_cost_warning")

    partner_id = fields.Many2one("res.partner", string="Customer", check_company=True)
    period_revenue = fields.Monetary(string="Revenue of the Month", help="Revenue of the month, this order included.")
    price_advice = fields.Selection(
        [("accept", "Accept"), ("reject", "Reject"), ("reprice", "Reject or reprice")], readonly=True, copy=False,
    )
    below_cost_share = fields.Float(string="Sales Below Full Cost %", readonly=True, copy=False, digits=(16, 2), groups=TOTAL_GROUPS)
    below_cost_warning = fields.Char(readonly=True, copy=False, groups=TOTAL_GROUPS)
    cmc_price_levels_json = fields.Json(string="Price Levels", compute="_compute_cmc_price_levels_json")

    # ---- source (the full costing overrides it) -----------------------------

    def _cmc_full_cost_unit(self):
        """Full cost per unit of the product, 0 = not available."""
        return 0.0

    # ---- proposal ----------------------------------------------------------

    def _cmc_alternative_name(self):
        if self.decision_type != "special_order":
            return super()._cmc_alternative_name()
        return self.env._("Accept the order")

    def _cmc_order_defaults(self):
        """The inputs the current sources give; a typed value is never replaced, a proposed one is read again."""
        found = {}
        run, product = self.margin_run_id, self.product_id
        if run and product:
            figures = run._cmc_object_figures("product", [product.id])[product.id]
            if quantity := figures["quantity"]:
                found.update(variable_unit=figures["variable"] / quantity, displaced_mc_unit=figures["cm1"] / quantity)
        unit_cleared = (self.figure_origins or {}).get("capacity_per_unit") == CLEARED
        if (analysis := self.capacity_analysis_id) and not unit_cleared:
            found.update(
                capacity_qty=analysis.capacity_practical / self.capacity_per_unit,
                committed_qty=analysis.capacity_actual / self.capacity_per_unit,
            )
        category = product.categ_id.with_company(self.company_id)
        while category and not category.cmc_target_markup_pct:
            category = category.parent_id
        if markup := category.cmc_target_markup_pct:
            found["markup_pct"] = markup
        if full_cost := product and self._cmc_full_cost_unit():
            found["full_cost_unit"] = full_cost
        origins = dict(self.figure_origins or {})
        vals = {}
        for fname, source in FIGURE_SOURCES.items():
            origin = origins.get(fname)
            # why the second test: a figure older than the tracking is taken as typed
            if fname == "reference_qty" or origin == TYPED or (origin is None and self[fname]):
                continue
            if fname in found:
                vals[fname], origins[fname] = found[fname], source
            elif origin == source:
                # its source answers no more: the figure is cleared, never a silent 0
                vals[fname] = 0.0
                if fname in OPTIONAL_FIGURES:
                    del origins[fname]
                else:
                    origins[fname] = CLEARED
        return {**vals, "figure_origins": origins}

    def _cmc_refill_vals(self):
        if self.decision_type != "special_order":
            return super()._cmc_refill_vals()
        return self._cmc_order_defaults()

    def _cmc_result_figures(self, values):
        if self.decision_type != "special_order":
            return super()._cmc_result_figures(values)
        origins = values.get("figure_origins", self.figure_origins) or {}
        capacity = ["capacity_qty", "committed_qty"]
        # with an analysis and no capacity per unit, only that is asked: the two quantities are read with it
        if self.capacity_analysis_id and origins.get("capacity_per_unit") == CLEARED:
            capacity = ["capacity_per_unit"]
        unknown = any(origins.get(fname) == CLEARED for fname in capacity)
        displaced = max(0.0, values.get("committed_qty", self.committed_qty) + self.volume - values.get("capacity_qty", self.capacity_qty))
        return [
            "variable_unit", *capacity, *(["displaced_mc_unit"] if unknown or displaced else []), "full_cost_unit", "markup_pct",
        ]

    def _cmc_check_order(self):
        # why: 0 would read as «no capacity, everything displaced» / «a free order»: the inputs are mandatory (FS-0310)
        for fname in ("volume", "capacity_qty"):
            if self[fname] <= 0:
                raise UserError(self.env._("Enter %s greater than zero.", self._fields[fname]._description_string(self.env)))

    def _cmc_displaced_qty(self):
        return max(0.0, self.committed_qty + self.volume - self.capacity_qty)

    def _cmc_proposal_lines(self):
        if self.decision_type != "special_order":
            return super()._cmc_proposal_lines()
        self.write(self._cmc_order_defaults())
        self._cmc_check_cleared()
        self._cmc_check_order()
        qty = self.volume
        return [
            (self.env._("Order revenue"), "revenue", "source_revenue", 0.0, qty * self.quote_price),
            (self.env._("Variable cost of the order"), "cost", "source_cost", 0.0, qty * self.variable_unit),
            (self.env._("Fixed costs dedicated to the order"), "cost", "source_cost", 0.0, self.incremental_cost),
            (self.env._("Displaced sales"), "cost", "opportunity_cost", 0.0, self._cmc_displaced_qty() * self.displaced_mc_unit),
        ]

    # ---- compute ------------------------------------------------------------

    def _cmc_compute_special_order(self):
        # typed entries or none: nothing was proposed, the cleared figures are still read from the current sources
        if not self._cmc_is_proposed() and (CLEARED in (self.figure_origins or {}).values() or self._cmc_cleared_figures()):
            self.write(self._cmc_order_defaults())
        self._cmc_check_cleared()
        super()._cmc_compute_special_order()
        currency = self.currency_id
        if currency.compare_amounts(self.quote_price, self.variable_unit) <= 0:
            self.price_advice = "reject"
        else:
            self.price_advice = "accept" if currency.compare_amounts(self.differential, 0.0) > 0 else "reprice"
        # why a warning: giving up every other sale is not enough, but more capacity may be bought (DL-365)
        excess = self.volume - self.capacity_qty
        self.capacity_warning = self.env._(
            "The order exceeds the whole practical capacity by %s units: add the costs of the additional capacity.", self._cmc_number(excess),
        ) if float_compare(excess, 0.0, precision_digits=2) > 0 else False

    def _cmc_finish(self, current, alternative, verdict=None, **extra):
        if self.decision_type == "special_order" and self._cmc_is_proposed():
            # the header tells the same difference as the entries, to the cent
            alternative = (self.alternative_ids - self.alternative_ids.filtered("is_current")).differential
        return super()._cmc_finish(current, alternative, verdict=verdict, **extra)

    def _cmc_price_levels(self):
        """[{"key", "price", "available"}] of the levels and of the offered price."""
        self.ensure_one()
        self.check_access("read")
        computed = self.state == "done"
        levels = (
            ("min", self.min_price, computed), ("offered", self.quote_price, True),
            ("full", self.full_cost_unit, self.full_cost_unit > 0), ("target", self.target_price, computed and self.has_target_price),
        )
        return [{"key": key, "price": price if available else False, "available": available} for key, price, available in levels]

    @api.depends("decision_type", "state", "quote_price", "min_price", "full_cost_unit", "target_price", "has_target_price")
    @api.depends_context("lang")
    def _compute_cmc_price_levels_json(self):
        labels = {
            "min": self.env._("Minimum price"), "offered": self.env._("Offered price"), "full": self.env._("Full cost"),
            "target": self.env._("Target price"),
        }
        for decision in self:
            levels = decision._cmc_price_levels() if decision.decision_type == "special_order" else []
            decision.cmc_price_levels_json = [{**level, "label": labels[level["key"]]} for level in levels] or False

    # ---- sales below the full cost ------------------------------------------

    def _cmc_sells_below_cost(self):
        other = self.proposed_alternative_id
        return (
            bool(other) and not other.is_current and self.full_cost_unit > 0
            and self.currency_id.compare_amounts(self.quote_price, self.full_cost_unit) < 0
        )

    def _cmc_below_cost_share(self):
        """(accepted below the full cost in the month + this order) / revenue of the month, percent."""
        if self.currency_id.compare_amounts(self.period_revenue, 0.0) <= 0:
            return 0.0
        start, end = date_utils.start_of(self.date, "month"), date_utils.end_of(self.date, "month")
        # why sudo: a figure of the company, whatever the rules of the preparer show
        orders = self.sudo().search(
            Domain("company_id", "=", self.company_id.id) & Domain("decision_type", "=", "special_order")
            & Domain("document_state", "in", ("approved", "archived"))
            & (Domain("date", ">=", start) & Domain("date", "<=", end) | Domain("revision_of_id", "!=", False))
        )
        # an archived decision may have been rejected: approved = all the approvals given
        approved = orders.filtered(lambda order: order.approval_required and len(order.approval_ids) >= order.approval_required)
        revised = self.sudo().browse()
        for revision in approved | self.sudo():
            previous = revision.revision_of_id
            while previous and previous not in revised:
                revised |= previous
                previous = previous.revision_of_id
        counted = (approved - revised).filtered(lambda order: start <= order.date <= end) | self.sudo()
        sales = sum(order.volume * order.quote_price for order in counted if order._cmc_sells_below_cost())
        return round(sales / self.period_revenue * 100, 2)

    def action_submit(self):
        result = super().action_submit()
        for decision in self.filtered(lambda d: d.decision_type == "special_order"):
            decision._cmc_flag_below_cost()
        return result

    def _cmc_flag_below_cost(self):
        share = self._cmc_below_cost_share()
        threshold = self.company_id.cmc_below_full_cost_threshold
        warning = False
        if float_compare(share, threshold, precision_digits=2) > 0:
            warning = self.env._(
                "The sales below the full cost reach %(share)s%% of the revenue of the period (threshold %(threshold)s%%).",
                share=self._cmc_number(share), threshold=self._cmc_number(threshold),
            )
        figures = {"below_cost_share": share, "below_cost_warning": warning}
        self.with_context(cmc_run_state=CMC_RUN_STATE).write(
            {**figures, "snapshot": {**self.snapshot, "results": {**self.snapshot["results"], **figures}}}
        )
        if warning:
            # why sudo: the Controllers are found, and followers handled, whatever the preparer can read of the users
            controllers = self.env.ref("cmc_base.group_cmc_manager").sudo().all_user_ids.filtered(
                lambda user: user.active and not user.share and self.company_id in user.company_ids
            )
            # the share is of the whole company and the chatter is read by the center managers too: no figure here
            self.sudo().message_post(
                body=self.env._("The sales below the full cost exceed the threshold of the company: open the decision for the figures."), message_type="notification", subtype_xmlid="mail.mt_note", partner_ids=controllers.partner_id.ids,
            )

    # ---- document -----------------------------------------------------------

    def _cmc_result_names(self):
        if self.decision_type != "special_order":
            return super()._cmc_result_names()
        return (
            "differential", "verdict_label", "price_advice", "displaced_qty", "displaced_cost", "min_price", "target_price",
            "has_target_price", "price_warning", "capacity_warning", "below_cost_share", "below_cost_warning", "source_warning",
        )

    def _cmc_document_vals(self):
        vals = super()._cmc_document_vals()
        if self.decision_type == "special_order":
            vals["price_levels"] = self._cmc_price_levels()
        return vals


class ProductCategory(models.Model):
    _inherit = "product.category"

    cmc_target_markup_pct = fields.Float(
        string="Target Mark-up %", digits=(16, 2), company_dependent=True,
        help="Proposed on the special orders of the family; empty = the one of the parent family.",
    )
