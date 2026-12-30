"""Shared case «Alfa Srl», November 2026 (spec 03, FS-0301 §7-§8), reusable by the later lots. A plain mixin: no test methods.

  product  family  quantity  price  variable  revenue    variable   1st CM    fixed of the product   2nd CM
  P1       F1      10,000    50     30        500,000    300,000    200,000   60,000                 140,000
  P2       F1       8,000    40     28        320,000    224,000     96,000   40,000                  56,000
  P3       F2       5,000    80     50        400,000    250,000    150,000   70,000                  80,000
Fixed costs of the family: F1 50,000, F2 30,000. Common fixed costs 120,000. Input cost 1,144,000, result 76,000.

Built on top of the figures of the spec (same totals):
- unit variable cost = materials + external work + commissions: P1 20+7+3, P2 18+7+3, P3 35+10+5;
- channel (an analytic plan) on the revenue and variable lines: Retail P1 6,000 / P2 5,000 / P3 2,000 units, Online the rest,
  so the 1st CM is Retail 240,000 and Online 206,000. The Retail lines have the customer «Big Customer», the Online ones none;
- 10,000 of the 70,000 fixed costs of P3 (online advertising) carry the channel Online;
- centers: LINE F1 and LINE F2 hold everything of their products and family, HQ the common costs. 20,000 of the common
  120,000 (a share of the rent) sit on LINE F2, managed by the Responsible: his perimeter must still hide them;
- the fixed costs of a family are lines on ONE product of the family whose nature says "level 2".

CONTRACT of FS-0301 (each test repeats the part it covers)
``cmc.cost.element`` (nature), new fields
- ``cmc_variable_destination`` Selection ``industrial`` / ``commercial`` / ``indirect`` (empty reads as industrial);
- ``cmc_specificity`` Selection ``object`` / ``level_2`` / ``level_3`` / ``common`` (empty = not declared);
- ``cmc_indirect_driver_id`` Many2one ``cmc.cost.driver`` (allocation driver of an indirect variable cost).
``account.analytic.line.cmc_specificity``: same Selection, optional, prevails on the nature.
``res.company.cmc_margin_tolerance`` Float, default 1.00.

``cmc.margin.scheme``: ``name``, ``company_id``, ``active``, ``scheme_type`` ``simple`` / ``evolved``, ``level_1_type_id``,
``level_2_type_id``, ``level_3_type_id`` Many2one ``cmc.cost.object.type``. ValidationError: evolved without level 1, a level after
an empty one, the same type twice. Every company (existing or new) has one simple and one evolved scheme; the evolved one is
product -> product family.

``cmc.margin.run`` (``cmc.run.mixin``): ``name``, ``company_id``, ``currency_id``, ``date_from``, ``date_to``, ``version_id``,
``scheme_id``, ``fact_ids``, ``revenue_total``, ``variable_total``, ``specific_total``, ``common_total``, ``unclassified_total``,
``input_total``, ``result``.
- ``input_total`` is read live on a draft run (§7.1 step 1) and frozen by Compute. ``_cmc_input_total()`` -> float: the cost of the
  span, the figure the classified total is compared with.
- ``result`` = ``revenue_total`` - ``input_total``: the unclassified costs lower it too, no cost is hidden.
- ``warning_message`` Text: the unclassified natures and the indirect variable costs without a driver, with their amounts.
- ``input_warning`` Char: "Source data changed after the confirmation" when a cost OR a revenue of the span changed, center or no
  center; False otherwise. The figures do not move.
- a variable cost is always classified; a fixed cost without a specificity, a fixed cost specific to an object its line does not
  name, a line without behavior and a semi-variable one are ``unclassified``. A level the scheme does not have is common.
``cmc.margin.fact`` (``cmc.run.result.mixin``): ``run_id``, ``company_id``, ``bucket``, ``level``, ``product_id``, ``categ_id``,
``partner_id``, ``center_id``, ``element_id``, ``driver_id``, ``quantity``, ``amount``; how the other keys (channel, area, agent, plan
accounts) are stored is free, the tests read them through the statement and ``_cmc_object_figures``. A level 2 cost has the family
and no product.
``run._cmc_object_figures(dimension, ids)`` -> {id: {quantity, revenue, variable, specific, cm1, cm2}}, zeros for an id without
facts. ``specific`` is the level 1 one, so ``cm2`` is the 2nd CM of the statement (F1: 100,000 and 196,000).

``cmc.margin.statement`` (transient, ``cmc.reclass.mixin``): ``run_id``, ``dimension``, ``group_by`` (optional), ``compare_id``
(another run), ``volume_threshold`` and ``margin_threshold`` (0 = the defaults: median, average CM% of the company).
- a dimension is the ``object_type`` of ``cmc.cost.object.type``; ``_cmc_dimensions()`` -> [(key, label)] of the ones of the
  current company that can be read here.
- ``cmc_reclass_json``: columns ``"<dimension>-<record id>"`` (id 0 = lines without that key), the group after its members; every row
  has ``key``, ``label``, ``kind``, ``values`` and ``total``. Row keys: ``quantity``, ``revenue``, ``variable_industrial``,
  ``variable_commercial``, ``variable_indirect`` (its label names the driver), ``variable``, ``variable_unattributed``, ``cm1``,
  ``cm1_unit``, ``cm1_pct``, ``cm1_share``, then
    simple scheme: ``fixed``, ``result``;
    evolved, dimension of the scheme: ``specific_1``, ``cm2``, ``specific_2``, ``cm3``, ``common``, ``unclassified``, ``result``;
    evolved, any other dimension: ``specific_dimension`` (the specific fixed costs that carry a value of the dimension), ``cm2``,
    ``not_specific`` (all the other fixed costs, common included), ``unclassified``, ``result``.
  The rows of a level above a column have no value on it. ``note`` of the payload: the footnote on the differential analysis.
- with ``compare_id``: columns ``"<column>:compare"`` and ``"<column>:variance"``, and ``total:compare`` / ``total:variance``.
  A variance is the effect on the result (negative = unfavourable); ``row["favourable"]`` = {column or "total": bool}.
- ``action_drill_down(row_key, column_key)`` -> act_window on ``account.analytic.line`` whose lines add up to the figure.
- ``_cmc_ranking()`` -> [{id, name, quantity, cm1, cm1_pct, cm1_unit, cm1_share}] by descending 1st CM.
- ``_cmc_matrix()`` -> {volume_threshold, margin_threshold, rows: [{id, name, quantity, cm1_pct, quadrant}]}, quadrant ``star`` /
  ``push`` / ``reprice`` / ``review``; only the objects sold in the period.

Perimeter (AC-12): the suite gives a Responsible cost centers and jobs, not product families. The reading chosen: he manages the
center of the F2 line, a fact keeps the center of its lines, and he reads the facts of his centers except the common ones. The rows
``common``, ``not_specific``, ``unclassified`` and ``result`` are not in his statement, and the totals of the run are not readable.
"""

from datetime import date

from odoo.tests.common import new_test_user

NOVEMBER = {"date_from": date(2026, 11, 1), "date_to": date(2026, 11, 30)}
NOV_DAY = date(2026, 11, 15)

# product: (family, price, {nature: unit variable cost}, {channel: quantity})
PRODUCTS = {
    "P1": ("F1", 50.0, {"materials": 20.0, "external": 7.0, "commissions": 3.0}, {"retail": 6000.0, "online": 4000.0}),
    "P2": ("F1", 40.0, {"materials": 18.0, "external": 7.0, "commissions": 3.0}, {"retail": 5000.0, "online": 3000.0}),
    "P3": ("F2", 80.0, {"materials": 35.0, "external": 10.0, "commissions": 5.0}, {"retail": 2000.0, "online": 3000.0}),
}
# (nature, product or None, center, amount, channel or None)
FIXED = (
    ("moulds", "P1", "F1", 45000.0, None),
    ("advertising", "P1", "F1", 15000.0, None),
    ("moulds", "P2", "F1", 30000.0, None),
    ("advertising", "P2", "F1", 10000.0, None),
    ("moulds", "P3", "F2", 50000.0, None),
    ("advertising", "P3", "F2", 10000.0, None),
    ("advertising", "P3", "F2", 10000.0, "online"),
    ("line_manager", "P1", "F1", 50000.0, None),
    ("fairs", "P3", "F2", 30000.0, None),
    ("administration", None, "HQ", 100000.0, None),
    ("rent", None, "F2", 20000.0, None),
)
NATURES = {
    "materials": {"cmc_variable_destination": "industrial"},
    "external": {"cmc_variable_destination": "industrial"},
    "commissions": {"cmc_variable_destination": "commercial"},
    "energy": {"cmc_variable_destination": "indirect"},
    "moulds": {"cmc_specificity": "object"},
    "advertising": {"cmc_specificity": "object"},
    "line_manager": {"cmc_specificity": "level_2"},
    "fairs": {"cmc_specificity": "level_2"},
    "administration": {"cmc_specificity": "common"},
    "rent": {"cmc_specificity": "common"},
    "misc": {},
}


class AlfaMixin:
    @classmethod
    def _alfa_setup(cls):
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.alfa = cls.env["res.company"].create({"name": "Alfa Srl H1", "currency_id": eur.id})
        cls.env.user.company_ids += cls.alfa
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.alfa.ids))
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda plan: plan._column_name() == "account_id")[:1]
        cls.channel_plan = cls.env["account.analytic.plan"].create({"name": "H1 Channels"})
        cls.channel_column = cls.channel_plan._column_name()
        cls.centers = {
            code: cls.env["account.analytic.account"].create({
                "name": "H1 %s" % code, "code": code, "plan_id": cls.plan.id, "company_id": cls.alfa.id, "cmc_center_type": "final"})
            for code in ("F1", "F2", "HQ")
        }
        cls.channels = {
            code: cls.env["account.analytic.account"].create({"name": "H1 %s" % code, "plan_id": cls.channel_plan.id, "company_id": cls.alfa.id})
            for code in ("retail", "online")
        }
        cls._alfa_object_type("channel", source="plan", plan_id=cls.channel_plan.id)
        cls.natures = {
            code: cls.env["cmc.cost.element"].create({"name": "H1 %s" % code, "code": "H1_%s" % code.upper(), "company_id": cls.alfa.id, **vals})
            for code, vals in NATURES.items()
        }
        cls.families = {code: cls.env["product.category"].create({"name": "H1 %s" % code}) for code in ("F1", "F2", "F3")}
        cls.products = {
            code: cls.env["product.product"].create({"name": code, "categ_id": cls.families[family].id, "company_id": cls.alfa.id})
            for code, (family, *_rest) in PRODUCTS.items()
        }
        cls.products["P4"] = cls.env["product.product"].create({"name": "P4", "categ_id": cls.families["F3"].id, "company_id": cls.alfa.id})
        cls.customer = cls.env["res.partner"].create({"name": "H1 Big Customer"})
        for code, (family, price, unit_costs, quantities) in PRODUCTS.items():
            for channel, quantity in quantities.items():
                keys = {"product": code, "center": family, "channel": channel, "partner_id": cls.customer.id if channel == "retail" else False}
                cls._alfa_revenue(quantity * price, quantity=quantity, **keys)
                for nature, unit_cost in unit_costs.items():
                    cls._alfa_cost(nature, quantity * unit_cost, "variable", **keys)
        for nature, product, center, amount, channel in FIXED:
            cls._alfa_cost(nature, amount, "fixed", product=product, center=center, channel=channel)
        cls.users = {
            role: cls._alfa_user("h1_%s" % role, "base.group_user,cmc_base.group_cmc_%s" % group)
            for role, group in (("controller", "manager"), ("analyst", "user"), ("direction", "direction"), ("responsible", "responsible"))
        }
        cls.users["outsider"] = cls._alfa_user("h1_outsider", "base.group_user")
        cls.centers["F2"].cmc_manager_id = cls.users["responsible"]

    @classmethod
    def _alfa_user(cls, login, groups, company=None):
        company = company or cls.alfa
        return new_test_user(cls.env, login, groups, lang="en_US", company_id=company.id, company_ids=[(6, 0, company.ids)])

    @classmethod
    def _alfa_object_type(cls, object_type, **vals):
        """The type of the company, whether or not the module loaded it with the company."""
        ObjectType = cls.env["cmc.cost.object.type"].with_context(active_test=False)
        found = ObjectType.search([("company_id", "=", cls.alfa.id), ("object_type", "=", object_type)])
        if found:
            found.write({"active": True, **vals})
            return found
        return ObjectType.create({"company_id": cls.alfa.id, "object_type": object_type, **vals})

    @classmethod
    def _alfa_line(cls, amount, product=None, center=None, channel=None, **vals):
        """A line in the sign of the analytic accounting: a cost is negative (AD-005)."""
        return cls.env["account.analytic.line"].create({
            "name": "H1 line", "company_id": cls.alfa.id, "date": NOV_DAY, "amount": amount,
            "product_id": cls.products[product].id if product else False,
            "account_id": cls.centers[center].id if center else False,
            cls.channel_column: cls.channels[channel].id if channel else False,
            **vals,
        })

    @classmethod
    def _alfa_cost(cls, nature, amount, behavior, **vals):
        return cls._alfa_line(-amount, cmc_behavior=behavior, cmc_cost_element_id=cls.natures[nature].id if nature else False, **vals)

    @classmethod
    def _alfa_revenue(cls, amount, quantity=0.0, **vals):
        return cls._alfa_line(amount, unit_amount=quantity, **vals)

    @classmethod
    def _alfa_energy(cls, hours=None, amount=9000.0):
        """AC-15: indirect energy; `hours` = {product: machine hours}, None = the nature has no driver."""
        if hours is not None:
            cls.machine_hours = cls.env["cmc.cost.driver"].create({"name": "Machine hours", "code": "H1_MH", "company_id": cls.alfa.id})
            cls.natures["energy"].cmc_indirect_driver_id = cls.machine_hours
            for product, quantity in hours.items():
                cls.env["cmc.measure.quantity"].create({
                    "driver_id": cls.machine_hours.id, "company_id": cls.alfa.id, "date": NOVEMBER["date_from"], "quantity": quantity, "note": "meter",
                    "cost_object_id": cls.env["cmc.cost.object"]._cmc_ensure_objects(cls.products[product], cls.alfa, "product").id})
        return cls._alfa_cost("energy", amount, "variable", center="HQ")

    @classmethod
    def _alfa_scheme(cls, scheme_type):
        return cls.env["cmc.margin.scheme"].search([("company_id", "=", cls.alfa.id), ("scheme_type", "=", scheme_type)], limit=1)

    @classmethod
    def _alfa_run(cls, scheme_type="evolved", compute=True, user="analyst", **vals):
        run = cls.env["cmc.margin.run"].with_user(cls.users[user]).create({
            "name": "Alfa November 2026", "company_id": cls.alfa.id, "scheme_id": cls._alfa_scheme(scheme_type).id, **NOVEMBER, **vals})
        if compute:
            run.action_compute()
        return run

    @classmethod
    def _alfa_statement(cls, run, dimension="product", user="direction", **vals):
        return cls.env["cmc.margin.statement"].with_user(cls.users[user]).create({"run_id": run.id, "dimension": dimension, **vals})

    @classmethod
    def _alfa_column(cls, code):
        if code in cls.products:
            return "product-%s" % cls.products[code].id
        if code in cls.families:
            return "product_family-%s" % cls.families[code].id
        return "channel-%s" % cls.channels[code].id

    @staticmethod
    def _alfa_rows(statement):
        return {row["key"]: row for row in statement.cmc_reclass_json["rows"]}

    def _assert_row(self, rows, key, expected, total=None, places=2):
        """`expected` = {code of the object: figure}; a missing cell is a zero."""
        values = rows[key]["values"] or {}
        for code, figure in expected.items():
            self.assertAlmostEqual(values.get(self._alfa_column(code)) or 0.0, figure, places=places, msg="%s of %s" % (key, code))
        if total is not None:
            self.assertAlmostEqual(rows[key]["total"], total, places=places, msg="total of %s" % key)

    def _assert_totals(self, record, **expected):
        for fname, figure in expected.items():
            self.assertAlmostEqual(record[fname], figure, places=2, msg=fname)

    def _assert_refused(self, exception, call, *texts):
        """`call` raises `exception` with every text in its message (assertRaisesRegex takes no savepoint in Odoo)."""
        with self.assertRaises(exception) as caught:
            call()
        for text in texts:
            self.assertIn(text, str(caught.exception))
