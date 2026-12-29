"""Shared cases and CONTRACT of lot H2 (spec 03): FS-0303 cost-volume-profit, FS-0304 what-if, FS-0305 multi-product.

``cmc.cvr.analysis`` is extended in place. It is no run: no lifecycle, its sources are referenced and never locked. An analysis with
none of the new inputs keeps every figure of today. The exact quantities keep their fields (``bep_qty``, ``target_qty``, the ``bep_qty`` of
the lines); the ones rounded up to the unit are NEW fields (``..._units``): AC-12 of FS-0303 itself asks for a break-even of 16.67.
Messages are quoted in English (the source); the tests check the parts that carry meaning. Numbers in a message follow the user's language.

FS-0303, inputs of ``cmc.cvr.analysis``
- ``source_type`` Selection ``manual`` (default) / ``margin_run`` / ``version``; ``margin_run_id`` Many2one ``cmc.margin.run``;
  ``version_id`` Many2one ``cmc.plan.version``. ``version``: the run of that version is looked up (the confirmed one, else the latest
  computed) and written in ``margin_run_id``; none -> UserError with the name of the version.
- ``object_type`` Selection ``product`` / ``product_family`` / ``company``; ``product_id``, ``categ_id``.
- choosing the source or the object (create, write and onchange of the form) proposes, for every parameter not given in the same call:
  ``price_unit`` = revenue / quantity, ``variable_unit`` = variable costs / quantity, ``volume`` = quantity, ``fixed_cost`` = every specific fixed
  cost of ``run._cmc_object_figures`` (``specific`` + ``specific_2`` + ``specific_3``) + ``common_fixed_share``. For ``company``: the totals
  of the run and all its fixed costs. ``date_from`` / ``date_to`` follow the run. A source prevails on the derivation from
  ``center_id``, whatever ``mode`` is, and then ``fixed_cost`` is editable. A draft run, or an object without quantity (named in the message): UserError.
- ``price_unit`` and ``variable_unit`` (header and lines) hold at least 6 decimals: at 2 decimals revenue / quantity x quantity is not the
  revenue, and the result no longer meets the margin of the run (§8.3).
- ``common_fixed_share`` Monetary: the declared share of common fixed costs, included in ``fixed_cost``; changing it asks for no reason.
- ``source_json`` Json, readonly: {parameter: {"value": the value read, "source": label naming the run or the version}} for the four parameters.
- ``source_warning`` Char, computed: "The chosen run is only Computed: the parameters might change" until the run is confirmed.
- ``action_load_source()`` reads the source again. Nothing else moves the figures of a saved analysis when its run changes.
- ``cost_function_id`` Many2one ``cmc.cost.function`` proposes ``range_min`` / ``range_max`` (Float, 0 = no bound) and gives the steps;
  a function not approved is refused (UserError or ValidationError). ``range_max`` below ``range_min``: ValidationError.
- ``extra_charges`` Monetary: charges the extended break-even also covers.
- ``tax_rate`` is proposed from ``res.company.cmc_target_tax_rate`` (Float, default 24.0, also on ``res.config.settings``).
- ``assumption_note`` Text: assumptions added by the user.
- ``change_reason`` Char: typed with the change, emptied by the save that logs it.
- the form view holds ``source_type``, ``object_type``, ``product_id``, ``categ_id``, ``margin_run_id``, ``version_id`` and ``change_reason``.
``cmc.cvr.change`` (``analysis_id``, ``company_id``, ``parameter`` = field name, ``product_id`` for a line, ``original_value`` = the value read from the
source, ``new_value``, ``user_id``, ``date``, ``reason``), ``change_ids`` on the analysis: one row per change of ``price_unit``, ``variable_unit``,
``fixed_cost``, ``volume`` (and of the price and variable cost of a line) read from a source, at create too when the value given differs from the
one read. Without a reason: UserError "Enter the reason for the change of the parameter". Written by the system only. No log on a manual analysis.

FS-0303, results (stored unless said)
- ``bep_units``, ``target_units``, ``extended_bep_units``: whole units, rounded up without the noise of the floats; ``extended_bep_qty``,
  ``extended_bep_revenue``; ``operating_result`` at ``volume``; ``margin_of_safety_qty`` = volume - break-even. Revenues at the cent, from the exact
  quantity.
- ``range_warning`` (existing) also gets "The break-even point (14,000 units) is outside the relevant range (4,000–12,000): the result is not
  reliable" and the same for the volume, from the range of the analysis, refreshed by every write.
- ``declared_assumptions`` Json, computed: [{"key", "text"}], always there: ``short_run``, ``linearity`` (names the range), ``production_equals_sales``,
  ``single_driver``, ``operating_break_even`` (does not cover financial charges and taxes), ``constant_mix`` (multi-product), ``user`` (the note).
  ``assumptions`` (the cost functions, lot F4) does not change.
- ``action_recompute()`` is «Calcola». UserError when price <= variable cost: "The price (10.00) does not exceed the unit variable cost (12.00):
  contribution margin null or negative, no break-even possible at any volume"; and with ``target_basis`` after_tax, a target and no rate: "Enter the
  tax rate for the net target profit". Create and write never raise them; without a break-even every result of it is 0.
- ``leverage_table(volumes=None)`` -> [{"volume", "revenue", "contribution", "result", "leverage" (None = not defined), "status" (values of
  ``leverage_status``), "mos_pct"}], reading nothing from the database; without volumes: at least the planned volume, the
  break-even and the bounds of the range.
- ``graph_json`` Json, computed: {"result", "revenue", "total_cost": [{"volume", "value"}] ascending from 0 to at least the range maximum, with the
  break-even among the points; "break_even": {"volume", "revenue"} or None; "range": {"min", "max"} or None; "volume"}.
- ``_cmc_compare_structure(variable_unit, fixed_cost, pct=20.0)`` also returns ``breakeven_``, ``profit_up_`` and ``profit_down_`` + ``current`` /
  ``alternative`` (break-even exact, None when there is none; result at +pct % and -pct % of volume).

FS-0304
``cmc.cvr.step`` / ``step_ids`` on the analysis: ``qty_from`` (included), ``qty_to`` (excluded, 0 = no end), ``fixed_cost``. They prevail on the steps of
``cost_function_id`` (behavior step). A volume outside the range takes the step that covers it: ``step_applied`` = fixed cost of that step - fixed
cost of the step of the planned volume (or of the analysis, when no step covers it), added to the fixed cost.
``cmc.cvr.scenario`` / ``scenario_ids``: ``name``, ``analysis_id``, ``company_id``; per lever (``price``, ``variable_unit``, ``fixed_cost``, ``volume``)
``<lever>_mode`` Selection empty / ``percent`` (change in %) / ``amount`` (change) / ``value`` (new value) and ``<lever>_input`` Float; no lever at all:
ValidationError. Single product only: ValidationError on a multi-product analysis.
- results, stored, computed by create, by a write of a lever and by ``action_compute()`` (all of them: ``analysis.action_recompute_scenarios()``), never by
  a change of the base: ``price_unit``, ``variable_unit``, ``fixed_cost`` (step included), ``volume``, ``operating_result``, ``bep_qty``, ``has_breakeven``,
  ``mos_ratio``, ``operating_leverage``, ``leverage_status``, ``delta_result``, ``delta_pct`` (on the absolute base result, 0 when it is zero),
  ``out_of_range``, ``step_applied``, ``warning``.
- ``warning``: "Volume 13,000 outside the relevant range (4,000–12,000): step of the fixed costs to 75,000 applied" or "... no step declared: the result
  is not reliable".
- the base (levers, range, steps) is kept at the calculation; ``base_changed`` Boolean, ``base_warning`` Char "Base changed: recompute the scenarios".
Methods of the analysis, open to the Direction: they write nothing and start with ``check_access("read")`` (the cache does not check it)
- ``simulate_scenario(changes)``, changes = {lever: (mode, input)} -> dict of the results above, same keys.
- ``sensitivity_analysis(pct=None)`` (default ``sens_pct``) -> {"pct", "base_result", "message", "rows"}, rows by descending impact, ties in the order
  price, volume, variable_unit, fixed_cost: {"lever", "label", "result_up", "result_down", "delta_up_pct", "delta_down_pct", "elasticity" (value of
  the lever / result, no sign of the lever), "break_value" and "break_pct" (None when no value zeroes the result)}. Base result zero: elasticity
  and percents None, message "Base result is zero: elasticity not defined". ``_cmc_sensitivity`` stays as it is.
- ``goal_seek(lever, target, changes=None)`` -> {"lever", "value", "units" (rounded up, volume only), "change_pct" (on the base), "warning"}; the steps
  count: the value proposed does give the target. None: UserError "No value of the lever reaches the requested result".
- ``scenario_comparison()`` -> {"columns": [{"key", "label"}], "rows": [{"key", "label", "values": {column: figure or None}}]}: columns ``base`` first,
  then ``scenario-<id>``; rows ``price_unit``, ``variable_unit``, ``fixed_cost``, ``volume``, ``operating_result``, ``bep_qty``, ``mos_ratio``,
  ``operating_leverage``.

FS-0305 (``is_multiproduct``)
- ``mix_basis`` Selection ``revenue`` / ``quantity``, proposed from ``res.company.cmc_cvr_mix_basis`` (default revenue, also on the settings).
- lines: ``mix_pct`` Float percent with at least 6 decimals, the DECLARED share in the chosen basis; ``alt_mix_pct`` the alternative mix;
  ``pv_ratio`` = unit margin / price. ``mix_share`` stays the share in QUANTITY, whatever the basis. No ``mix_pct`` on any line: the mix is
  the one of ``qty``, as today.
- header: ``planned_revenue`` Monetary (basis revenue) or ``volume`` (basis quantity) with a declared mix; ``mix_mc_unit`` = average unit margin; the
  results are the ones of the single product. The break-even of the lines adds up to the one of the header, to the cent.
- alternative mix, same revenue: ``alt_mc_ratio``, ``alt_bep_revenue``, ``alt_operating_result``, ``alt_delta_result``.
- ``mix_warning`` Text: "Product X has a negative contribution margin: it lowers the average margin".
- ``action_recompute()`` UserError: more than one product and no basis ("State whether the mix is by revenue or by quantity: the two break-evens are
  different"); shares, also the alternative ones, not adding to 100 % within 0.01 ("The mix shares add up to 95.0%: they must add up to 100%", with the
  decimals needed: 99.98%); average margin <= 0 ("The weighted average margin is null or negative: no break-even possible with this mix"). In
  the first two cases ``has_breakeven`` is False and no result is shown.
- ``graph_json`` = {"points": [{"label", "revenue", "result"}]}, cumulated, by descending P/V, the first one at revenue 0.
- from a source: the lines name the products only; price, variable cost, ``qty`` and ``mix_pct`` (of the basis; read again when the basis changes) are
  proposed, ``fixed_cost`` = specific fixed costs of the products chosen + ``common_fixed_share``, ``planned_revenue`` and ``volume`` the totals.
Upgrade: a multi-product analysis saved before has no declared mix; the migration gives it the basis ``quantity``.

Security: Analyst writes analyses, scenarios and steps; the Direction reads and simulates; the Responsible reads the analyses whose ``center_id``
is in his perimeter; a user without a controlling role nothing; every new model has ``company_id`` and its global company rule.
"""

from datetime import date

from .h1_common import AlfaMixin

QUERY_TOLERANCE = 10
YEAR = {"date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31)}
FEB, MAR = ({"date_from": date(2027, month, 1), "date_to": date(2027, month, last)} for month, last in ((2, 28), (3, 31)))
# spec FS-0303 §7: break-even 6,000 units, result 20,000 at 8,000 units
DELTA = {"price_unit": 20.0, "variable_unit": 10.0, "fixed_cost": 60000.0, "volume": 8000.0, "range_min": 4000.0, "range_max": 12000.0}
# spec FS-0304 §7: result 50,000
LEVERS = {"price_unit": 200.0, "variable_unit": 100.0, "fixed_cost": 50000.0, "volume": 1000.0}
# spec FS-0305 §7: product: (price, variable cost)
MIX = {"A": (20.0, 15.0), "B": (10.0, 6.0), "C": (5.0, 2.0)}


class CvrMixin(AlfaMixin):
    """The case «Alfa» of H1 (November 2026) plus the product Delta, sold in 2027."""

    @classmethod
    def _cvr_setup(cls):
        cls._alfa_setup()
        # created here once: a product added to the shared dict by a test would outlive its rollback
        cls.products.update({name: cls._cvr_product(name) for name in ("Delta", *MIX)})

    @classmethod
    def _cvr_product(cls, name):
        return cls.env["product.product"].create({"name": name, "categ_id": cls.families["F3"].id, "company_id": cls.alfa.id})

    @classmethod
    def _cvr(cls, user="analyst", **vals):
        """A manual analysis; `mode` simulation = no derivation of the fixed cost from a center."""
        return cls.env["cmc.cvr.analysis"].with_user(cls.users[user]).create({
            "name": "H2", "company_id": cls.alfa.id, "mode": "simulazione", **YEAR, **vals})

    @classmethod
    def _delta(cls, **vals):
        return cls._cvr(**{"name": "Delta 2027", **DELTA, **vals})

    @classmethod
    def _delta_run(cls, span=FEB, price=20.0, variable=10.0, **vals):
        """A computed run of a month where Delta sold 8,000 units and had 60,000 of specific fixed costs."""
        keys = {"product": "Delta", "center": "F2", "date": span["date_from"]}
        cls._alfa_revenue(8000 * price, quantity=8000, **keys)
        cls._alfa_cost("materials", 8000 * variable, "variable", **keys)
        cls._alfa_cost("moulds", 60000, "fixed", **keys)
        return cls._alfa_run(**{"name": "Delta %s" % span["date_from"], **span, **vals})

    @classmethod
    def _sourced(cls, run, product="Delta", user="analyst", **vals):
        """An analysis created as the user does: the source and the object, no parameter."""
        return cls.env["cmc.cvr.analysis"].with_user(cls.users[user]).create({
            "name": "From the run", "company_id": cls.alfa.id, "source_type": "margin_run", "margin_run_id": run.id,
            "object_type": "product", "product_id": cls.products[product].id, **vals})

    @classmethod
    def _step_function(cls, approve=True):
        """Relevant range 4,000-12,000; up to 12,000 units 60,000 of fixed costs, over them 75,000 (a second shift)."""
        driver = cls.env["cmc.cost.driver"].create({"name": "H2 units", "code": "H2U", "company_id": cls.alfa.id})
        function = cls.env["cmc.cost.function"].create({
            "name": "Delta line", "company_id": cls.alfa.id, "center_id": cls.centers["F2"].id, "driver_id": driver.id, "behavior": "step",
            "range_min": 4000, "range_max": 12000,
            "step_ids": [(0, 0, {"qty_from": 0, "qty_to": 12001, "amount": 60000}), (0, 0, {"qty_from": 12001, "qty_to": 20001, "amount": 75000})]})
        if approve:
            function.with_user(cls.users["controller"]).action_approve()
        return function

    @classmethod
    def _scenario(cls, analysis, name="Scenario", user="analyst", **levers):
        """`levers` = {lever: (mode, input)}."""
        vals = {"name": name, "analysis_id": analysis.id}
        for lever, (mode, figure) in levers.items():
            vals.update({"%s_mode" % lever: mode, "%s_input" % lever: figure})
        return cls.env["cmc.cvr.scenario"].with_user(cls.users[user]).create(vals)

    @classmethod
    def _mix(cls, shares=(60, 30, 10), alt=None, products=None, user="analyst", **vals):
        """A manual multi-product analysis of A, B, C with a declared mix; fixed costs 693,000, planned revenue 5,000,000."""
        lines = []
        for index, (name, (price, variable)) in enumerate((products or MIX).items()):
            line = {"product_id": cls.products[name].id, "price_unit": price, "variable_unit": variable, "mix_pct": shares[index]}
            if alt:
                line["alt_mix_pct"] = alt[index]
            lines.append((0, 0, line))
        return cls._cvr(user, **{
            "name": "Mix", "is_multiproduct": True, "mix_basis": "revenue", "fixed_cost": 693000.0, "planned_revenue": 5000000.0, "line_ids": lines, **vals})

    def _assert_figures(self, record, **expected):
        """`record` is a record or a dict; every figure at the cent."""
        for key, figure in expected.items():
            self.assertAlmostEqual(record[key], figure, places=2, msg=key)

    def _queries(self, call):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        call()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def _assert_same_queries(self, small, big):
        """`big` costs the queries of `small`, whatever the records behind it."""
        small()  # warm: the ormcaches are not what is measured
        budget = self._queries(small) + QUERY_TOLERANCE
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            result = big()
            self.env.flush_all()
        return result
