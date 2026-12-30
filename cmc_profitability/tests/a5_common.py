"""Lot A5 (FS-0408, FS-0409, FS-0410 US-05) - fixture and CONTRACT of the ABC profitability statement.

Source: spec 04, plan docs/plans/2026-12-29-fase2-04-abc.md. Everything of FS-0312 (``h4_common``) stays: same run, same results, same signs
(AD-112: stored amounts are natural, costs NEGATIVE; the spec prints them positive; percentages, rates and unit costs are positive).

1. TWO METHODS
``cmc.profit.run.statement_method`` (input, stored, editable): ``layered`` (default) = the statement of FS-0312, figures, checks and curve unchanged;
  ``abc`` = the statement of this spec. A linked ABC run that has a ``model_id`` makes it ``abc``, whatever is typed (plan invariant 3 / DL-366).
All that follows holds with ``abc`` only, unless it says "both methods".
Compute refuses, UserError, nothing written: an ABC run not confirmed (``cmc_confirmed``) or missing: "Use a confirmed ABC run."; an activity with cost and
  neither ``cost_level`` nor ``cmc_profit_layer``: "Activity %s is not assigned to any layer of the statement.".

2. LAYERS
``cmc.abc.activity.cmc_profit_layer``: + ``product`` and ``channel`` next to distribution / service. A layer on a sustaining (facility) activity:
  "Structure and unused capacity stay at company level.", ValidationError at save inside a model version, UserError at compute elsewhere.
  The conservation check of FS-0312 (a layered activity gives all its cost to the customers) keeps looking at distribution and service only.
Product cost = what the ABC run left on the product object, whatever the level of the activity, passed on by another object included, net of what the
  product forwards; spread on the units sold. ``variable_cost`` = the traced cost when the ABC run traces the direct costs, else the standard of
  ``cost_version_id`` as today; ``product_sustaining_cost`` = the rest. A product with ABC cost and no sale keeps its row, and its cost sits on the
  customer row without partner: nothing is lost.
Cost of an ``order`` object (``sale.order``) = cost of the commercial partner of the order, on the layer of its activity.
Channel objects: a value of the attribute CHANNEL stays on ``channel_ids``; a value of any other attribute is a segment -> ``segment_ids``
  (``cmc.profit.segment``: ``segment_value_id``, ``revenue``, ``served_margin``, ``segment_cost``, ``capacity_cost``, ``segment_margin``), never on its customers.
  ``segment_cost`` is the whole cost of the object, net of what it forwards; ``capacity_cost`` the part ``cmc.abc.result.capacity_cost`` (FS-0405 AC-15).
Header: + ``segment_cost_total``, ``unused_capacity_cost``. operating_profit = customers + channels + segments + structure + unused capacity.
``_cmc_layered_statement()``: + ``segment_cost`` and ``unused_capacity_cost`` after ``channel_cost`` / ``business_sustaining_cost`` (absent with ``layered``).

3. ACTIVITIES BEHIND A CUSTOMER
``activity_line_ids`` (run, and customer row) -> ``cmc.profit.activity``: ``customer_row_id``, ``partner_id``, ``activity_id``, ``process_id``, ``layer``,
  ``driver_qty``, ``rate``, ``amount`` (negative); ``process_unit_cost`` / ``process_unit_cost_company`` = cost of the process per driver unit, of the
  customer and of all the customers (0 when the activities of the process use different drivers).
  ``action_cmc_open_documents()`` -> act_window on the documents: the orders when the cost came through order objects, else those of the counting rules
  of the driver (``cmc.abc.count.rule``, lot A3) for that customer and the span of the ABC run.
``compute_warning``: "Customer %s has revenue but no activity: check the customer drivers.", one line per customer.

4. PRODUCTS, ORDERS, LINES, FULL SERVICE COST
``cmc.profit.product``: + ``categ_id`` (family, frozen), ``abc_cost``, ``abc_unit_cost`` (positive), ``unit_margin``, ``cumulative_profit``;
  ``action_cmc_open_bill()`` -> the bill of activities of the ABC run.
``order_ids`` -> ``cmc.profit.order``: one row per ``order`` object of the ABC run: ``cost_object_id``, ``partner_id``, ``date``, ``revenue`` (untaxed amount in company
  currency), ``product_cost`` (ordered quantity x product cost per unit), ``product_margin``, ``activity_cost``, ``order_profit``.
``cmc.profit.sbu`` (both methods): + ``capital_charge`` = -(mean of opening and closing COIN) x capital_rate x months / 12, ``economic_profit`` = mslc + charge.
``full_service_cost`` + ``sga_rate`` (inputs): ``full_service_ids`` -> ``cmc.profit.full.service``: ``activity_id``, ``abc_cost`` (rate of the activity), ``unused_cost``,
  ``sga_cost``, ``full_service_cost``, all per driver unit; header ``unused_capacity_rate`` (% on the ABC cost, not on the spending) and ``full_service_note``.

5. CHECKS
``check_ids`` -> ``cmc.profit.check``: ``code``, ``label``, ``expected``, ``actual``, ``difference``, ``status`` (ok / warning / error), as in the ABC run.
  ``operating_profit``: expected = revenue kept, standard cost of the products and whole cost of the ABC run;
  actual = sum of the layers. ``revenue``: expected = general ledger, actual = revenue
  of the named customers; what no customer explains is a warning.

6. CURVE AND MATRIX
Order: profit descending, then revenue descending (both methods). ``cumulative_profit_pct`` of the customers = on ``whale_total`` (their own total), of the products =
  on the operating profit; 0 when that base is <= 0. Header ``whale_peak_pct``, ``whale_peak_rank``, ``loss_count``, ``loss_amount``.
  Customer rows: + ``cumulative_revenue_pct``, ``cumulative_count_pct`` (Direction only, like the other cumulative figures).
``_cmc_whale_points(dimension="customer")``: "customer" or "product" (``product_id``). The objects (``step`` False), then one point per company cost that is not zero, in
  the order of the statement (``step`` = its key, ``amount``, ``cumulative_profit``, ``pct``); no arrival point: the last step is the operating profit. ``pct`` is
  False when percentages are suppressed. With ``layered``: today's list.
``cmc_whale_json`` / ``cmc_product_whale_json``: + ``message`` (total <= 0), ``warning`` (run not confirmed), ``note`` ("Information is not a decision…"), False when absent.
``threshold_kind`` average / median / fixed, ``threshold_margin_pct``, ``threshold_cost_pct`` on the run: proposed from ``res.company.cmc_profit_threshold_kind`` / ``_margin`` /
  ``_cost`` (Settings); company without a choice: average with ``layered``, median with ``abc``. Editable on a computed run, by the Controller only: the matrix follows at once.
  Fixed with a value at 0: ValidationError "Enter the value of the threshold.", on the run and on the company.
Quadrant ``no_revenue`` (new key): customers without revenue, out of the matrix and of the thresholds. ``suggested_actions`` (Text, computed, on the row).

7. PRICING (FS-0410 US-05): see test_a_fs0410_pricing.
"""

from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

from freezegun import freeze_time

from odoo import Command
from odoo.tests.common import new_test_user

from odoo.addons.cmc_abc.tests.a_engine_common import EngineCases

from .common import ProfitCase

A5_FROM, A5_DAY, A5_TO = date(2026, 1, 1), date(2026, 6, 15), date(2026, 12, 31)
K = 1000

# FS-0409 par. 8.1, thousands: customer -> (revenue, product margin, cost to serve)
PORTFOLIO = {
    "C01": (2400, 900, 300), "C02": (1800, 630, 540), "C03": (1500, 330, 150), "C04": (900, 300, 120), "C05": (700, 140, 70),
    "C06": (600, 210, 150), "C07": (500, 100, 120), "C08": (800, 144, 224), "C09": (1100, 198, 352), "C10": (2000, 360, 640),
}
CURVE = ["C01", "C03", "C04", "C02", "C05", "C06", "C07", "C08", "C09", "C10"]


class A5Case(EngineCases, ProfitCase):
    """The fixtures live in 2026: the one of ProfitCase is in 2027 and does not interfere."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_company, cls.e_plan = cls.company, cls.plan
        cls.analyst = cls.cmc_user
        cls.controller = cls._a5_user("a5_controller", "cmc_base.group_cmc_manager")
        cls.direction = cls._a5_user("a5_direction", "cmc_base.group_cmc_direction")
        cls.responsible = cls._a5_user("a5_responsible", "cmc_base.group_cmc_responsible")
        cls.acts = {}

    # ---- contract -----------------------------------------------------------

    def _need(self, model, *names):
        """Red with the missing piece of the contract in the message."""
        self.assertIn(model, self.env, "A5 contract: missing model %s" % model)
        missing = [name for name in names if name not in self.env[model]._fields and not hasattr(self.env[model], name)]
        self.assertFalse(missing, "A5 contract: missing on %s: %s" % (model, ", ".join(missing)))

    def _need_layers(self, *layers):
        known = dict(self.env["cmc.abc.activity"]._fields["cmc_profit_layer"].selection)
        self.assertLessEqual(set(layers), set(known), "A5 contract: missing profitability layers")

    @contextmanager
    def _refused(self, exception, message):
        """``assertRaises`` with the text: ``assertRaisesRegex`` does not roll back what the refused save left behind."""
        with self.assertRaises(exception) as caught:
            yield
        self.assertIn(message, str(caught.exception))

    # ---- builders -----------------------------------------------------------

    @classmethod
    def _a5_user(cls, login, group):
        return new_test_user(cls.env, login=login, groups="base.group_user,%s" % group, company_id=cls.company.id,
                             company_ids=[Command.set(cls.company.ids)])

    @classmethod
    def _a5_partner(cls, name, *values, **vals):
        return cls.env["res.partner"].create({
            "name": name, "is_company": True, "cmc_attribute_value_ids": [Command.set([value.id for value in values])], **vals,
        })

    @classmethod
    def _a5_customer(cls, partners):
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(partners, company=cls.company, object_type="customer")

    @classmethod
    def _a5_value(cls, attribute, name, code):
        return cls.env["cmc.attribute.value"].create({
            "attribute_id": cls.env.ref("cmc_base.cmc_attribute_%s" % attribute).id, "name": name, "code": code,
        })

    @classmethod
    def _a5_value_object(cls, value):
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(value, company=cls.company, object_type="channel")

    @classmethod
    def _a5_activity(cls, code, name, cost, level="customer", layer=False, process=None, driver=None, day=A5_DAY):
        """An activity with a centre, a resource (100% to it) and, unless it is structure, a driver of its own; ``cls.acts[code]``."""
        a = SimpleNamespace(center=cls._center("A5 %s" % code))
        a.process = process or cls.env["cmc.abc.activity"].create({"name": "Process of %s" % name, "code": "A5P%s" % code, "node_type": "process", "company_id": cls.company.id})
        a.driver = driver or (cls._driver("A5D%s" % code, "transaction") if level != "facility" else cls.env["cmc.cost.driver"])
        known = dict(cls.env["cmc.abc.activity"]._fields["cmc_profit_layer"].selection)
        a.activity = cls.env["cmc.abc.activity"].create({
            "name": name, "code": "A5A%s" % code, "node_type": "activity", "parent_id": a.process.id, "cost_level": level, "driver_id": a.driver.id,
            "company_id": cls.company.id, "cmc_profit_layer": layer if layer in known else False,
        })
        a.resource = cls.env["cmc.abc.resource"].create({
            "name": "A5 %s" % code, "code": "A5R%s" % code, "center_id": a.center.id, "company_id": cls.company.id, "driver_basis": "percent",
        })
        if cost:
            cls._cost(a.center, cost, day=day)
        cls.acts[code] = a
        return a

    @classmethod
    def _a5_abc(cls, edges, capacity=None, confirm=True, **vals):
        """``edges`` = {activity code: [(cost object, quantity)]}; ``capacity`` = {activity code: practical capacity}. Computed, then confirmed by the Controller."""
        run = cls.env["cmc.abc.run"].create({
            "name": "A5 ABC", "company_id": cls.company.id, "date_from": A5_FROM, "date_to": A5_TO,
            "resource_line_ids": [
                Command.create({"resource_id": cls.acts[code].resource.id, "activity_id": cls.acts[code].activity.id, "percent": 100}) for code in edges
            ],
            "line_ids": [
                Command.create({"activity_id": cls.acts[code].activity.id, "cost_object_id": obj.id, "driver_id": cls.acts[code].driver.id, "driver_qty": qty})
                for code, targets in edges.items() for obj, qty in targets
            ],
            "capacity_line_ids": [
                Command.create({"activity_id": cls.acts[code].activity.id, "practical_capacity": qty}) for code, qty in (capacity or {}).items()
            ],
            **vals,
        })
        run.action_compute()
        if confirm:
            run.with_user(cls.controller).action_cmc_confirm()
        return run

    @classmethod
    def _a5_standard(cls, costs):
        """Approved standard of 2026: {product: variable cost per unit}."""
        version = cls.env["cmc.plan.version"].create({
            "name": "A5 standard", "version_type": "budget", "company_id": cls.company.id, "date_from": A5_FROM, "date_to": A5_TO,
        })
        cls.env["cmc.rate"]._cmc_publish(version, [
            {"holder": cls.env["cmc.cost.object"]._cmc_ensure_objects(product, company=cls.company), "driver": cls.units, "component": component,
             "date": A5_DAY.replace(day=1), "value": cost}
            for product, cost in costs.items() for component in ("variable", "total")
        ])
        version.action_approve()
        return version

    @classmethod
    def _a5_order(cls, partner, product, quantity, confirm=True):
        """A sales order of the period; ``sale`` is not a dependency of the module."""
        # why sudo: the documents belong to the sales department, not to the user of the test
        company = cls.company.sudo()
        if "stock.warehouse" in cls.env and not cls.env["stock.warehouse"].sudo().search_count([("company_id", "=", company.id)], limit=1):
            cls.env["stock.warehouse"].sudo().create({"name": company.name, "code": "A5WH", "company_id": company.id})
        with freeze_time("2026-06-15 10:00:00"):
            order = cls.env["sale.order"].sudo().with_company(company).create({
                "partner_id": partner.id, "company_id": company.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": quantity, "price_unit": 100.0, "tax_ids": [Command.clear()]})],
            })
            if confirm:
                order.action_confirm()
        return order

    @classmethod
    def _a5_order_objects(cls, orders):
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(orders, company=cls.company, object_type="order")

    def _a5_run(self, abc, method="abc", compute=True, user=None, **vals):
        """The profitability run of 2026, created and computed by the Analyst."""
        self._need("cmc.profit.run", "statement_method") if method == "abc" else None
        if "statement_method" in self.env["cmc.profit.run"]._fields:
            vals = {"statement_method": method, **vals}
        run = self.env(user=user or self.analyst)["cmc.profit.run"].create({
            "name": "Customer profitability 2026", "company_id": self.company.id, "date_from": A5_FROM, "date_to": A5_TO,
            "abc_run_id": abc.id if abc else False, "unit_cost_driver_id": self.units.id, **vals,
        })
        if compute:
            run.action_compute()
        return run

    # ---- readers ------------------------------------------------------------

    def _check(self, run, code):
        check = run.check_ids.filtered(lambda row: row.code == code)
        self.assertEqual(len(check), 1, "check %s" % code)
        return check

    @staticmethod
    def _amounts(run):
        return {line["key"]: line["amount"] for line in run._cmc_layered_statement()}

    def _opened(self, action, user=None):
        """The records a drill-down shows to ``user``."""
        self.assertEqual(action["type"], "ir.actions.act_window")
        rows = self.env[action["res_model"]] if user is None else self.env(user=user)[action["res_model"]]
        return rows.browse(action["res_id"]) if action.get("res_id") else rows.search(action["domain"])


class PortfolioCase(A5Case):
    """The ten customers of FS-0409 par. 8.1: 12,300 - 8,988 = 3,312; - 2,666 to serve = 646; - 400 structure - 146 unused = 100 (thousands)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partners, cls.products = {}, {}
        # why reversed: C04 is older than C03, so that only the revenue can put C03 first
        for code in reversed(PORTFOLIO):
            cls.partners[code] = cls._a5_partner(code)
            cls.products[code] = cls.env["product.product"].create({"name": "Mix of %s" % code, "list_price": PORTFOLIO[code][0] * K})
            cls._invoice(cls.partners[code], [(cls.products[code], 1, PORTFOLIO[code][0] * K, 0.0)], A5_DAY, user=cls.salesperson_1)
        cls.standard = cls._a5_standard({cls.products[code]: (revenue - margin) * K for code, (revenue, margin, _serve) in PORTFOLIO.items()})
        cls._a5_activity("SERVE", "Serve the customers", 2812 * K)
        cls._a5_activity("MGMT", "Manage the company", 400 * K, level="facility")
        cls.abc = cls._a5_portfolio_abc()

    @classmethod
    def _a5_portfolio_abc(cls, idle=146, **more):
        """One unit of the driver = 1,000. ``more`` = {customer: extra units}; the caller posts their cost."""
        served = {code: serve + more.get(code, 0) for code, (_revenue, _margin, serve) in PORTFOLIO.items()}
        served.update({code: qty for code, qty in more.items() if code not in served})
        edges = [(cls._a5_customer(cls.partners[code]), qty) for code, qty in served.items()]
        return cls._a5_abc({"SERVE": edges, "MGMT": []}, capacity={"SERVE": sum(served.values()) + idle})

    def _a5_more_service(self, **more):
        self._cost(self.acts["SERVE"].center, sum(more.values()) * K, day=A5_DAY)
        return self._a5_portfolio_abc(**more)

    def _portfolio_run(self, method="abc", abc=None, **vals):
        return self._a5_run(abc or self.abc, method, cost_version_id=self.standard.id, **vals)

    def _a5_rows(self, run, codes=CURVE):
        rows = self.env["cmc.profit.customer"]
        for code in codes:
            rows |= self._customer(run, self.partners[code])
        self.assertEqual(len(rows), len(codes))
        return rows

    def _a5_quadrants(self, run):
        by_quadrant = {}
        for code in sorted(self.partners):
            row = self._customer(run, self.partners[code])
            if row:
                by_quadrant.setdefault(row.quadrant, []).append(code)
        return by_quadrant
