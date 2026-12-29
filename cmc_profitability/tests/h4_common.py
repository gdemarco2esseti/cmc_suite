"""Lot H4 (FS-0312) - fixture and CONTRACT of the layered profitability of customers, channels, areas and agents.

Source: docs/specifiche-2026-12/03_direct_costing_cvr_decisioni.md, FS-0312 (sections 7, 10, 11); plan
docs/plans/2026-12-29-fase2-03-direct-costing.md (lot H4). ``cmc.profit.run`` and its results are extended in place; the
engine keeps reading revenue from the general ledger. Everything not named here stays as in ``common.py``.

SIGNS (AD-112, unchanged): stored amounts are natural, revenue positive and costs NEGATIVE; margins are signed sums;
percentages and rates are positive. The spec prints costs as positive figures.

1. LAYERS
Customer row ``cmc.profit.customer`` (no channel cost any more):
  product_margin (M2, as today) + ``distribution_cost`` (NEW) = ``distribution_margin`` (NEW)
  + ``service_cost`` (NEW) = served_margin = customer_profit (the customer margin of the spec).
  ``cost_to_serve`` = distribution_cost + service_cost. ``channel_cost`` stays on the model for the runs computed before
  this lot and is 0 on the new ones. ``customer_margin_pct`` (NEW) = customer_profit / revenue x 100 (0 without revenue).
  ``economic_profit`` = customer_profit + capital_charge (the net contribution of the spec).
  ``net_margin_pct`` stays the PRODUCT margin %, the axis of the matrix.
``cmc.abc.activity.cmc_profit_layer`` (NEW): ``distribution`` / ``service``. The cost an activity sends to a customer object
  is distribution when its layer says so, service in every other case (empty = as today, everything in the service layer).
Channel row ``cmc.profit.channel``: served_margin (sum of its customers), channel_cost (the WHOLE cost of the channel
  object, also when no customer of the channel sold: the row then has revenue 0), channel_margin.
``area_ids`` -> ``cmc.profit.area`` and ``agent_ids`` -> ``cmc.profit.agent`` (NEW result models, in ``_cmc_result_fields``,
  company rule like the others): revenue, variable_cost, product_sustaining_cost, product_margin, distribution_cost,
  distribution_margin, service_cost, cost_to_serve, served_margin, capital_charge, economic_profit.
  - Area key: ``country_state_id`` (with its ``country_id``) when the customer has a state, else ``country_id`` alone, else none.
  - Agent key: ``salesperson_id`` (``move_id.invoice_user_id``, the grain of the facts). The customer-level amounts
    (off-invoice, cost to serve, capital charge) follow the revenue of the customer per agent (largest remainder); a
    customer without revenue goes to the row without agent.
  - No channel or business-sustaining cost on these rows. Sum of any dimension = sum of the customers.
Customer rows also freeze ``country_id``, ``country_state_id`` and ``salesperson_ids`` (M2m res.users).

2. HEADER AND STATEMENT
New stored outputs of the run (declared in ``_cmc_output_fields``): ``distribution_cost_total``, ``service_cost_total``,
  ``supplier_activity_total`` (ABC cost of the supplier objects, negative), ``reconciled_profit``, ``service_cost_source``,
  ``service_cost_method``, ``compute_warning``.
operating_profit = sum of customer_profit (row without customer included) + channel_cost_total + business_sustaining_cost.
``reconciled_profit`` = operating_profit + supplier_activity_total + unassigned_cost, i.e. ALWAYS contribution_total +
  ledger_cost: a cost entered and not assigned by any layer is its own row, never hidden in another one. operating_profit itself
  does not contain it.
``run._cmc_layered_statement()`` -> ordered list of {"key", "amount"}: revenue, off_invoice, variable_cost, product_sustaining,
  product_margin, distribution_cost, distribution_margin, service_cost, customer_margin, channel_cost,
  business_sustaining_cost, operating_profit, capital_charge, economic_profit, supplier_activity, unassigned_cost,
  reconciled_profit. It is derived from the stored header and checks the read access of the run: on a run computed before this
  lot the customer margin still excludes the channel cost, which is counted once.

3. SOURCE OF THE SERVICE COSTS
``service_pool_ids`` (NEW input, in ``_cmc_input_fields``) -> ``cmc.profit.service.pool`` (run line mixin): ``driver_id``
  (cmc.cost.driver), ``layer`` (distribution / service), ``center_ids`` (cost centers: the pool is their ledger cost in the span).
  The pool is spread (largest remainder) on the customers by the Actual ``cmc.measure.quantity`` of the driver on the customer
  cost objects in the span. That is where cmc_sale already loads the number of orders. A center in two pools -> UserError.
``service_cost_source``: ``abc`` with an ABC run (it wins: the pools are then ignored), else ``drivers``, else ``none``.
``service_cost_method`` (frozen text, shown in the header of the form):
  abc -> "Service costs from the ABC run <name>";
  drivers -> "Service costs from simplified drivers (<driver name>, <driver name>), not from ABC";
  none -> UserError "The source of the service costs is missing", unless the input ``without_service_costs`` is set:
  then "Without service costs: product margins only", with the same warning in ``compute_warning``.
``booked_variable_cost``: variable product cost of the cost base that the source did not read. When not zero,
  ``reconciled_profit`` = revenue kept + ledger_cost and the statement has the row ``variable_cost_adjustment``
  (standard less booked); ``variable_cost_method`` says which of the two applies.
Conservation (UserError, nothing written): cost assigned to the customers = cost of the source.
  - abc: the source is the cost of the activities WITH a ``cmc_profit_layer`` (net of what one of them passes to another), the
    assigned cost is what they send to customer objects. Activities without a layer are not checked (nothing changes for who
    configures nothing). - drivers: the source is each pool.
  "The service costs assigned (X) do not match the costs of the period (Y): difference Z", absolute amounts.

4. CURVE, MATRIX, LABEL
``cumulative_profit_pct`` of the CUSTOMERS = cumulative_profit / operating_profit x 100 (0 when operating_profit <= 0); whale_total,
  whale_peak and the product curve are unchanged.
``run._cmc_whale_points()`` -> list of dicts ``partner_id`` (id or False), ``cumulative_profit``, ``pct``, ``caution_label``: the ranked
  customers, then the arrival point (partner_id False) = operating profit, 100%.
Quadrant keys stay (passive / carriage / bargain / aggressive), labels start with Passive / Savvy / Cheap / Aggressive.
  A customer without revenue and with a cost to serve is ``aggressive``.
``res.partner.cmc_caution_label`` (NEW): none (default) / new / prestige / strategic / learning; written by
  ``cmc_base.group_cmc_user`` only (AccessError otherwise, even for who may edit contacts). Frozen on the customer row as
  ``caution_label``; ``caution_hint`` (Char, on the row) for ``new`` says to judge the customer over its life cycle.

5. PERIMETER
``cmc.responsibility.center`` (NEW M2m): ``profit_channel_ids`` (cmc.attribute.value), ``profit_country_ids``, ``profit_state_ids``,
  ``profit_salesperson_ids``. ``res.users`` (NEW computed, sudo): ``cmc_perimeter_channel_ids``, ``cmc_perimeter_country_ids``,
  ``cmc_perimeter_state_ids``, ``cmc_perimeter_salesperson_ids`` from the responsibility centers he owns; a write on those
  fields calls ``_cmc_perimeter_reset()``.
``group_cmc_responsible`` reads ``cmc.profit.customer`` (channel, country, state or agent of the row in the perimeter) and
  ``cmc.profit.channel`` / ``area`` / ``agent`` (own key in the perimeter), nothing else: no access to the run, facts, products.
  ``cumulative_profit`` and ``cumulative_profit_pct`` have ``groups="cmc_base.group_cmc_direction"``: dividing one by the other gives the
  operating profit of the company. Direction and above keep reading everything.

FIXTURE (company A of ProfitCase, year 2026; the WP09 fixture lives in 2027 and does not interfere)
  customer  channel     area      agent  revenue  variable  orders  deliveries  calls  receivable
  C1        Direct      Milan     1      400,000  240,000    8      12          10      75,000
  C2        Direct      Rome      1      300,000  195,000    9      16          15      62,500
  C3        Direct      Milan     2      250,000  150,000   13      32          30     100,000
  C4        E-commerce  Rome      2      150,000  105,000   12      18          25      50,000
  C5        E-commerce  CH        2      100,000   70,000   13      22          20      37,500
  Ledger: ORD 55,000, DEL 100,000 (distribution 155,000), SRV 100,000, CHN 55,000 (30,000 + 25,000), GEN 50,000 = 360,000.
  Every driver unit costs 1,000. Capital rate 8% on twelve months -> 6,000 / 5,000 / 8,000 / 4,000 / 3,000.
What the contract adds is set CONDITIONALLY: ``setUpClass`` never crashes on it, each test names the missing piece.
"""

from datetime import date

from odoo import Command
from odoo.tests.common import new_test_user

from .common import ProfitCase

Y_FROM, Y_DAY, Y_TO = date(2026, 1, 1), date(2026, 6, 15), date(2026, 12, 31)

# code: (channel, area, agent, product, units sold @100, orders, deliveries, calls, receivable)
CUSTOMERS = {
    "C1": ("direct", "milan", 1, "PA", 4000, 8, 12, 10, 75000.0),
    "C2": ("direct", "rome", 1, "PB", 3000, 9, 16, 15, 62500.0),
    "C3": ("direct", "milan", 2, "PA", 2500, 13, 32, 30, 100000.0),
    "C4": ("ecommerce", "rome", 2, "PC", 1500, 12, 18, 25, 50000.0),
    "C5": ("ecommerce", "swiss", 2, "PC", 1000, 13, 22, 20, 37500.0),
}
VARIABLE_COST = {"PA": 60.0, "PB": 65.0, "PC": 70.0}
LEDGER = {"ORD": 55000, "DEL": 100000, "SRV": 100000, "CHN": 55000, "GEN": 50000}


class H4Case(ProfitCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._h4_dimensions()
        cls._h4_users()
        cls._h4_standard_costs()
        cls.centers = {}
        for code, cost in LEDGER.items():
            cls.centers[code] = cls._center("H4 %s" % code)
            cls._cost(cls.centers[code], cost, day=Y_DAY)
        cls._h4_drivers()
        cls._h4_sales()
        cls._h4_activities()
        cls.h4_abc = cls._h4_abc_run("ABC-2026")

    # ---- fixture ------------------------------------------------------------

    @classmethod
    def _h4_dimensions(cls):
        attribute = cls.env.ref("cmc_base.cmc_attribute_channel")
        Value = cls.env["cmc.attribute.value"]
        cls.direct = Value.create({"attribute_id": attribute.id, "name": "H4 Direct", "code": "H4DIR"})
        cls.ecommerce = Value.create({"attribute_id": attribute.id, "name": "H4 E-commerce", "code": "H4ECO"})
        cls.italy, cls.switzerland = cls.env.ref("base.it"), cls.env.ref("base.ch")
        cls.milan, cls.rome = cls.env.ref("base.state_it_mi"), cls.env.ref("base.state_it_rm")
        areas = {
            "milan": {"country_id": cls.italy.id, "state_id": cls.milan.id},
            "rome": {"country_id": cls.italy.id, "state_id": cls.rome.id},
            "swiss": {"country_id": cls.switzerland.id},
        }
        cls.partners = {
            code: cls.env["res.partner"].create({
                "name": "H4 %s" % code, "is_company": True, **areas[area],
                "cmc_attribute_value_ids": [Command.set(getattr(cls, channel).ids)],
            })
            for code, (channel, area, *_rest) in CUSTOMERS.items()
        }
        cls.customer_objects = {code: cls._h4_customer_object(partner) for code, partner in cls.partners.items()}
        cls.channel_objects = cls.env["cmc.cost.object"]._cmc_ensure_objects(
            cls.direct | cls.ecommerce, company=cls.company, object_type="channel")

    @classmethod
    def _h4_customer_object(cls, partner):
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(partner, company=cls.company, object_type="customer")

    @classmethod
    def _h4_users(cls):
        cls.agents = {1: cls.salesperson_1, 2: cls.salesperson_2}
        cls.direction_user = cls._h4_user("h4_direction", "cmc_base.group_cmc_direction")
        cls.responsible = cls._h4_user("h4_responsible", "cmc_base.group_cmc_responsible")

    @classmethod
    def _h4_user(cls, login, *groups):
        return new_test_user(cls.env, login=login, groups=",".join(("base.group_user", *groups)),
                             company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)])

    @classmethod
    def _h4_standard_costs(cls):
        cls.products = {code: cls.env["product.product"].create({"name": "H4 %s" % code, "list_price": 100.0}) for code in VARIABLE_COST}
        cls.h4_version = cls.env["cmc.plan.version"].create({
            "name": "H4 standard 2026", "version_type": "budget", "company_id": cls.company.id, "date_from": Y_FROM, "date_to": Y_TO,
        })
        Object = cls.env["cmc.cost.object"]
        cls.env["cmc.rate"]._cmc_publish(cls.h4_version, [
            {"holder": Object._cmc_ensure_objects(cls.products[code], company=cls.company), "driver": cls.units,
             "component": component, "date": date(2026, 6, 1), "value": value}
            for code, value in VARIABLE_COST.items() for component in ("variable", "total")
        ])
        cls.h4_version.action_approve()

    @classmethod
    def _h4_drivers(cls):
        cls.n_orders = cls._driver("H4ORD", "transaction", level="customer")
        cls.n_orders.name = "number of orders"
        cls.n_deliveries = cls._driver("H4DEL", "transaction", level="customer")
        cls.n_deliveries.name = "number of deliveries"
        cls.n_calls = cls._driver("H4CAL", "transaction", level="customer")
        cls.n_calls.name = "number of service calls"
        cls.n_channel = cls._driver("H4CHN", "transaction")
        for code, (*_head, orders, deliveries, calls, _receivable) in CUSTOMERS.items():
            for driver, quantity in ((cls.n_orders, orders), (cls.n_deliveries, deliveries), (cls.n_calls, calls)):
                cls._h4_measure(driver, cls.customer_objects[code], quantity)

    @classmethod
    def _h4_measure(cls, driver, cost_object, quantity, day=Y_DAY):
        return cls.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "date": day, "company_id": cls.company.id, "cost_object_id": cost_object.id,
            "quantity": quantity, "note": "H4 count",
        })

    @classmethod
    def _h4_sales(cls):
        receivable_account = cls.company_data["default_account_receivable"]
        for code, (_channel, _area, agent, product, units, *_drivers, receivable) in CUSTOMERS.items():
            partner = cls.partners[code]
            cls._invoice(partner, [(cls.products[product], units, 100.0, 0.0)], Y_DAY, user=cls.agents[agent])
            collected = units * 100.0 - receivable
            cls._entry(date(2026, 9, 15), [(cls.bank_account, collected, False), (receivable_account, -collected, partner)])

    @classmethod
    def _h4_activities(cls):
        Activity = cls.env["cmc.abc.activity"]
        process = Activity.create({"name": "H4 Serve the market", "code": "H4PRO", "node_type": "process"})
        layered = "cmc_profit_layer" in Activity._fields
        specs = (
            ("ORD", "Handle orders", "customer", cls.n_orders, "distribution"),
            ("DEL", "Deliver", "customer", cls.n_deliveries, "distribution"),
            ("SRV", "Assist customers", "customer", cls.n_calls, "service"),
            ("CHN", "Run the channels", False, cls.n_channel, False),
            ("GEN", "Run the company", "facility", False, False),
        )
        cls.activities, cls.resources = {}, {}
        for code, name, level, driver, layer in specs:
            cls.activities[code] = Activity.create({
                "name": "H4 %s" % name, "code": "H4A%s" % code, "node_type": "activity", "parent_id": process.id, "cost_level": level,
                "driver_id": driver.id if driver else False, **({"cmc_profit_layer": layer} if layered else {}),
            })
            cls.resources[code] = cls.env["cmc.abc.resource"].create({
                "name": "H4 %s" % code, "code": "H4R%s" % code, "center_id": cls.centers[code].id, "driver_basis": "percent",
            })

    @classmethod
    def _h4_abc_run(cls, name, c5_calls=20, ecommerce_calls=0, date_from=Y_FROM, date_to=Y_TO):
        """The ABC of the case; ``ecommerce_calls`` moves service calls onto the channel object (they reach no customer)."""

        def edge(code, cost_object, quantity):
            activity = cls.activities[code]
            return Command.create({"activity_id": activity.id, "cost_object_id": cost_object.id,
                                   "driver_id": activity.driver_id.id, "driver_qty": quantity})

        edges = []
        for code, (*_head, orders, deliveries, calls, _receivable) in CUSTOMERS.items():
            cost_object = cls.customer_objects[code]
            calls = c5_calls if code == "C5" else calls
            edges += [edge("ORD", cost_object, orders), edge("DEL", cost_object, deliveries), edge("SRV", cost_object, calls)]
        edges += [edge("CHN", cls.channel_objects[0], 30), edge("CHN", cls.channel_objects[1], 25)]
        if ecommerce_calls:
            edges.append(edge("SRV", cls.channel_objects[1], ecommerce_calls))
        run = cls.env["cmc.abc.run"].create({
            "name": name, "company_id": cls.company.id, "date_from": date_from, "date_to": date_to,
            "resource_line_ids": [
                Command.create({"resource_id": cls.resources[code].id, "activity_id": cls.activities[code].id, "percent": 100})
                for code in LEDGER
            ],
            "line_ids": edges,
        })
        run.action_compute()
        return run

    # ---- helpers ------------------------------------------------------------

    def _require(self, model, *names):
        """Red with the missing piece of the contract in the message."""
        self.assertIn(model, self.env, "H4 contract: missing model %s" % model)
        missing = [name for name in names if name not in self.env[model]._fields]
        self.assertFalse(missing, "H4 contract: missing fields on %s: %s" % (model, ", ".join(missing)))

    def _h4_run(self, compute=True, user=None, lang=None, **vals):
        """The 2026 run, created and computed by ``user`` (default: the CMC analyst, the role the spec names)."""
        env = self.env(user=user or self.cmc_user)
        if lang:
            env = env(context=dict(env.context, lang=lang))
        run = env["cmc.profit.run"].create({
            "name": "H4 2026", "company_id": self.company.id, "date_from": Y_FROM, "date_to": Y_TO, "abc_run_id": self.h4_abc.id,
            "cost_version_id": self.h4_version.id, "unit_cost_driver_id": self.units.id, "capital_rate": 8.0, **vals,
        })
        if compute:
            run.action_compute()
        return run

    def _pool(self, driver, layer, *codes):
        return Command.create({
            "driver_id": driver.id, "layer": layer, "center_ids": [Command.set([self.centers[code].id for code in codes])],
        })

    def _driver_pools(self):
        """The simplified drivers of AC-09: number of orders and number of deliveries, a cost pool each."""
        self._require("cmc.profit.service.pool", "run_id", "driver_id", "layer", "center_ids")
        self._require("cmc.profit.run", "service_pool_ids", "service_cost_method", "service_cost_source")
        return [self._pool(self.n_orders, "distribution", "ORD"), self._pool(self.n_deliveries, "distribution", "DEL")]

    def _row(self, run, code):
        return self._customer(run, self.partners[code])

    def _rows(self, run):
        rows = self.env["cmc.profit.customer"]
        for code in CUSTOMERS:
            rows |= self._row(run, code)
        self.assertEqual(len(rows), 5)
        return rows

    def _statement(self, run):
        self.assertTrue(hasattr(run, "_cmc_layered_statement"), "H4 contract: missing cmc.profit.run._cmc_layered_statement()")
        return {line["key"]: line["amount"] for line in run._cmc_layered_statement()}

    def _assert_statement(self, run, **expected):
        statement = self._statement(run)
        for key, amount in expected.items():
            with self.subTest(statement=key):
                self.assertIn(key, statement)
                self.assertAlmostEqual(statement[key], amount, places=2)

    def _own(self, **keys):
        """A responsibility center of ``self.responsible`` with the given perimeter keys."""
        self._require("cmc.responsibility.center", "profit_channel_ids", "profit_country_ids", "profit_state_ids", "profit_salesperson_ids")
        return self.env["cmc.responsibility.center"].create({
            "name": "H4 responsibility", "owner_id": self.responsible.id, "company_id": self.company.id,
            **{name: [Command.set(records.ids)] for name, records in keys.items()},
        })

    def _seen(self, model, run, user=None):
        """The rows of ``run`` the user sees; the record rules apply (never superuser)."""
        self._require(model)
        self.env.invalidate_all()
        env = self.env(user=user or self.responsible, su=False)
        return env[model].search([("run_id", "=", run.id)])
