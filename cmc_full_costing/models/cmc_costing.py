from collections import defaultdict
from datetime import date
from itertools import groupby

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import float_compare, float_is_zero, float_round

from odoo.addons.cmc_base.models.cmc_utils import month_range, month_start, prorate, qty_rounding, spread


class CmcCostingRun(models.Model):
    _name = "cmc.costing.run"
    _inherit = ["cmc.run.mixin", "cmc.reclass.mixin"]
    _description = "Full Cost Run (single/multiple allocation base)"
    _order = "date_to desc, id desc"
    _check_company_auto = True

    name = fields.Char(required=True, default=lambda self: self.env._("Costing"))
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    closing_run_id = fields.Many2one(
        "cmc.closing.run",
        string="Closing Run",
        required=True,
        check_company=True,
        domain="[('state', '=', 'done'), ('version_id', '=', False)]",
        help="Source of the indirect cost landed on final centers.",
    )
    base = fields.Selection(
        selection=[("single", "Single base"), ("multiple", "Multiple base")],
        required=True,
        default="multiple",
    )
    single_driver_id = fields.Many2one(
        "cmc.cost.driver",
        string="Plant-wide Driver",
        check_company=True,
        help="Single allocation base used only with 'Single base'.",
    )
    product_ids = fields.Many2many(
        "product.product", string="Products in scope", check_company=True
    )
    prime_cost_source = fields.Selection(
        selection=[("standard", "Standard price"), ("actual", "Actual direct cost")],
        required=True,
        default="standard",
        help="How the prime cost is valued. Standard price: the product standard price (x produced quantity). "
        "Actual direct cost: the direct cost lines of the period stamped with the product cost object; a product "
        "without such lines falls back to its standard price x produced quantity.\n"
        "In both modes the stamped direct lines leave the overhead pool, so each cost is counted once; the "
        "difference between standard and actual prime cost is a variance and enters no cost level.",
    )
    produced_measure_id = fields.Many2one(
        "cmc.cost.driver",
        string="Produced Quantity Measure",
        check_company=True,
        domain="[('measure_kind', '=', 'statistical')]",
        help="Statistical measure whose actual facts give the produced quantity of each product.",
    )
    capacity_basis = fields.Selection(
        selection=[("actual", "Actual driver"), ("practical", "Practical capacity")],
        required=True,
        default="actual",
        help="Actual driver: the whole center pool is spread over the driver used. Practical capacity: the "
        "fixed pool is charged at fixed cost / practical capacity per driver unit used; the idle part is "
        "reported apart (multiple base only).",
    )
    markup_percent = fields.Float(string="Mark-up %", help="Mark-up on the total unit cost for the cost-plus price.")
    unabsorbed_cost = fields.Monetary(readonly=True, copy=False, help="Fixed cost of the unused practical capacity.")
    line_ids = fields.One2many("cmc.costing.line", "run_id")
    result_ids = fields.One2many("cmc.costing.result", "run_id")
    capacity_ids = fields.One2many("cmc.costing.capacity", "run_id")
    pool_ids = fields.One2many(
        "cmc.costing.pool", "run_id", string="Cost Pools",
        help="Multiple base: how the cost of a center with more than one driver splits into one pool per driver.",
    )
    fv_split_warning = fields.Char(
        compute="_compute_fv_split_warning", help="Set when the closing was computed before the fixed/variable split existed."
    )

    _cmc_input_fields = (
        "company_id", "date_from", "date_to", "closing_run_id", "base",
        "single_driver_id", "product_ids", "line_ids",
        "prime_cost_source", "produced_measure_id", "capacity_basis", "markup_percent", "pool_ids",
    )
    _cmc_result_fields = ("result_ids", "capacity_ids")
    _cmc_output_fields = ("unabsorbed_cost",)

    _dates_ok = models.Constraint(
        "CHECK(date_to >= date_from)", "End date must be on/after start date."
    )

    # ---- constraints ----------------------------------------------------

    @api.constrains("date_from", "date_to", "closing_run_id")
    def _check_period_within_closing(self):
        """The costing window must equal the closing run window: a Q1 closing must not be combined with Q3 period costs."""
        for run in self:
            closing = run.closing_run_id
            if closing.version_id:
                raise ValidationError(self.env._(
                    "The closing run %(closing)s holds the planned costs of %(version)s: a costing reads the actual ones.",
                    closing=closing.name, version=closing.version_id.name,
                ))
            if run.date_from < closing.date_from:
                raise ValidationError(
                    self.env._(
                        "The costing period of %(name)s starts before its closing "
                        "run period (%(start)s).",
                        name=run.name,
                        start=closing.date_from,
                    )
                )
            if run.date_to > closing.date_to:
                raise ValidationError(
                    self.env._(
                        "The costing period of %(name)s ends after its closing "
                        "run period (%(end)s).",
                        name=run.name,
                        end=closing.date_to,
                    )
                )
            # why: E1 takes the stamped directs out of the pool in every mode, and the pool is the closing's whole
            # period: a part-period run would cost its own days with the residual of all of them (AD-130)
            if run.date_from != closing.date_from or run.date_to != closing.date_to:
                raise ValidationError(
                    self.env._(
                        "Costing run %(name)s: its period must equal the closing run period (%(start)s - %(end)s).",
                        name=run.name,
                        start=closing.date_from,
                        end=closing.date_to,
                    )
                )

    @api.depends("closing_run_id.fv_split_computed")
    def _compute_fv_split_warning(self):
        for run in self:
            closing = run.closing_run_id
            run.fv_split_warning = (
                self.env._(
                    "The closing %(run)s was computed before the fixed/variable split: its cost received reads as all fixed. "
                    "Unlink it, reset it and compute it again.",
                    run=closing.display_name,
                )
                if closing and not closing.fv_split_computed
                else False
            )

    @api.onchange("closing_run_id")
    def _onchange_closing_run_id(self):
        """Default the costing window from the closing run it reads from."""
        for run in self:
            if run.closing_run_id:
                run.date_from = run.date_from or run.closing_run_id.date_from
                run.date_to = run.date_to or run.closing_run_id.date_to

    # ---- reclassified (transposed) report --------------------------------

    figurative_overlap_warning = fields.Char(compute="_compute_figurative_overlap_warning")

    def _cmc_reclass(self):
        self.ensure_one()
        res = self.result_ids
        cols = [{"key": "p%s" % r.product_id.id,
                 "label": r.product_id.display_name} for r in res]

        def vals(field):
            return {"p%s" % r.product_id.id: getattr(r, field) for r in res}

        def tot(field):
            return sum(res.mapped(field))

        rows = [
            {"label": self.env._("Prime cost"), "kind": "plain",
             "values": vals("cost_primo"), "total": tot("cost_primo")},
            {"label": self.env._("Industrial overhead"), "kind": "plain",
             "values": vals("cost_indiretto"), "total": tot("cost_indiretto")},
            {"label": self.env._("Industrial cost"), "kind": "subtotal",
             "values": vals("cost_industriale"), "total": tot("cost_industriale")},
            {"label": self.env._("Commercial & Administrative"), "kind": "plain",
             "values": vals("cost_comm_admin"), "total": tot("cost_comm_admin")},
            {"label": self.env._("Total cost"), "kind": "subtotal",
             "values": vals("cost_complessivo"), "total": tot("cost_complessivo")},
            {"label": self.env._("Figurative"), "kind": "plain",
             "values": vals("cost_figurativo"), "total": tot("cost_figurativo")},
            {"label": self.env._("Economic-technical cost"), "kind": "result",
             "values": vals("cost_economico_tecnico"),
             "total": tot("cost_economico_tecnico")},
        ]
        return self._reclass_payload(self.env._("Full cost per configuration"), cols, rows)

    # ---- engine ----------------------------------------------------------

    def _cmc_lock_rows(self):
        # closing rows first, then the costing rows: the order a closing reset
        # takes them (AD-002), so the two never deadlock
        self.closing_run_id._cmc_lock_rows()
        return super()._cmc_lock_rows()

    def _cmc_reset_values(self):
        return {**super()._cmc_reset_values(), "unabsorbed_cost": 0.0}

    def action_cmc_prefill_lines(self):
        """Driver lines from the actual facts of the allocation measures (one per final center, product, measure)."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("Driver lines can only be prefilled on a draft run."))
        # why sudo: engine reads inside the run company perimeter
        groups = self.env["cmc.measure.quantity"].sudo()._read_group(
            self._cmc_fact_domain([
                ("driver_id.measure_kind", "=", "allocation"),
                ("center_id.cmc_center_type", "=", "final"),
                ("center_id", "!=", False),
                ("cost_object_id.res_model", "=", "product.product"),
            ]),
            ["center_id", "cost_object_id", "driver_id"],
            ["quantity:sum"],
        )
        product_of = self._cmc_object_products(obj.id for _c, obj, _d, _q in groups)
        wanted = set(self.product_ids.ids)
        qty_step = qty_rounding(self.env)
        lines = [
            (0, 0, {"center_id": center.id, "product_id": product_of[obj.id], "driver_id": driver.id, "driver_qty": qty})
            for center, obj, driver, qty in groups
            if float_compare(qty, 0.0, precision_rounding=qty_step) > 0 and (not wanted or product_of[obj.id] in wanted)
        ]
        if not lines:
            raise UserError(self.env._(
                "There are no driver quantities of the allocation measures for the period (and the products) of this run: "
                "enter them in Cost Base > Driver Quantities, then prefill again. The current lines are unchanged."
            ))
        self.line_ids = [(5, 0, 0)] + lines
        return True

    def _cmc_fact_domain(self, extra=()):
        # facts are monthly buckets (AD-105): the first month starts before date_from
        return Domain([
            ("version_id", "=", False),
            ("company_id", "=", self.company_id.id),
            ("date", ">=", month_start(self.date_from)),
            ("date", "<=", self.date_to),
        ]) & Domain(list(extra))

    def _cmc_object_products(self, object_ids):
        """{cost object id: product id} in one read."""
        # why sudo: the registry is system data, a user booking a cost does not own it
        rows = self.env["cmc.cost.object"].sudo().browse(set(object_ids)).read(["res_id"])
        return {row["id"]: row["res_id"] for row in rows}

    def _final_centers(self):
        self.ensure_one()
        # why sudo: engine, scoped by the closing of the run
        return self.closing_run_id.sudo().line_ids.filtered(lambda l: l.center_type == "final").center_id

    def _direct_cost(self, products):
        """Primo cost per product (direct materials + direct labor). Uses the
        product standard cost in the run company."""
        priced = products.with_company(self.company_id)
        return {p.id: p.standard_price for p in priced}

    def _direct_costs(self, center_ids):
        """{(center id, cost object id, behavior): cost} of the stamped direct lines of the period on these
        centers, product cost objects of the run company only: ONE grouped read per analytic plan."""
        # why sudo: a certified figure must not depend on whose lines the user can see; the company
        # and period domain is the scope
        centers = self.env["account.analytic.account"].sudo().browse(center_ids)
        Line = self.env["account.analytic.line"].sudo()
        base = Domain([
            ("cmc_excluded", "=", False),
            ("cmc_directness", "=", "direct"),
            ("company_id", "in", [False] + self.company_id.ids),
            ("date", ">=", self.date_from),
            ("date", "<=", self.date_to),
            ("cmc_cost_object_id.res_model", "=", "product.product"),
            ("cmc_cost_object_id.company_id", "=", self.company_id.id),
        ]) & ~Line._cmc_figurative_domain()  # AD-207: they are in the figurative pool, never in the prime cost
        costs = defaultdict(float)
        for plan, accounts in centers.grouped("plan_id").items():
            if not plan:
                continue
            col = plan._column_name()
            rows = Line._cmc_cost_read_group(base & Domain(col, "in", accounts.ids) & Line._cmc_first_center_domain(col), [col, "cmc_cost_object_id", "cmc_behavior"])
            for center, obj, behavior, cost in rows:
                costs[(center.id, obj.id, behavior)] += cost
        return costs

    def _product_objects(self, products):
        """{product id: cost object id} of the EXISTING objects (never created at compute): one search."""
        # why sudo: see _cmc_object_products
        objects = self.env["cmc.cost.object"].sudo().search([
            ("res_model", "=", "product.product"),
            ("res_id", "in", products.ids),
            ("company_id", "=", self.company_id.id),
            ("object_type", "=", "product"),
        ])
        return {obj.res_id: obj.id for obj in objects}

    def _produced_quantities(self, objects):
        """{product id: produced quantity} = actual facts of the produced measure, all centers."""
        if not self.produced_measure_id or not objects:
            return {}
        groups = self.env["cmc.measure.quantity"].sudo()._read_group(
            self._cmc_fact_domain([
                ("driver_id", "=", self.produced_measure_id.id),
                ("cost_object_id", "in", list(objects.values())),
            ]),
            ["cost_object_id"],
            ["quantity:sum"],
        )
        by_object = {obj.id: qty for obj, qty in groups}
        return {p: by_object[obj] for p, obj in objects.items() if obj in by_object}

    def _cmc_compute(self):
        self.ensure_one()
        if self.closing_run_id.state != "done":
            raise UserError(
                self.env._(
                    "Closing run %(name)s is not computed: its final centers "
                    "carry no reliable cost yet.",
                    name=self.closing_run_id.display_name,
                )
            )
        self._cmc_check_standard_needs_quantity()
        # why sudo: feeders write engine facts of the run company; the user need not own them
        self.env["cmc.measure.quantity"].sudo()._cmc_refresh_feeders(
            self.date_from, self.date_to, company=self.company_id, keys=self._cmc_used_feeder_keys())
        centers = self._final_centers().sudo()
        direct = self._direct_costs(centers.ids)
        stamped = self._cmc_object_products(obj for _c, obj, _b in direct)
        # scope = declared products and any product consuming a driver (so no indirect quota is computed
        # without a matching result row: conservation); stamped-only products join it in actual mode only (L2-RN-003)
        # why sudo: engine figures of the closing of the run company
        products = self.product_ids | self.line_ids.product_id | self.closing_run_id.sudo().quota_ids.product_id
        if self.prime_cost_source == "actual":
            products |= self.env["product.product"].browse(set(stamped.values())).exists()
        objects = self._product_objects(products)
        produced = self._produced_quantities(objects)
        pools = centers._cmc_fixed_variable_pools(self.date_from, self.date_to, self.company_id, closing_run=self.closing_run_id)
        # L2-RN-001: the rate and the unused cost read the GROSS pool, the products absorb the NET one (what the
        # labour transfer left on the center): net = gross + the signed transfer legs
        legs = centers._cmc_transfer_legs(self.date_from, self.date_to, self.company_id)
        net_pools = {}
        for center, (fixed, variable) in pools.items():
            leg_total, leg_variable, _leg_hours = legs.get(center, (0.0, 0.0, 0.0))
            net_pools[center] = (fixed + leg_total - leg_variable, variable + leg_variable)
        center_map = self._center_map(net_pools)
        capacity_vals = []
        self._check_transfer_limit(pools, legs)
        if self.capacity_basis == "practical":
            center_map, capacity_vals = self._practical_capacity(self._center_map(pools), center_map, legs)
        indirect, indirect_variable, quotas = self._indirect_quotas(center_map)
        prod_units = self._plant_units()
        self._cmc_add_product_charges(indirect, indirect_variable, quotas)
        # TS-006: commercial/administrative period costs allocated to products
        period_total, period_variable = self._period_pool()
        comm_admin = self._spread_by_units(period_total, prod_units)
        comm_variable = self._spread_by_units(period_variable, prod_units)
        # TS-002: figurative costs (direct to product, or indirect by units)
        figurative = self._figurative_costs(products, prod_units)
        res_vals = self._result_vals(
            products, self._prime_costs(products, direct, stamped, produced), produced, indirect, indirect_variable,
            quotas, comm_admin, comm_variable, figurative, self._reference_prices(products),
        )
        # the engine is the only writer of the derived rows: users get read-only
        # access to them (see security/ir.model.access.csv)
        self.env["cmc.costing.result"].sudo().create(res_vals)
        self.env["cmc.costing.capacity"].sudo().create(capacity_vals)
        self.write({"unabsorbed_cost": sum(vals["unabsorbed_cost"] for vals in capacity_vals)})
        self._publish_rates(res_vals, objects)
        self._cmc_record_usage(self.closing_run_id)

    def _cmc_check_standard_needs_quantity(self):
        """M53: a unit standard price must not be added to period totals; a zero price adds nothing incoherent."""
        if self.prime_cost_source != "standard" or self.produced_measure_id:
            return
        # L2-RN-003: a stamped product counts as well, it would be costed at its unit price
        stamped = self._cmc_object_products(obj for _c, obj, _b in self._direct_costs(self._final_centers().sudo().ids))
        products = (self.product_ids | self.line_ids.product_id | self.env["product.product"].browse(set(stamped.values())).exists()).with_company(self.company_id)
        if any(not float_is_zero(price, precision_rounding=self.company_id.currency_id.rounding) for price in products.mapped("standard_price")):
            raise UserError(self.env._(
                "The prime cost on the standard price is a unit price: fill in the %(field)s, so that it is multiplied "
                "by the produced quantity.",
                field=self._fields["produced_measure_id"]._description_string(self.env),
            ))

    def _cmc_used_feeder_keys(self):
        """M58: keys of the feeders of the drivers this run reads (line drivers, produced measure, plant driver)."""
        used = self.line_ids.driver_id | self.produced_measure_id | self.single_driver_id
        profiles = self.env["cmc.measure.quantity"]._cmc_feeder_profiles()
        return [
            profile["key"] for profile in profiles
            if (self.env.ref(profile["driver"]) if isinstance(profile["driver"], str) else profile["driver"]) in used
        ]

    def _prime_costs(self, products, direct, stamped, produced):
        """{product id: (prime cost, variable part, origin)}."""
        standard = self._direct_cost(products)
        if self.prime_cost_source != "actual":
            # with a produced quantity the standard prime is a total, all variable
            qty = (lambda p: produced.get(p, 0.0)) if self.produced_measure_id else (lambda _p: 1.0)
            return {p: (price * qty(p), price * qty(p), "standard") for p, price in standard.items()}
        total, variable = defaultdict(float), defaultdict(float)
        for (_center, obj, behavior), cost in direct.items():
            total[stamped[obj]] += cost
            if behavior == "variable":
                variable[stamped[obj]] += cost
        prime = {}
        for p, price in standard.items():
            if p in total:
                prime[p] = (total[p], variable[p], "actual")
            else:
                fallback = price * produced.get(p, 0.0)
                prime[p] = (fallback, fallback, "standard_fallback")
        return prime

    def _plant_units(self):
        """M55: {product id: units} of ONE homogeneous driver, the base of period and figurative costs; None when the
        lines mix several drivers and no plant-wide driver says which one counts."""
        lines = self.line_ids
        if self.single_driver_id:
            lines = lines.filtered(lambda ln: ln.driver_id == self.single_driver_id)
        elif len(lines.driver_id) > 1:
            return None
        units = defaultdict(float)
        for ln in lines:
            units[ln.product_id.id] += ln.driver_qty
        return units

    def _check_transfer_limit(self, pools, legs):
        # L2 declared limit, both bases (AD-130 vs AD-136 pools differ; redesign later): covered = final centers, all
        # fixed, on the timesheet-hours driver; refused otherwise. A final center that cedes hours must carry no variable
        # cost and keep a non-negative net fixed pool; the legs of a non-final center would roll onto the final ones
        rounding = self.company_id.currency_id.rounding
        Center = self.env["account.analytic.account"]
        # why sudo: engine, scoped by the closing of the run
        others = self.closing_run_id.sudo().line_ids.filtered(lambda l: l.center_type in ("auxiliary", "intermediate")).center_id.sudo()
        # a center without a leg is not a transfer: the legs of every center come back, zero ones too
        legs = {c: v for c, v in legs.items() if v[0] or v[1] or v[2]}
        for center, (leg_total, leg_variable, hours) in others._cmc_transfer_legs(self.date_from, self.date_to, self.company_id).items():
            if leg_total or leg_variable or hours:
                raise UserError(self.env._(
                    "Cost center %(name)s is not a final center and its hours are transferred to the jobs: the hours of "
                    "the employees of a non-final center cannot be transferred to the jobs yet in full costing. Move the "
                    "employees to a final center, or do not transfer their hours in this period.",
                    name=Center.browse(center).display_name,
                ))
        for center, (leg_total, leg_variable, _hours) in legs.items():
            name = Center.browse(center).display_name
            fixed, variable = pools.get(center, (0.0, 0.0))
            if float_compare(leg_variable, 0.0, precision_rounding=rounding) or float_compare(variable, 0.0, precision_rounding=rounding):
                raise UserError(self.env._(
                    "Cost center %(name)s cedes hours to the jobs and also carries variable costs: the transfer of a "
                    "center with variable costs cannot be costed yet in full costing. Move its variable costs to "
                    "another center (or change the service allocation that brings them in), or do not transfer its "
                    "hours in this period.",
                    name=name,
                ))
            if float_compare(fixed + leg_total, 0.0, precision_rounding=rounding) < 0:
                raise UserError(self.env._(
                    "Cost center %(name)s: the cost transferred to the jobs (%(transferred)s) exceeds its fixed pool "
                    "(%(pool)s): a negative cost would be spread on the products. Check the labour rates of the "
                    "transfer.",
                    name=name, transferred=-leg_total, pool=fixed,
                ))

    def _practical_capacity(self, center_map, net_map, legs):
        """Charge the fixed pool of each center at fixed / practical capacity x driver used, on the GROSS map; the
        map returned for the spreading holds the NET pool less the idle cost. Used hours = the driver hours of the
        products + the hours transferred to the jobs (legs). Returns it with the capacity rows (idle cost apart,
        never negative)."""
        if self.base == "single":
            raise ValidationError(self.env._("Practical capacity needs the multiple base: a single plant-wide base has no center capacity."))
        rounding = self.company_id.currency_id.rounding
        qty_step = qty_rounding(self.env)
        Center = self.env["account.analytic.account"]
        # AD-133: the analysis is one per center, it cannot stand for the several pools of a center (zero ones too)
        for center, keys in groupby(sorted(k[0] for k in center_map)):
            if len(list(keys)) > 1:
                raise UserError(self.env._(
                    "Cost center %(name)s has more than one cost pool: the practical capacity basis is not available "
                    "for it. Use the actual driver basis or a single pool.",
                    name=Center.browse(center).display_name,
                ))
        costed = [key for key, (fixed, variable, _pq) in center_map.items() if fixed or variable]
        # why sudo: engine, scoped by company and period
        analyses = self.env["cmc.capacity.analysis"].sudo().search([
            ("company_id", "=", self.company_id.id),
            ("center_id", "in", [k[0] for k in costed]),
            ("date_from", "=", self.date_from),
            ("date_to", "=", self.date_to),
        ])
        found = {center.id: records for center, records in analyses.grouped("center_id").items()}
        charged_map, rows = dict(net_map), []
        for key in costed:
            center = key[0]
            fixed, variable, pq = center_map[key]
            name = Center.browse(center).display_name
            if len(found.get(center, ())) != 1:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s needs exactly one capacity analysis for %(start)s - %(end)s "
                        "for the practical capacity basis.",
                        name=name,
                        start=self.date_from,
                        end=self.date_to,
                    )
                )
            analysis = found[center]
            if legs.get(center, (0.0, 0.0, 0.0))[2] and analysis.driver_id.feeder_key != "timesheet_hours":
                raise UserError(self.env._(
                    "Cost center %(name)s cedes hours to the jobs: its capacity analysis must use the Timesheet hours "
                    "driver as capacity unit, and the driver lines of this run must use it too.",
                    name=name,
                ))
            if analysis.closing_run_id != self.closing_run_id:
                raise UserError(self.env._(
                    "The capacity analysis of cost center %(name)s reads the closing run %(other)s, not %(closing)s of "
                    "this run: its fixed cost would not be the cost spread here.",
                    name=name,
                    other=analysis.closing_run_id.display_name or self.env._("none"),
                    closing=self.closing_run_id.display_name,
                ))
            practical = analysis.capacity_practical
            driver = analysis.driver_id
            lines = self.line_ids.filtered(lambda ln, c=center, d=driver: ln.center_id.id == c and ln.driver_id == d)
            if not driver or not lines:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s has no driver line on its capacity unit: the practical capacity "
                        "cannot be matched to the driver used.",
                        name=name,
                    )
                )
            # L2-RN-001: the hours the center gave to the jobs are used capacity as well
            used = sum(lines.mapped("driver_qty")) + legs.get(center, (0.0, 0.0, 0.0))[2]
            if float_compare(used, analysis.capacity_actual, precision_rounding=qty_step):
                raise UserError(self.env._(
                    "Cost center %(name)s: the run uses %(used)s of the capacity driver, its capacity analysis says "
                    "%(actual)s actual: the idle cost would differ between the two. The hours transferred to the jobs "
                    "count as used capacity: recompute a transfer made before this version.",
                    name=name,
                    used=used,
                    actual=analysis.capacity_actual,
                ))
            if fixed and practical <= 0:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s has no practical capacity to charge its fixed cost on.",
                        name=name,
                    )
                )
            # used above practical: the whole pool is charged, there is no idle cost to report
            charged = fixed if used >= practical else float_round(fixed / practical * used, precision_rounding=rounding)
            unabsorbed = float_round(fixed - charged, precision_rounding=rounding)
            net_fixed, net_variable, _net_pq = net_map[key]
            # why: the rate is on the gross, the products keep what neither the jobs nor the idle capacity took
            if fixed > 0 and float_compare(net_fixed - unabsorbed, 0.0, precision_rounding=rounding) < 0:
                raise UserError(self.env._(
                    "Cost center %(name)s: the cost transferred to the jobs (%(transferred)s) and the unused capacity "
                    "(%(unused)s) exceed its fixed cost (%(fixed)s): nothing is left for the products. Check the "
                    "labour rates of the transfer.",
                    name=name, transferred=fixed - net_fixed, unused=unabsorbed, fixed=fixed,
                ))
            charged_map[key] = (net_fixed - unabsorbed, net_variable, pq)
            rows.append({
                "run_id": self.id,
                "center_id": center,
                "fixed_cost": fixed,
                "variable_cost": variable,
                "capacity_practical": practical,
                "capacity_used": used,
                "fixed_rate": fixed / max(practical, used) if fixed else 0.0,
                "fixed_charged": charged,
                "unabsorbed_cost": unabsorbed,
            })
        return charged_map, rows

    def _publish_rates(self, res_vals, objects):
        """Unit costs as rates on the product cost objects, one row per month covered (AD-108)."""
        if not self.produced_measure_id:
            return
        Object = self.env["cmc.cost.object"]
        months = month_range(self.date_from, self.date_to)
        components = (("total", "unit_cost_complessivo"), ("variable", "unit_cost_variable"), ("fixed", "unit_cost_fixed"))
        rows = [
            {"holder": Object.browse(objects[vals["product_id"]]), "driver": self.produced_measure_id,
             "component": component, "date": month, "value": vals[field]}
            for vals in res_vals
            if vals["produced_qty"] > 0
            for month in months
            for component, field in components
        ]
        # why sudo: rates of a run are engine rows (the context carries the run sentinel)
        self.env["cmc.rate"].sudo()._cmc_publish(self, rows)

    def _center_map(self, pools):
        """{(center id, driver id): (fixed pool, variable pool, {product_id: driver_qty})}: one homogeneous pool per
        center and driver (AD-132); (False, single driver) = the plant-wide pool of the single base.
        Fails loud on a cost without an allocation base."""
        rounding = self.company_id.currency_id.rounding
        qty_step = qty_rounding(self.env)
        consume = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
        for ln in self.line_ids:
            if self.base != "single" or ln.driver_id == self.single_driver_id:
                consume[ln.center_id.id][ln.driver_id.id][ln.product_id.id] += ln.driver_qty
        if self.base == "single":
            if not self.single_driver_id:
                raise ValidationError(
                    self.env._("Single base requires a plant-wide driver.")
                )
            fixed = float_round(sum(f for f, _v in pools.values()), precision_rounding=rounding)
            variable = float_round(sum(v for _f, v in pools.values()), precision_rounding=rounding)
            prod_qty = defaultdict(float)
            for per_driver in consume.values():
                for pq in per_driver.values():
                    for p, q in pq.items():
                        prod_qty[p] += q
            # one virtual plant-wide center (key False); lines on other drivers stay out of the base (M55)
            center_map = {(False, self.single_driver_id.id): (fixed, variable, dict(prod_qty))}
        else:
            center_map = {}
            for center, (fixed, variable) in pools.items():
                drivers = consume.get(center, {})
                for driver, (fixed_k, variable_k) in self._split_center_pool(center, fixed, variable, drivers).items():
                    center_map[(center, driver)] = (fixed_k, variable_k, drivers.get(driver, {}))
        for (center, _driver), (fixed, variable, pq) in center_map.items():
            has_cost = not (float_is_zero(fixed, precision_rounding=rounding) and float_is_zero(variable, precision_rounding=rounding))
            has_base = not float_is_zero(sum(pq.values()), precision_rounding=qty_step)
            if has_cost and not has_base:
                raise ValidationError(
                    self.env._(
                        "Cost center %(name)s has cost %(amt)s but no allocation "
                        "base (no product consumes its driver).",
                        name=self.env["account.analytic.account"].browse(center).display_name if center else self.env._("Plant"),
                        amt=fixed + variable,
                    )
                )
        return center_map

    def _split_center_pool(self, center, fixed, variable, drivers):
        """{driver id: (fixed, variable)} of one center (AD-132). A center with one driver, or none, is not split;
        with more, its pool_ids weights divide the pool of AD-130, fixed and variable alike (largest remainder)."""
        rounding = self.company_id.currency_id.rounding
        name = self.env["account.analytic.account"].browse(center).display_name
        weights = {pool.driver_id.id: pool.share for pool in self.pool_ids if pool.center_id.id == center}
        for driver, share in weights.items():
            if share > 0 and driver not in drivers:
                raise UserError(self.env._(
                    "Cost center %(name)s: the pool of %(driver)s has a share but no product consumes that driver "
                    "on the center, so its cost would vanish.",
                    name=name,
                    driver=self.env["cmc.cost.driver"].browse(driver).display_name,
                ))
        if len(drivers) <= 1:
            return {next(iter(drivers), False): (fixed, variable)}
        if not set(drivers) <= set(weights):
            raise UserError(self.env._(
                "Cost center %(name)s has driver lines on more than one driver: split its cost into one pool per driver "
                "(Cost Pools) before computing.",
                name=name,
            ))
        weights = {driver: weights[driver] for driver in drivers}
        if float_is_zero(sum(weights.values()), precision_rounding=rounding):
            if float_is_zero(fixed, precision_rounding=rounding) and float_is_zero(variable, precision_rounding=rounding):
                return dict.fromkeys(weights, (0.0, 0.0))
            raise UserError(self.env._("Cost center %(name)s: the shares of its cost pools are all zero.", name=name))
        fixed_parts = spread(fixed, weights, rounding)
        variable_parts = spread(variable, weights, rounding)
        return {driver: (fixed_parts[driver], variable_parts[driver]) for driver in weights}

    def _indirect_quotas(self, center_map):
        """Spread each center pools (fixed and variable apart) over its products by driver quantity.
        Returns ({product_id: indirect}, {product_id: variable part}, {product_id: [quota vals]})."""
        rounding = self.company_id.currency_id.rounding
        qty_step = qty_rounding(self.env)
        indirect = defaultdict(float)
        indirect_variable = defaultdict(float)
        quotas = defaultdict(list)
        for (center, driver), (fixed, variable, pq) in center_map.items():
            b = sum(pq.values())
            if float_is_zero(b, precision_rounding=qty_step):
                # no allocation base: a non-zero cost was already rejected
                continue
            fixed_part = spread(fixed, pq, rounding)
            variable_part = spread(variable, pq, rounding)
            for p in pq:
                amount = float_round(fixed_part[p] + variable_part[p], precision_rounding=rounding)
                indirect[p] += amount
                indirect_variable[p] += variable_part[p]
                quotas[p].append(
                    {
                        "center_id": center or False,
                        "driver_id": driver or False,
                        "coefficient": (fixed + variable) / b,
                        "driver_qty": pq[p],
                        "amount": amount,
                        "amount_fixed": fixed_part[p],
                        "amount_variable": variable_part[p],
                    }
                )
        return indirect, indirect_variable, quotas

    def _cmc_add_product_charges(self, indirect, indirect_variable, quotas):
        """The centers the closing charged straight to the products (two stages) join their industrial cost."""
        # why sudo: engine figures of the closing of the run company
        for charge in self.closing_run_id.sudo().quota_ids.filtered("product_id"):
            p = charge.product_id.id
            indirect[p] += charge.amount
            indirect_variable[p] += charge.amount_variable
            quotas[p].append({
                "center_id": charge.provider_id.id, "driver_id": charge.driver_id.id, "coefficient": charge.coefficient,
                "driver_qty": charge.base_value, "amount": charge.amount, "amount_fixed": charge.amount - charge.amount_variable,
                "amount_variable": charge.amount_variable,
            })

    def _spread_by_units(self, pool, prod_units):
        """{product_id: share of pool by units}; empty without a pool. A pool
        with no driver units to spread it on fails loud, as a center cost
        without allocation base does: it would vanish from every product."""
        rounding = self.company_id.currency_id.rounding
        if float_is_zero(pool, precision_rounding=rounding):
            return {}
        if prod_units is None:
            raise ValidationError(
                self.env._(
                    "Costing run %(name)s has %(amt)s of period or figurative cost to spread, but its lines use "
                    "different drivers that cannot be summed: set the Plant-wide Driver.",
                    name=self.display_name,
                    amt=pool,
                )
            )
        if float_is_zero(sum(prod_units.values()), precision_rounding=qty_rounding(self.env)):
            raise ValidationError(
                self.env._(
                    "Costing run %(name)s has %(amt)s of period or figurative cost "
                    "but no driver consumption to spread it on.",
                    name=self.display_name,
                    amt=pool,
                )
            )
        return spread(pool, prod_units, rounding)

    def _result_vals(self, products, prime, produced, indirect, indirect_variable, quotas, comm_admin, comm_variable,
                     figurative, refs):
        """Result rows: the four cost configuration levels per product, plus the unit costs and the
        variable/fixed split of the total cost."""
        rounding = self.company_id.currency_id.rounding
        digits = self.env["decimal.precision"].precision_get("Product Price")
        source = {"standard": "standard_price", "actual": "direct_lines", "standard_fallback": "standard_fallback"}
        res_vals = []
        for product in products:
            p = product.id
            qty = produced.get(p, 0.0)

            def unit(amount, qty=qty):
                return float_round(amount / qty, precision_digits=digits) if qty > 0 else 0.0

            cost, cost_variable, origin = prime[p]
            primo = float_round(cost, precision_rounding=rounding)
            ind = float_round(indirect.get(p, 0.0), precision_rounding=rounding)
            industriale = float_round(primo + ind, precision_rounding=rounding)
            comm = float_round(comm_admin.get(p, 0.0), precision_rounding=rounding)
            complessivo = float_round(industriale + comm, precision_rounding=rounding)
            figur = float_round(figurative.get(p, 0.0), precision_rounding=rounding)
            eco = float_round(complessivo + figur, precision_rounding=rounding)
            variable = float_round(cost_variable + indirect_variable.get(p, 0.0) + comm_variable.get(p, 0.0), precision_rounding=rounding)
            ref = refs.get(p, 0.0)
            unit_complessivo = unit(complessivo)
            # M54: a unit delta needs the produced quantity; without it the comparison is "n.c."
            delta = float_round(unit(industriale) - ref, precision_rounding=rounding) if qty > 0 else 0.0
            levels = (
                (10, "primo", primo, primo, source[origin]),
                (20, "industriale", industriale, ind, "pool"),
                (30, "complessivo", complessivo, comm, "period"),
                (40, "economico_tecnico", eco, figur, "figurative"),
            )
            res_vals.append(
                {
                    "run_id": self.id,
                    "product_id": p,
                    "cost_primo": primo,
                    "prime_cost_origin": origin,
                    "cost_indiretto": ind,
                    "cost_industriale": industriale,
                    "cost_comm_admin": comm,
                    "cost_complessivo": complessivo,
                    "cost_figurativo": figur,
                    "cost_economico_tecnico": eco,
                    "cost_variable": variable,
                    "cost_fixed": float_round(complessivo - variable, precision_rounding=rounding),
                    "produced_qty": qty,
                    "unit_cost_primo": unit(primo),
                    "unit_cost_industriale": unit(industriale),
                    "unit_cost_complessivo": unit_complessivo,
                    "unit_cost_economico_tecnico": unit(eco),
                    "unit_cost_variable": unit(variable),
                    "unit_cost_fixed": unit(complessivo - variable),
                    "price_cost_plus": float_round(unit_complessivo * (1 + self.markup_percent / 100), precision_rounding=rounding),
                    "standard_price_ref": float_round(ref, precision_rounding=rounding),
                    "std_price_delta": delta,
                    "std_price_delta_not_computable": qty <= 0,
                    "quota_ids": [(0, 0, q) for q in quotas.get(p, [])],
                    "config_ids": [
                        (0, 0, {"sequence": seq, "level": level, "amount": amount, "increment": increment,
                                "source": src, "unit_amount": unit(amount)})
                        for seq, level, amount, increment, src in levels
                    ],
                }
            )
        return res_vals

    def _period_pool(self):
        """Commercial/administrative period costs (total, variable part): what the closing leaves on the centers flagged as
        period, the localized costs included."""
        self.ensure_one()
        # why sudo: engine figures of the closing of the run company
        lines = self.closing_run_id.sudo().line_ids.filtered(lambda line: not line.center_type)
        if lines:
            return sum(lines.mapped("cost_residual")), sum(lines.mapped("cost_residual_variable"))
        # a closing computed before it held the period centers
        centers = self.env["account.analytic.account"].search(
            [("cmc_is_period", "=", True),
             ("company_id", "in", [False] + self.company_id.ids)]
        )
        if not centers:
            return 0.0, 0.0
        total = centers._cmc_cost_groups(self.date_from, self.date_to, company=self.company_id)
        variable = centers._cmc_cost_groups(self.date_from, self.date_to, behavior="variable", company=self.company_id)
        return sum(total.values()), sum(variable.values())

    def _cmc_legacy_figuratives(self):
        """The figurative costs typed here that overlap the run period (undated = always applicable)."""
        domain = [("company_id", "in", [False] + self.company_id.ids)]
        if self.date_from:
            domain += ["|", ("date_to", "=", False), ("date_to", ">=", self.date_from)]
        if self.date_to:
            domain += ["|", ("date_from", "=", False), ("date_from", "<=", self.date_to)]
        return self.env["cmc.figurative.cost"].search(domain)

    def _cmc_figurative_line_costs(self):
        """[(nature, cost)] of the figurative analytic lines of the run company and window: one grouped read."""
        # why sudo: a certified figure must not depend on whose lines the user can see
        Line = self.env["account.analytic.line"].sudo()
        return Line._cmc_cost_read_group(
            Domain("company_id", "=", self.company_id.id) & Domain("cmc_excluded", "=", False) & Line._cmc_figurative_domain()
            & Domain("date", ">=", self.date_from) & Domain("date", "<=", self.date_to), ["cmc_cost_element_id"],
        )

    @api.depends("company_id", "date_from", "date_to")
    def _compute_figurative_overlap_warning(self):
        for run in self:
            natures = self.env["cmc.cost.element"]
            if run.date_from and run.date_to:
                posted = natures.browse(element.id for element, _cost in run._cmc_figurative_line_costs())
                natures = run._cmc_legacy_figuratives().cost_element_id & posted
            run.figurative_overlap_warning = "\n".join(self.env._(
                "The nature %(nature)s has both a figurative cost and figurative lines in the period: it is counted twice",
                nature=nature.display_name,
            ) for nature in natures) or False

    def _figurative_costs(self, products, prod_units):
        """Figurative costs (economico-tecnico only): direct ones map to their
        product, indirect ones are spread by units. Conserves the pool."""
        result, indirect_pool = self._cmc_figurative_amounts(products)
        for p, amount in self._spread_by_units(indirect_pool, prod_units).items():
            result[p] += amount
        return result

    def _cmc_figurative_amounts(self, products):
        """({product id: direct figurative cost}, indirect figurative cost) of the period."""
        self.ensure_one()
        figs = self._cmc_legacy_figuratives()
        result = defaultdict(float)
        indirect_pool = 0.0
        prod_ids = set(products.ids)
        run = (self.date_from, self.date_to)
        year = (date(self.date_from.year, 1, 1), date(self.date_from.year, 12, 31))
        for fc in figs:
            ref = fc.cost_object_ref
            # F34 / K5: interest is an annual amount (months of the run / 12), a dated lump sum counts for the days
            # of the run it covers, an undated one is an amount per computation
            if fc.method == "interest":
                amount = prorate(fc.amount, year, run, "months")
            elif fc.date_from and fc.date_to:
                amount = prorate(fc.amount, (fc.date_from, fc.date_to), run, "days")
            else:
                amount = fc.amount
            if (
                fc.cmc_directness == "direct"
                and ref
                and ref._name == "product.product"
                and ref.id in prod_ids
            ):
                result[ref.id] += amount
            else:
                indirect_pool += amount
        indirect_pool += sum(cost for _element, cost in self._cmc_figurative_line_costs())
        return result, indirect_pool

    def _reference_prices(self, products):
        """Reference unit price per product, resolved ONCE for the whole set
        (Community-safe; deepens to valuation only if stock is present).
        Keeping it out of the per-product loop avoids an N+1 quant read_group."""
        self.ensure_one()
        qty_step = qty_rounding(self.env)
        # why sudo: the stock valuation read needs stock/mrp ACLs a CMC user does not hold
        priced = products.sudo().with_company(self.company_id)
        refs = {p.id: p.standard_price for p in priced}
        if "total_value" in products._fields and "qty_available" in products._fields:
            for product in priced:
                qty = product.qty_available
                if not float_is_zero(qty, precision_rounding=qty_step):
                    refs[product.id] = product.total_value / qty
        return refs


class CmcCostingLine(models.Model):
    _name = "cmc.costing.line"
    _inherit = ["cmc.run.line.mixin"]
    _description = "Driver consumption per product per final center"
    _check_company_auto = True

    run_id = fields.Many2one(
        "cmc.costing.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    center_id = fields.Many2one(
        "account.analytic.account",
        string="Final Center",
        required=True,
        index=True,
        ondelete="restrict",
        check_company=True,
        domain="[('cmc_center_type', '=', 'final')]",
    )
    product_id = fields.Many2one(
        "product.product", required=True, index=True, ondelete="restrict"
    )
    driver_id = fields.Many2one(
        "cmc.cost.driver", required=True, ondelete="restrict", check_company=True
    )
    driver_qty = fields.Float(string="Driver Quantity", required=True)

    _uniq = models.Constraint(
        "UNIQUE(run_id, center_id, product_id, driver_id)",
        "One driver-consumption line per product/center/driver in a run.",
    )
    _qty_positive = models.Constraint(
        "CHECK(driver_qty > 0)",
        "Driver quantity must be greater than zero (a product must consume the "
        "driver to receive a share of the center cost).",
    )


class CmcCostingResult(models.Model):
    _name = "cmc.costing.result"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Full cost per product (stored result)"
    _order = "run_id, product_id"

    run_id = fields.Many2one(
        "cmc.costing.run", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    product_id = fields.Many2one(
        "product.product", required=True, index=True, ondelete="restrict"
    )
    cost_primo = fields.Monetary()
    prime_cost_origin = fields.Selection(
        selection=[("standard", "Standard price"), ("actual", "Actual direct cost"), ("standard_fallback", "Standard price (fallback)")],
        default="standard",
    )
    cost_indiretto = fields.Monetary()
    cost_industriale = fields.Monetary()
    cost_comm_admin = fields.Monetary(string="Commercial & Admin")
    cost_complessivo = fields.Monetary(string="Total Cost")
    cost_figurativo = fields.Monetary(string="Figurative")
    cost_economico_tecnico = fields.Monetary(string="Economic-Technical Cost")
    standard_price_ref = fields.Monetary(string="Std Price (ref)")
    std_price_delta = fields.Monetary(
        string="Industrial vs Std Delta",
        help="Industrial unit cost minus the reference unit standard price. It needs the produced quantity: "
        "without it the delta is not computable (shown as n.c.).",
    )
    std_price_delta_not_computable = fields.Boolean(string="Delta not computable")
    cost_variable = fields.Monetary()
    cost_fixed = fields.Monetary()
    produced_qty = fields.Float(digits="Product Unit", help="Actual facts of the produced measure in the period (snapshot).")
    unit_cost_primo = fields.Float(digits="Product Price")
    unit_cost_industriale = fields.Float(digits="Product Price")
    unit_cost_complessivo = fields.Float(digits="Product Price")
    unit_cost_economico_tecnico = fields.Float(digits="Product Price")
    unit_cost_variable = fields.Float(digits="Product Price")
    unit_cost_fixed = fields.Float(digits="Product Price")
    price_cost_plus = fields.Monetary(help="Total unit cost plus the run mark-up.")
    quota_ids = fields.One2many("cmc.costing.quota", "result_id")
    config_ids = fields.One2many("cmc.costing.config", "result_id")

    def _cmc_unit_cost_curve(self, volumes):
        """Unit full cost at each volume: Cu = v + CF / Q."""
        self.ensure_one()
        points = []
        for quantity in volumes:
            if quantity <= 0:
                raise UserError(self.env._("A volume must be greater than zero."))
            fixed = self.cost_fixed / quantity
            points.append({
                "quantity": quantity,
                "unit_variable": self.unit_cost_variable,
                "unit_fixed": fixed,
                "unit_cost": self.unit_cost_variable + fixed,
            })
        return points

    def _cmc_bid_check(self, price):
        self.ensure_one()
        digits = self.env["decimal.precision"].precision_get("Product Price")
        return {
            "unit_full_cost": self.unit_cost_complessivo,
            "unit_variable_cost": self.unit_cost_variable,
            "margin": price - self.unit_cost_complessivo,
            "covers_full_cost": float_compare(price, self.unit_cost_complessivo, precision_digits=digits) >= 0,
            "covers_variable_cost": float_compare(price, self.unit_cost_variable, precision_digits=digits) >= 0,
        }


class CmcCostingQuota(models.Model):
    _name = "cmc.costing.quota"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Indirect quota contributed by one center to one product"
    _order = "result_id, center_id"

    result_id = fields.Many2one(
        "cmc.costing.result", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(
        related="result_id.company_id", store=True, index=True
    )
    currency_id = fields.Many2one(related="result_id.currency_id")
    center_id = fields.Many2one(
        "account.analytic.account", string="Final Center", ondelete="restrict"
    )
    driver_id = fields.Many2one("cmc.cost.driver", string="Driver", ondelete="restrict")
    coefficient = fields.Float(string="Center Coefficient")
    driver_qty = fields.Float(string="Product Driver Qty")
    amount = fields.Monetary()
    amount_fixed = fields.Monetary()
    amount_variable = fields.Monetary()


class CmcCostingConfig(models.Model):
    _name = "cmc.costing.config"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Cost configuration level per product (traceability)"
    _order = "result_id, sequence"

    result_id = fields.Many2one(
        "cmc.costing.result", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(
        related="result_id.company_id", store=True, index=True
    )
    currency_id = fields.Many2one(related="result_id.currency_id")
    sequence = fields.Integer(default=10)
    level = fields.Selection(
        selection=[
            ("primo", "Prime Cost"),
            ("industriale", "Industrial Cost"),
            ("complessivo", "Total Cost"),
            ("economico_tecnico", "Economic-Technical Cost"),
        ],
        required=True,
    )
    amount = fields.Monetary(string="Cumulative")
    increment = fields.Monetary(string="Increment")
    unit_amount = fields.Float(string="Cumulative per Unit", digits="Product Price")
    source = fields.Char()


class CmcCostingCapacity(models.Model):
    _name = "cmc.costing.capacity"
    _inherit = ["cmc.run.result.mixin"]
    _description = "Practical capacity charge per final center"
    _order = "run_id, center_id"

    run_id = fields.Many2one("cmc.costing.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Final Center", required=True, ondelete="restrict")
    fixed_cost = fields.Monetary()
    variable_cost = fields.Monetary()
    capacity_practical = fields.Float(digits="Product Unit")
    capacity_used = fields.Float(digits="Product Unit")
    fixed_rate = fields.Float(digits="Product Price", help="Fixed cost per unit of practical capacity.")
    fixed_charged = fields.Monetary()
    unabsorbed_cost = fields.Monetary(help="Fixed cost of the capacity not used, kept out of every product.")


class CmcCostingSimulate(models.TransientModel):
    _name = "cmc.costing.simulate"
    _description = "Bid and unit cost curve simulation"

    result_id = fields.Many2one("cmc.costing.result", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="result_id.currency_id")
    bid_price = fields.Monetary()
    volumes = fields.Char(help="Comma-separated volumes for the unit cost curve.")
    unit_full_cost = fields.Float(compute="_compute_bid_check", digits="Product Price")
    unit_variable_cost = fields.Float(compute="_compute_bid_check", digits="Product Price")
    margin = fields.Float(compute="_compute_bid_check", digits="Product Price")
    covers_full_cost = fields.Boolean(compute="_compute_bid_check")
    covers_variable_cost = fields.Boolean(compute="_compute_bid_check")
    curve_line_ids = fields.One2many("cmc.costing.simulate.line", "wizard_id")
    qty_warning = fields.Char(compute="_compute_qty_warning")

    @api.depends("result_id.produced_qty")
    def _compute_qty_warning(self):
        for wizard in self:
            wizard.qty_warning = False if wizard.result_id.produced_qty > 0 else self.env._(
                "This result has no produced quantity: its unit costs are 0, so the bid check and the curve are not meaningful. "
                "Set the Produced Quantity Measure on the run and compute it again."
            )

    @api.depends("result_id", "bid_price")
    def _compute_bid_check(self):
        for wizard in self:
            check = wizard.result_id._cmc_bid_check(wizard.bid_price) if wizard.result_id else {}
            for fname in ("unit_full_cost", "unit_variable_cost", "margin", "covers_full_cost", "covers_variable_cost"):
                wizard[fname] = check.get(fname, 0.0)

    def action_cmc_curve(self):
        self.ensure_one()
        if self.qty_warning:
            raise UserError(self.qty_warning)
        try:
            volumes = [float(token) for token in (self.volumes or "").split(",") if token.strip()]
        except ValueError as err:
            raise UserError(self.env._("Volumes must be numbers separated by commas.")) from err
        if not volumes:
            raise UserError(self.env._("Enter at least one volume."))
        self.curve_line_ids = [(5, 0, 0)] + [(0, 0, point) for point in self.result_id._cmc_unit_cost_curve(volumes)]
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }


class CmcCostingSimulateLine(models.TransientModel):
    _name = "cmc.costing.simulate.line"
    _description = "Point of the unit cost curve"
    _order = "quantity"

    wizard_id = fields.Many2one("cmc.costing.simulate", required=True, ondelete="cascade")
    quantity = fields.Float()
    unit_variable = fields.Float(digits="Product Price")
    unit_fixed = fields.Float(digits="Product Price")
    unit_cost = fields.Float(digits="Product Price")


