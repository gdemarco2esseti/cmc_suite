"""Shared case «Beta Srl», March and April 2026 (spec 03, FS-0302 §7-§8), and CONTRACT of the bridge. A plain mixin: no test methods.

One product: price 50, variable industrial cost 30 a unit, fixed industrial costs 100,000 a month, other fixed costs 50,000 a month.
Fixed coefficient on the actual production of the month, FIFO.

  month   produced  sold    closing  coefficient  direct result  full result  suspended  released
  March   10,000     8,000  2,000    10.00        10,000         30,000       20,000     0
  April    8,000    10,000  0        12.50        50,000         30,000       0          20,000
  both    18,000    18,000                        60,000         60,000

Every figure comes from the real engines: analytic lines and measures -> closing -> costing run -> inventory valuation on one side,
analytic lines -> margin run on the other. No result is typed.

CONTRACT of FS-0302 - module ``cmc_full_costing_margin`` (auto_install, depends ``cmc_direct_costing`` + ``cmc_full_costing``)

``cmc.costing.reconciliation`` (``cmc.run.mixin``, ``_check_company_auto``)
- inputs: ``name`` (has a default), ``company_id``, ``date_from``, ``date_to``, ``version_id`` (empty = Actual), ``margin_run_id`` Many2one
  ``cmc.margin.run``, ``valuation_id`` Many2one ``cmc.inventory.valuation`` (both ``check_company``). The last two are proposed from company, dates and version as
  soon as the record exists (stored computed, editable): the last COMPUTED one of exactly that perimeter, the valuation at the industrial
  level. Changing the period proposes again; an empty one is proposed again by Compute. They are not required in the database:
  Compute is what refuses.
- ``costing_run_id`` and ``flow_criterion``: read from the valuation.
- outputs, frozen by Compute: ``direct_result``, ``full_result``, ``suspended_fixed``, ``released_fixed``, ``unused_capacity``,
  ``unexplained_difference``; ``line_ids``.
- ``header_text`` Char, on a draft too: "<flow> · coefficient on <basis>", basis "actual production" or "practical capacity".

Where the figures come from: two sources, never one from the other
- ``full_result`` = row ``result`` of ``cmc.income.statement._cmc_statement(valuation, "full")``.
- ``direct_result`` = ``margin_run.result`` + closing - opening inventories at variable cost. The margin run reads the costs BOOKED in the
  period, those of the units produced: its own result of March is -50,000, not 10,000.
- ``suspended_fixed`` / ``released_fixed`` = closing / opening inventories, industrial - variable cost. Both are positive figures.
- ``unexplained_difference`` = full_result - (direct_result + suspended_fixed - released_fixed).
- ``unused_capacity`` = ``costing_run.unabsorbed_cost``. INFORMATIVE, it is not a term of the sum: the direct result already bears all
  the fixed costs of the period, the idle ones included, and the suspended ones shrink with the lower coefficient.

``cmc.costing.reconciliation.line`` (``cmc.run.result.mixin``), one per product of the valuation: ``reconciliation_id``, ``company_id``,
``product_id``, ``opening_quantity``, ``produced_quantity``, ``sold_quantity``, ``closing_quantity``, ``opening_variable``,
``opening_industrial``, ``closing_variable``, ``closing_industrial``, ``released_fixed``, ``suspended_fixed``, ``difference`` (the part of
the unexplained difference of the product: its revenue and its variable INDUSTRIAL cost in the two sources).

Compute, checks in this order (all UserError, the run stays in draft without lines)
1. perimeter of what is chosen: "The runs must refer to the same period and the same version". The version of a source is its
   ``_cmc_run_version()`` (a valuation has none: a costing run reads actual costs only);
2. state, the direct costing first: "The computed direct costing run of March 2026 (Actual) is missing" / "The computed full costing run of March 2026 (Actual) is
   missing"; a source in draft and a valuation that is not at the industrial level are missing ones;
3. "Unexplained difference of <amount>" above ``company.cmc_margin_tolerance``, with the products that differ and only those; what
   belongs to no product is listed as "Not on a product".
Compute records the usage of the margin run and of the valuation (AD-002). The Italian texts are the ones of the spec.

``cmc.costing.reconciliation.statement`` (transient, ``cmc.reclass.mixin``): ``reconciliation_ids`` Many2many, ``statement_type``
``reconciliation`` / ``contribution``. Columns = the periods in order, key ``str(reconciliation.id)``; ``total`` = the cumulated view.
Every row has ``key``, ``label``, ``kind``, ``values``, ``total``. Creating or reading it with a draft reconciliation, with periods that
overlap or with several companies is a UserError. The subtitle of the payload carries ``header_text``.
- reconciliation: ``direct_result``, ``suspended_fixed``, ``released_fixed``, ``full_result``, ``unexplained_difference``,
  ``opening_variable``, ``opening_industrial``, ``closing_variable``, ``closing_industrial`` (cumulated: opening of the first period, closing
  of the last), ``unused_capacity`` (kind ``info``, when there is some), ``odoo_value`` and ``odoo_difference`` = closing industrial - Odoo
  (kind ``info``, only when ``cmc_full_costing_stock`` gives ``odoo_value`` to the valuation).
- contribution: ``revenue``, ``variable_production``, ``inventory_change`` (opening - closing at variable cost: negative when the stock
  grows), ``variable_sold``, ``variable_commercial`` (when there is some: it never enters the inventories), ``contribution``, ``fixed`` (all
  the other costs), ``result`` = direct_result.

Roles: Analyst computes, Controller confirms, Direction reads (the "Contabile" of the spec has no group in the suite: he reads with the
Direction one). A Responsible has no access: every figure is a result of the company.
"""

from calendar import monthrange
from datetime import date
from types import SimpleNamespace

from odoo.exceptions import UserError
from odoo.tests.common import new_test_user

FEBRUARY, MARCH, APRIL = 2, 3, 4
CAPACITY = 12500.0
FIXED_INDUSTRIAL, FIXED_OTHER = 100000.0, 50000.0
NATURES = {
    "materials": {"cmc_economic_class": "materials", "cmc_variable_destination": "industrial"},
    "commissions": {"cmc_variable_destination": "commercial"},
    "plant": {"cmc_specificity": "common"},
    "administration": {"cmc_specificity": "common"},
}
ROLES = {
    "controller": "base.group_user,cmc_base.group_cmc_manager", "analyst": "base.group_user,cmc_base.group_cmc_user",
    "direction": "base.group_user,cmc_base.group_cmc_direction", "responsible": "base.group_user,cmc_base.group_cmc_responsible",
    "outsider": "base.group_user",
}


def span(month):
    return {"date_from": date(2026, month, 1), "date_to": date(2026, month, monthrange(2026, month)[1])}


class BetaMixin:
    @classmethod
    def _beta_setup(cls):
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda plan: plan._column_name() == "account_id")[:1]
        cls.beta = cls._beta_company("Beta Srl H5", "h5")
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.beta.company.ids))

    @classmethod
    def _beta_company(cls, name, login):
        """A company ready to book: one productive center with one pool on the units produced, one period center, one product."""
        company = cls.env["res.company"].create({"name": name, "currency_id": cls.env.ref("base.EUR").id})
        cls.env.user.company_ids += company
        case = SimpleNamespace(company=company, products={}, prices={})
        case.plant, case.office = cls.env["account.analytic.account"].create([
            {"name": "%s plant" % name, "code": "PLANT", "plan_id": cls.plan.id, "company_id": company.id, "cmc_center_type": "final"},
            {"name": "%s office" % name, "code": "OFFICE", "plan_id": cls.plan.id, "company_id": company.id, "cmc_is_period": True},
        ])
        case.natures = {
            code: cls.env["cmc.cost.element"].create({"name": "H5 %s" % code, "code": "H5_%s" % code.upper(), "company_id": company.id, **vals})
            for code, vals in NATURES.items()
        }
        case.measures = {
            code: cls.env["cmc.cost.driver"].create({"name": "H5 %s" % code, "code": "H5_%s" % code.upper(), "company_id": company.id, "measure_kind": "statistical"})
            for code in ("produced", "sold")
        }
        case.pool = cls.env["cmc.cost.pool"].create({
            "name": "Plant", "center_id": case.plant.id, "driver_id": case.measures["produced"].id, "company_id": company.id, "date_from": date(2026, 1, 1),
            "criterion": "cause_effect", "rationale": "One line, one pace.", "reference_capacity": "actual",
            "capacity_rationale": "The company reads the cost of the volume it made.", "monthly_capacity": CAPACITY})
        cls.env["cmc.cost.configuration"]._cmc_default_for(company).period_center_ids = case.office
        case.users = {
            role: new_test_user(cls.env, "%s_%s" % (login, role), groups, lang="en_US", company_id=company.id, company_ids=[(6, 0, company.ids)])
            for role, groups in ROLES.items()
        }
        cls._beta_product("BETA-01", 50.0, 30.0, case)
        return case

    @classmethod
    def _beta_product(cls, code, price, variable, case=None):
        case = case or cls.beta
        case.products[code] = cls.env["product.product"].create({"name": code, "company_id": case.company.id})
        case.prices[code] = (price, variable)
        return case.products[code]

    @classmethod
    def _beta_as(cls, role, case=None):
        case = case or cls.beta
        return cls.env(user=case.users[role].id, context=dict(cls.env.context, allowed_company_ids=case.company.ids))

    # ---- what the company books ---------------------------------------------

    @classmethod
    def _beta_object(cls, code, case=None):
        case = case or cls.beta
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(case.products[code], case.company, "product")

    @classmethod
    def _beta_line(cls, month, amount, center=None, product=None, case=None, **vals):
        """A line in the sign of the analytic accounting (AD-005). The margin run reads the product, full costing the cost object."""
        case = case or cls.beta
        return cls.env["account.analytic.line"].create({
            "name": "H5 line", "company_id": case.company.id, "date": date(2026, month, 15), "amount": amount, "account_id": center.id if center else False,
            "product_id": case.products[product].id if product else False, "cmc_cost_object_id": cls._beta_object(product, case).id if product else False, **vals})

    @classmethod
    def _beta_revenue(cls, month, amount, product="BETA-01", quantity=0.0, case=None):
        case = case or cls.beta
        return cls._beta_line(month, amount, case.office, product, case, unit_amount=quantity)

    @classmethod
    def _beta_book(cls, month, volumes, case=None):
        """`volumes` = {product: (produced, sold)}: the costs of what is produced, the revenue of what is sold, the fixed costs."""
        case = case or cls.beta
        if not isinstance(volumes, dict):
            volumes = {"BETA-01": volumes}
        for code, (produced, sold) in volumes.items():
            price, variable = case.prices[code]
            if produced:
                cls._beta_line(month, -produced * variable, case.plant, code, case, cmc_behavior="variable", cmc_directness="direct",
                               cmc_cost_element_id=case.natures["materials"].id)
            cls._beta_revenue(month, sold * price, code, sold, case)
            for measure, quantity, center in (("produced", produced, case.plant), ("sold", sold, None)):
                if not quantity:
                    continue
                cls.env["cmc.measure.quantity"].create({
                    "driver_id": case.measures[measure].id, "company_id": case.company.id, "date": date(2026, month, 1), "quantity": quantity, "note": "test",
                    "center_id": center.id if center else False, "cost_object_id": cls._beta_object(code, case).id})
        for nature, center, amount in (("plant", case.plant, FIXED_INDUSTRIAL), ("administration", case.office, FIXED_OTHER)):
            cls._beta_line(month, -amount, center, case=case, cmc_behavior="fixed", cmc_cost_element_id=case.natures[nature].id)

    # ---- the two sources ----------------------------------------------------

    @classmethod
    def _beta_costing(cls, month, compute=True, case=None, **vals):
        case = case or cls.beta
        closing = cls._beta_as("analyst", case)["cmc.closing.run"].create({
            "name": "H5 closing", "company_id": case.company.id, "method": "direct", **span(month)})
        closing.action_compute()
        costing = cls._beta_as("analyst", case)["cmc.costing.run"].create({
            "name": "FC-2026-%02d" % month, "company_id": case.company.id, "closing_run_id": closing.id, "base": "pools", "prime_cost_source": "actual",
            "produced_measure_id": case.measures["produced"].id, "sold_measure_id": case.measures["sold"].id, **span(month), **vals})
        if compute:
            costing.action_compute()
        return costing

    @classmethod
    def _beta_valuation(cls, costing, compute=True, **vals):
        valuation = costing.env["cmc.inventory.valuation"].create({"name": costing.name, "costing_run_id": costing.id, "company_id": costing.company_id.id, **vals})
        if compute:
            valuation.action_compute()
        return valuation

    @classmethod
    def _beta_margin(cls, month, compute=True, case=None, **vals):
        case = case or cls.beta
        scheme = cls.env["cmc.margin.scheme"].search([("company_id", "=", case.company.id), ("scheme_type", "=", "simple")], limit=1)
        margin = cls._beta_as("analyst", case)["cmc.margin.run"].create({
            "name": "DC-2026-%02d" % month, "company_id": case.company.id, "scheme_id": scheme.id, **span(month), **vals})
        if compute:
            margin.action_compute()
        return margin

    @classmethod
    def _beta_sources(cls, month, volumes, case=None, capacity="pool", **valuation_vals):
        """Book the month and compute its two sources."""
        cls._beta_book(month, volumes, case)
        valuation = cls._beta_valuation(cls._beta_costing(month, case=case, capacity_reference=capacity), **valuation_vals)
        return SimpleNamespace(valuation=valuation, costing=valuation.costing_run_id, margin=cls._beta_margin(month, case=case))

    # ---- the reconciliation -------------------------------------------------

    @classmethod
    def _beta_reconciliation(cls, month, compute=True, case=None, user="analyst", **vals):
        case = case or cls.beta
        reconciliation = cls._beta_as(user, case)["cmc.costing.reconciliation"].create({"company_id": case.company.id, **span(month), **vals})
        if compute:
            reconciliation.action_compute()
        return reconciliation

    @classmethod
    def _beta_march(cls, **vals):
        cls._beta_sources(MARCH, (10000, 8000), **vals)
        return cls._beta_reconciliation(MARCH)

    @classmethod
    def _beta_april(cls, **vals):
        cls._beta_sources(APRIL, (8000, 10000), **vals)
        return cls._beta_reconciliation(APRIL)

    @classmethod
    def _beta_statement(cls, reconciliations, statement_type="reconciliation", user="direction"):
        return cls._beta_as(user)["cmc.costing.reconciliation.statement"].create({
            "reconciliation_ids": [(6, 0, reconciliations.ids)], "statement_type": statement_type})

    @classmethod
    def _beta_rows(cls, reconciliations, statement_type="reconciliation", user="direction"):
        return {row["key"]: row for row in cls._beta_statement(reconciliations, statement_type, user).cmc_reclass_json["rows"]}

    def _assert_figures(self, record, **expected):
        for fname, figure in expected.items():
            self.assertAlmostEqual(record[fname], figure, places=2, msg=fname)

    def _assert_totals(self, rows, **expected):
        for key, figure in expected.items():
            self.assertAlmostEqual(rows[key]["total"], figure, places=2, msg=key)

    def _assert_refused(self, call, *texts, absent=()):
        """`call` raises a UserError with every text in its message (assertRaisesRegex takes no savepoint in Odoo)."""
        with self.assertRaises(UserError) as caught:
            call()
        for text in texts:
            self.assertIn(text, str(caught.exception))
        for text in absent:
            self.assertNotIn(text, str(caught.exception))
