"""FS-0403 - activity drivers, intermediate cost objects, quantities counted from the Odoo documents (and the figures of FS-0412 AC-06).

CONTRACT (beyond docs/plans/2026-12-29-fase2-04-abc.md and a_common)
Reader, ``cmc.abc.document.mixin`` (abstract; the time equations of lot A7 reuse it)
- ``_cmc_document_models()`` -> [(model, label)]: the installed ones of DOCUMENT_MODELS, nothing else. ``document_model`` is a Selection on it.
- ``document_domain`` (Char, a literal domain, default "[]"), ``date_field`` (Char: stored date or datetime of the document).
- ``_cmc_documents(date_from, date_to, company)``: documents of that company dated in the span (last day included, UTC), cancelled ones never;
  reads with sudo, because the reader of the result needs no right on the documents.
- ``_cmc_document_object(document, path)`` -> ``cmc.cost.object`` (empty when the path leads nowhere). A path ends on a product, a partner,
  a project, a sales team (``channel``) or a sales order (``order``).
- ValidationError at save: "The document type is not valid…" (the ORM does not check a Selection at create),
  "The document filter is not valid…", "The reference date is not valid…", "The field to add up is not valid…",
  "The path to the cost object is not valid…". A field that the Controller may not read (field groups) is as invalid as a missing one: the ORM
  runs the constraints with sudo, so the field access is checked with ``sudo(False)``, inside ``any`` conditions too.
Counting rule, ``cmc.abc.count.rule`` (inherits the mixin); the rules of a driver add up
- ``driver_id``, ``count_kind`` documents / sum / distinct, ``sum_field``, ``divisor`` (60: minutes to hours), ``date_window`` period / year (year:
  from 1 January to the end of the counted month, for ``distinct``), ``object_path`` or ``cost_object_id`` (all on one object), ``object_type``
  (default by the model the path ends on; ``supplier`` for a partner that supplies).
- ``documents`` through a x2many path: each document is worth 1, shared by rows (3 rows of P1 and 1 of P2: 0.75 and 0.25).
- ``distinct``: 1 per cost object and month, however many documents.
Driver, ``cmc.cost.driver``: ``source`` + ``documents``; ``count_rule_ids``; ``is_shared``; ``improvement_note``; ``in_wish_list`` (keeps the driver
  archived); ``substitute_driver_id`` (its quantities feed the edges while the driver is in the wish list); ``choice_warning`` (Text, computed, advice).
  The complexity index is the existing ``cmc_component_ids`` (class of complexity = component driver, weight).
Counting, ``cmc.abc.count`` (the «Count from the system» dialog): ``date_from``, ``date_to``, ``company_id``, ``driver_ids`` (empty = all the active ones with
  rules), ``warning`` (documents without a cost object), ``action_cmc_count()``, ``line_ids`` -> ``cmc.abc.count.line``: ``driver_id``, ``cost_object_id``,
  ``date`` (month), ``previous_quantity``, ``quantity``, ``difference``, ``is_changed`` (False at the first count). A vanished object has a line at 0.
  The facts are ``cmc.measure.quantity`` with origin ``automatic``: same rows as the feeders, so prefill and nightly refresh count too.
- ``cmc.measure.quantity.action_cmc_open_documents()`` -> window action on the documents; AccessError without rights on them.
Activity: ``level_warning`` (Char, computed), ``level_confirmed`` (DL-370); outside a version the level mismatch stays refused, as today.
Model version: ``driver_count``, ``driver_warning`` (Text, computed): the drivers of the active activities against ``max_driver_count``.
Cost object: ``cost_role`` final / intermediate, ``cost_object_driver_id`` (required on an intermediate), ``parent_id``. ``cmc.abc.intermediate``
  (``name``, ``company_id``, ``cost_object_driver_id``) creates its own ``cost_object_id``. Prefill adds the object -> object edges.
Shipped drivers: SAMPLES, archived, company-less; the rule exists where the module of its documents is installed, and an activation creates
  a missing one when it can.
"""

from datetime import date, datetime
from pathlib import Path

import polib
from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from odoo.addons.cmc_base.tests.day_common import CompanyDayMixin

from .a_common import JAN_FROM, JAN_TO, AbcModelCase

DOCUMENT_MODELS = {
    "sale.order", "sale.order.line", "purchase.order", "purchase.order.line", "stock.picking", "stock.move", "account.move", "account.move.line",
    "mrp.production", "mrp.workorder", "mrp.bom", "account.analytic.line",
}

MSG_RULE = "Define what to count and which cost object to attribute it to."
MSG_LOCKED = "Confirmed run: reset it to draft to change the quantities."
MSG_LEVEL = "Driver of level %(driver_level)s on an activity of level %(activity_level)s: risk of distortion."
MSG_ZERO = "Driver %(driver)s has zero quantity but activity %(activity)s costs %(amount)s."
MSG_ZERO_OBJECT = "Driver %(driver)s has zero quantity but cost object %(cost_object)s holds %(amount)s."
MSG_MANY = "The model uses %(count)s drivers: consider sharing them among activities triggered by the same event."
MSG_MANUAL = "Is there a count in the system for this measure?"
ITALIAN = {
    MSG_RULE: "Definisci cosa contare e a quale oggetto attribuirlo.",
    MSG_LOCKED: "Elaborazione confermata: riportala in bozza per cambiare le quantità.",
    MSG_LEVEL: "Driver di livello %(driver_level)s su attività di livello %(activity_level)s: rischio di distorsione.",
    MSG_ZERO: "Il driver %(driver)s ha quantità zero ma l'attività %(activity)s ha costo %(amount)s.",
    MSG_MANY: "Il modello usa %(count)s driver: valuta di condividerli tra attività innescate dallo stesso evento.",
    MSG_MANUAL: "Esiste un conteggio dal gestionale per questa misura?",
}

# xmlid -> (documents, driver type, level, cost object, what is counted): the 14 rows of FS-0403 par. 5.4 (set-ups are two drivers)
SAMPLES = {
    "cmc_abc_driver_sale_orders": ("sale.order", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_sale_order_lines": ("sale.order.line", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_deliveries": ("stock.picking", "transaction", "batch", "customer", "documents"),
    "cmc_abc_driver_receipts": ("stock.picking", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_purchase_orders": ("purchase.order", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_invoices": ("account.move", "transaction", "batch", "customer", "documents"),
    "cmc_abc_driver_manufacturing_orders": ("mrp.production", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_setups": ("mrp.workorder", "transaction", "batch", "product", "documents"),
    "cmc_abc_driver_setup_hours": ("mrp.workorder", "duration", "batch", "product", "sum"),
    "cmc_abc_driver_machine_hours": ("mrp.workorder", "duration", "unit", "product", "sum"),
    "cmc_abc_driver_active_products": ("stock.move", "transaction", "product", "product", "distinct"),
    "cmc_abc_driver_bom_changes": ("mrp.bom", "transaction", "product", "product", "documents"),
    "cmc_abc_driver_active_customers": ("account.move", "transaction", "customer", "customer", "distinct"),
    "cmc_abc_driver_service_hours": ("account.analytic.line", "duration", "customer", "customer", "sum"),
    "cmc_abc_driver_order_items": ("sale.order.line", "transaction", "batch", "product", "documents"),
}


class Fs0403Case(AbcModelCase):
    def setUp(self):
        super().setUp()
        for model in ("cmc.abc.document.mixin", "cmc.abc.count.rule", "cmc.abc.count", "cmc.abc.count.line", "cmc.abc.intermediate"):
            self.assertIn(model, self.env, "missing contract: %s" % model)

    # ---- documents, made by the methods the users press --------------------

    def _need(self, model):
        if model not in self.env:
            self.skipTest("%s is not installed" % model)

    def _a_warehouse(self, company):
        """Orders and manufacturing need the warehouse of their company, where stock is installed."""
        if "stock.warehouse" in self.env and not self.env["stock.warehouse"].search_count([("company_id", "=", company.id)], limit=1):
            self.env["stock.warehouse"].create({"name": company.name, "code": "F204", "company_id": company.id})

    def _a_customer(self, name):
        partner = self.env["res.partner"].create({"name": name})
        return partner, self.env["cmc.cost.object"]._cmc_ensure_objects(partner, company=self.company_a)

    def _a_sale(self, partner, products=None, when="2027-01-15 10:00:00", confirm=True, company=None):
        self._need("sale.order")
        company = company or self.company_a
        self._a_warehouse(company)
        with freeze_time(when):
            order = self.env["sale.order"].with_company(company).create({
                "partner_id": partner.id, "company_id": company.id,
                "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1}) for product in products or self.p1],
            })
            if confirm:
                order.action_confirm()
        return order

    def _a_workorders(self, product, count, minutes, name="Setup", when="2027-01-15 10:00:00", finish=True):
        """``count`` work orders of one manufacturing order, finished at ``when`` with ``minutes`` recorded on each."""
        self._need("mrp.workorder")
        self._a_warehouse(self.company_a)
        with freeze_time(when):
            center = self.env["mrp.workcenter"].create({"name": "F2-04 press", "company_id": self.company_a.id})
            production = self.env["mrp.production"].with_company(self.company_a).create({
                "product_id": product.id, "product_qty": 1, "company_id": self.company_a.id,
            })
            orders = self.env["mrp.workorder"].create([{"name": name, "production_id": production.id, "workcenter_id": center.id} for _i in range(count)])
            if finish:
                orders.duration = minutes
                orders.button_finish()
        return orders

    # ---- rules, counts and facts -------------------------------------------

    def _rule_vals(self, **vals):
        """Confirmed sales orders of the month, one each, to the customer."""
        return {
            "document_model": "sale.order", "document_domain": "[('state', '=', 'sale')]", "date_field": "date_order", "count_kind": "documents",
            "object_path": "partner_id", **vals,
        }

    def _setup_rule_vals(self, name="Setup", **vals):
        return self._rule_vals(document_model="mrp.workorder", document_domain="[('state', '=', 'done'), ('name', '=', '%s')]" % name,
                               date_field="date_finished", object_path="production_id.product_id", **vals)

    def _setup_hours_vals(self):
        return self._setup_rule_vals(count_kind="sum", sum_field="duration", divisor=60)

    def _document_driver(self, code="F204DOC", user=None, **rule):
        return self.env(user=user or self.controller)["cmc.cost.driver"].create({
            "name": "Counted %s" % code, "code": code, "company_id": self.company_a.id, "measure_type": "transaction", "cmc_abc_level": "batch",
            "source": "documents", "count_rule_ids": [Command.create(self._rule_vals(**rule))],
        })

    def _count_from_documents(self, driver, vals):
        driver.with_user(self.controller).write({"source": "documents", "count_rule_ids": [Command.create(vals)]})

    def _count(self, drivers=None, user=None, date_from=JAN_FROM, date_to=JAN_TO, **vals):
        count = self.env(user=user or self.analyst)["cmc.abc.count"].create({
            "date_from": date_from, "date_to": date_to, "company_id": self.company_a.id,
            "driver_ids": [Command.set(drivers.ids if drivers else [])], **vals,
        })
        count.action_cmc_count()
        return count

    def _facts(self, driver, month=JAN_FROM):
        return self.env["cmc.measure.quantity"].search([("driver_id", "=", driver.id), ("date", "=", month), ("version_id", "=", False)])

    def _quantities(self, driver, month=JAN_FROM):
        return {fact.cost_object_id: fact.quantity for fact in self._facts(driver, month)}

    def _enter(self, driver, quantities, user=None):
        """Quantities typed by the Analyst."""
        return self.env(user=user or self.analyst)["cmc.measure.quantity"].create([
            {"driver_id": driver.id, "cost_object_id": obj.id, "quantity": quantity, "date": JAN_FROM, "company_id": self.company_a.id, "note": "Diary"}
            for obj, quantity in quantities.items()
        ])

    # ---- one-pool models ---------------------------------------------------

    def _pool_model(self, pools, name="Model F0403"):
        """(draft version, activities) with one center, one resource and one activity per pool: (activity name, driver, cost, level)."""
        model = self._a_model(name)
        process = self._a_process(model)
        activities = self.env["cmc.abc.activity"]
        for index, (label, driver, cost, level) in enumerate(pools):
            center = self._a_center("%s center %s" % (name, index))
            self._a_cost(center, cost)
            activities |= self._a_activity(model, process, label, "POOL-%s" % index, center=center, level=level, driver=driver)
            self.env["cmc.abc.resource"].create(
                {"name": "People %s" % index, "code": "POOL%s" % index, "center_id": center.id, "model_id": model.id, "company_id": self.company_a.id})
        return model, activities

    def _pool_run(self, model, compute=True, **vals):
        """Run of January by the Analyst: each resource to the activity of its center, edges from the quantities of the period."""
        run = self.env(user=self.analyst)["cmc.abc.run"].create({
            "name": "F0403 run", "company_id": self.company_a.id, "model_id": model.id, "date_from": JAN_FROM, "date_to": JAN_TO,
            "resource_line_ids": [
                Command.create({
                    "resource_id": resource.id, "percent": 100,
                    "activity_id": model.activity_ids.filtered(lambda a, r=resource: a.node_type == "activity" and a.center_id == r.center_id).id,
                }) for resource in model.resource_ids
            ], **vals,
        })
        run.action_cmc_prefill_lines()
        if compute:
            run.action_compute()
        return run

    def _approve(self, model):
        """``model`` becomes the approved version of 2027 in place of the one of the fixture."""
        if self.approved_model.state == "approved":
            self.approved_model.with_user(self.controller).action_cmc_archive_version()
        model.with_user(self.controller).action_cmc_approve()

    def _assert_costs(self, run, expected):
        for obj, amount in expected.items():
            row = run.result_ids.filtered(lambda r, obj=obj: r.cost_object_id == obj)
            self.assertAlmostEqual(row.amount, amount, places=2, msg=obj.display_name)

    def _rate(self, run, activity):
        return run.activity_cost_ids.filtered(lambda row: row.activity_id == activity).rate


@tagged("post_install", "-at_install")
class TestFs0403Drivers(Fs0403Case):
    # ---- US-01 / US-04: rules of choice -------------------------------------

    def test_ac01_same_level_is_saved_without_advice(self):
        # FS-0403 AC-01: batch driver on a batch activity
        activity = self._a_activity(self.draft_model, self._a_process(self.draft_model), "Set up the machine", "A-ATT-01",
                                    driver=self.setup_hours, env=self.env(user=self.controller))
        self.assertEqual(activity.driver_id, self.setup_hours)
        self.assertFalse(activity.level_warning)
        self.assertFalse(activity.level_confirmed)

    def test_ac02_other_level_needs_a_confirmation(self):
        # FS-0403 AC-02 / DL-370: unit driver on a batch activity: refused with the advice, saved once confirmed, the confirmation stays written
        machine_hours = self._a_driver("Machine hours", "F204MH", "duration", "unit")
        activity = self._a_activity(self.draft_model, self._a_process(self.draft_model), "Set up the machine", "A-ATT-01",
                                    driver=self.setup_hours, env=self.env(user=self.controller))
        message = (MSG_LEVEL % {"driver_level": "unit", "activity_level": "batch"}).lower()
        with self.assertRaises(ValidationError) as caught:
            activity.driver_id = machine_hours
        self.assertIn(message, str(caught.exception).lower())
        activity.write({"driver_id": machine_hours.id, "level_confirmed": True})
        self.assertEqual(activity.driver_id, machine_hours)
        self.assertIn(message, activity.level_warning.lower())

    def test_ac02_level_of_the_driver_changed_later(self):
        # FS-0403 AC-02: the mismatch can also come from the driver side
        driver = self._a_driver("Moves", "F204MV", "transaction", "batch")
        self._a_activity(self.draft_model, self._a_process(self.draft_model), "Move the goods", "A-ATT-01", driver=driver)
        with self.assertRaises(ValidationError):
            driver.with_user(self.controller).cmc_abc_level = "unit"

    def test_ac02_outside_a_version_stays_refused(self):
        # DL-366: who uses no version keeps the check of today, no confirmation asked or accepted
        activity = self.env["cmc.abc.activity"].create({
            "name": "Free work", "code": "F204FREE", "company_id": self.company_a.id, "cost_level": "batch", "driver_id": self.setup_hours.id,
        })
        with self.assertRaises(ValidationError):
            activity.write({"driver_id": self.pieces.id, "level_confirmed": True})

    def test_ac03_document_driver_needs_a_rule(self):
        # FS-0403 AC-03: "Odoo documents" says nothing until somebody says what to count and for whom
        vals = {"name": "Deliveries", "code": "F204DL", "company_id": self.company_a.id, "measure_type": "transaction", "cmc_abc_level": "batch",
                "source": "documents"}
        with self._a_refused(MSG_RULE):
            self.env(user=self.controller)["cmc.cost.driver"].create(vals)
        with self._a_refused(MSG_RULE):
            self.setups.with_user(self.controller).source = "documents"

    def test_ac03_last_rule_cannot_be_deleted(self):
        # FS-0403 AC-03: the rule holds on the server, also from the side of the counting rule
        self._need("sale.order")
        driver = self._document_driver()
        with self._a_refused(MSG_RULE):
            driver.count_rule_ids.unlink()

    def test_ac03_rule_needs_exactly_one_target(self):
        # FS-0403 AC-03: "to which object" is a path or one object, not both and not neither
        self._need("sale.order")
        for vals in ({"object_path": False}, {"cost_object_id": self.obj_p1.id}):
            with self.subTest(vals=vals), self._a_refused(MSG_RULE):
                self._document_driver(**vals)

    def _driver_model(self, count):
        model = self._a_model("Wide", max_driver_count=25)
        process = self._a_process(model)
        drivers = self.env["cmc.cost.driver"].create([
            {"name": "Driver %s" % i, "code": "F204W%s" % i, "measure_type": "transaction", "cmc_abc_level": "batch", "company_id": self.company_a.id}
            for i in range(count)
        ])
        self.env["cmc.abc.activity"].create([
            self._a_activity_vals(model, process, "Do work %s" % i, "W%03d" % i, driver=driver) for i, driver in enumerate(drivers)
        ])
        return model, process, drivers

    def test_ac13_too_many_drivers_is_an_advice(self):
        # FS-0403 AC-13: 25 drivers are fine, the 26th is saved and the Controller is told
        model, process, drivers = self._driver_model(25)
        self.assertEqual(model.driver_count, 25)
        self.assertFalse(model.driver_warning)
        self._a_activity(model, process, "Do other work", "W100", driver=drivers[0])
        self.assertEqual(model.driver_count, 25, "a shared driver counts once")
        last = self._a_activity(model, process, "Do the last work", "W101", driver=self.setups, env=self.env(user=self.controller))
        self.assertEqual(model.driver_count, 26)
        self.assertEqual(model.driver_warning, MSG_MANY % {"count": 26})
        last.active = False
        self.assertFalse(model.driver_warning)

    def test_ac13_maximum_is_a_parameter(self):
        # FS-0403 par. 6: the recommended maximum belongs to the version
        model = self._driver_model(3)[0]
        model.max_driver_count = 2
        self.assertEqual(model.driver_warning, MSG_MANY % {"count": 3})

    def test_rule_manual_driver_advice(self):
        # FS-0403 par. 11 (rules 5-6): an existing source is cheaper than a hand measure; the advice never stops the save
        self._need("sale.order")
        self.assertIn(MSG_MANUAL, self.content.chase.driver_id.choice_warning)
        self.assertNotIn(MSG_MANUAL, self._document_driver().choice_warning or "")
        plain = self.env["cmc.cost.driver"].create({"name": "Floor area", "code": "F204FA", "company_id": self.company_a.id})
        self.assertFalse(plain.choice_warning, "an allocation base of the other methods gets no ABC advice")

    def test_wish_list_driver_stays_inactive(self):
        # FS-0403 par. 7.2: a measure that does not exist yet is on record, not in use; the Controller releases it
        driver = self.env(user=self.controller)["cmc.cost.driver"].create({
            "name": "Phone calls", "code": "F204PH", "company_id": self.company_a.id, "measure_type": "transaction", "cmc_abc_level": "customer",
            "in_wish_list": True, "substitute_driver_id": self.customer_orders.id,
        })
        self.assertFalse(driver.active)
        driver.write({"in_wish_list": False, "active": True})
        self.assertTrue(driver.active)

    def test_wish_list_driver_uses_its_substitute(self):
        # FS-0403 par. 7.2: in the period the substitute driver stands in
        _partner, customer = self._a_customer("C08")
        driver = self.env["cmc.cost.driver"].create({
            "name": "Phone calls", "code": "F204PH", "company_id": self.company_a.id, "measure_type": "transaction", "cmc_abc_level": "customer",
            "in_wish_list": True, "substitute_driver_id": self.customer_orders.id,
        })
        model, _activity = self._pool_model([("Answer the calls", driver, 900, "customer")])
        self._enter(self.customer_orders, {customer: 9})
        run = self._pool_run(model)
        self.assertRecordValues(run.line_ids, [{"cost_object_id": customer.id, "driver_id": self.customer_orders.id, "driver_qty": 9.0}])
        self._assert_costs(run, {customer: 900.0})

    # ---- US-02: type of driver, weights, shared driver ----------------------

    def test_ac06_transaction_driver(self):
        # FS-0403 AC-06: 60,000 by 120 set-ups: 500 each, whatever their length
        model, activity = self._pool_model([("Set up the machine", self.setups, 60000, "batch")])
        self._enter(self.setups, {self.obj_p1: 100, self.obj_p2: 20})
        run = self._pool_run(model)
        self.assertAlmostEqual(self._rate(run, activity), 500.0, places=2)
        self._assert_costs(run, {self.obj_p1: 50000.0, self.obj_p2: 10000.0})

    def test_ac07_duration_driver(self):
        # FS-0403 AC-07: the same pool by 145 hours: P1 was over-costed by 39,655.17
        model, activity = self._pool_model([("Set up the machine", self.setup_hours, 60000, "batch")])
        self._enter(self.setup_hours, {self.obj_p1: 25, self.obj_p2: 120})
        run = self._pool_run(model)
        self.assertAlmostEqual(self._rate(run, activity), 413.79, places=2)
        self._assert_costs(run, {self.obj_p1: 10344.83, self.obj_p2: 49655.17})
        self.assertAlmostEqual(run.total_object_cost, 60000.0, places=2)

    def _weighted_driver(self):
        """(index driver, simple, complex): weights 1 and 10."""
        weighted = self._a_driver("Weighted set-ups", "F204WS", "transaction", "batch")
        simple, complex_ = self._a_driver("Simple set-ups", "F204S1", "transaction"), self._a_driver("Complex set-ups", "F204S10", "transaction")
        weighted.with_user(self.controller).cmc_component_ids = [
            Command.create({"component_driver_id": simple.id, "weight": 1}), Command.create({"component_driver_id": complex_.id, "weight": 10}),
        ]
        return weighted, simple, complex_

    def test_ac08_weighted_driver(self):
        # FS-0403 AC-08: complexity index 1 / 10: 300 points at 200
        weighted, simple, complex_ = self._weighted_driver()
        model, activity = self._pool_model([("Set up the machine", weighted, 60000, "batch")])
        self._enter(simple, {self.obj_p1: 100})
        self._enter(complex_, {self.obj_p2: 20})
        run = self._pool_run(model)
        self.assertAlmostEqual(sum(run.line_ids.mapped("driver_qty")), 300.0, places=2)
        self.assertAlmostEqual(self._rate(run, activity), 200.0, places=2)
        self._assert_costs(run, {self.obj_p1: 20000.0, self.obj_p2: 40000.0})

    def test_ac08_classes_are_counted_from_documents(self):
        # FS-0403 AC-08 with par. 5.1: each class of complexity has its own filter on the same documents
        self._a_workorders(self.p1, 3, 5, name="Simple")
        self._a_workorders(self.p1, 1, 5, name="Complex")
        self._a_workorders(self.p2, 2, 5, name="Complex")
        weighted, simple, complex_ = self._weighted_driver()
        self._count_from_documents(simple, self._setup_rule_vals("Simple"))
        self._count_from_documents(complex_, self._setup_rule_vals("Complex"))
        run = self._pool_run(self._pool_model([("Set up the machine", weighted, 600, "batch")])[0], compute=False)
        self.assertEqual({line.cost_object_id: line.driver_qty for line in run.line_ids}, {self.obj_p1: 13.0, self.obj_p2: 20.0})

    def test_ac09_shared_driver(self):
        # FS-0403 AC-09 (Turney T3): two activities, one event: 20 + 30 per run; 0.20 and 1.00 per unit
        runs = self._a_driver("Production runs", "F204RN", "transaction", "batch")
        runs.is_shared = True
        units = self.env["cmc.cost.driver"].create(
            {"name": "Units", "code": "F204UN", "measure_kind": "statistical", "company_id": self.company_a.id})
        others = self.env["cmc.cost.object"]._cmc_ensure_objects(self.env["product.product"].create({"name": "Others"}), company=self.company_a)
        model, activities = self._pool_model([
            ("Schedule the production", runs, 100000, "batch"), ("Set up the machine", runs, 150000, "batch"),
        ])
        self._enter(runs, {self.obj_p1: 4, self.obj_p2: 20, others: 4976})
        self._enter(units, {self.obj_p1: 1000, self.obj_p2: 1000})
        run = self._pool_run(model, output_measure_id=units.id)
        self.assertAlmostEqual(self._rate(run, activities[0]), 20.0, places=2)
        self.assertAlmostEqual(self._rate(run, activities[1]), 30.0, places=2)
        self._assert_costs(run, {self.obj_p1: 200.0, self.obj_p2: 1000.0})
        for obj, unit_cost in ((self.obj_p1, 0.20), (self.obj_p2, 1.00)):
            self.assertAlmostEqual(run.result_ids.filtered(lambda r, obj=obj: r.cost_object_id == obj).unit_cost, unit_cost, places=2)
        self.assertEqual(model.driver_count, 1)

    # ---- zero quantity -----------------------------------------------------

    def _inspection(self):
        inspection = self._a_driver("Inspection hours", "F204IH", "duration", "batch")
        model, _activities = self._pool_model([
            ("Inspect the sampled pieces", inspection, 30000, "batch"), ("Set up the machine", self.setups, 1000, "batch"),
        ])
        self._enter(self.setups, {self.obj_p1: 1})
        return model

    def test_ac11_zero_quantity_with_cost_blocks(self):
        # FS-0403 AC-11: 30,000 with nothing to charge them to: the Analyst reads the driver, the activity and the amount
        run = self._pool_run(self._inspection(), compute=False)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn(MSG_ZERO.partition("%(amount)s")[0] % {"driver": "Inspection hours", "activity": "Inspect the sampled pieces"}, str(caught.exception))
        self.assertIn("30,000.00", str(caught.exception))
        self.assertEqual(run.state, "draft")

    def test_ac11_outside_a_version_is_still_reported_only(self):
        # DL-366: without a version the activity cost stays "unallocated", as today
        center = self._a_center("Free center")
        self._a_cost(center, 30000)
        free = self.env["cmc.abc.activity"].create({
            "name": "Free work", "code": "F204FREE", "company_id": self.company_a.id, "cost_level": "batch", "driver_id": self.setup_hours.id})
        resource = self.env["cmc.abc.resource"].create({"name": "Free", "code": "F204FREE", "center_id": center.id, "company_id": self.company_a.id})
        run = self.env["cmc.abc.run"].create({
            "name": "Free", "company_id": self.company_a.id, "date_from": JAN_FROM, "date_to": JAN_TO,
            "resource_line_ids": [Command.create({"resource_id": resource.id, "activity_id": free.id, "percent": 100})],
        })
        run.action_compute()
        self.assertAlmostEqual(run.unallocated_amount, 30000.0, places=2)

    # ---- US-05: intermediate objects ----------------------------------------

    def _urgencies(self, handled=1, orders=(20, 10)):
        """12,000 of "Handle the urgencies" -> Urgent orders -> C08 20 / C09 10; C10 is a customer without urgencies."""
        handling = self._a_driver("Urgencies handled", "F204UH", "transaction", "batch")
        urgent = self._a_driver("Urgent orders", "F204UO", "transaction", "customer")
        intermediate = self.env(user=self.controller)["cmc.abc.intermediate"].create({
            "name": "Urgent orders", "company_id": self.company_a.id, "cost_object_driver_id": urgent.id,
        })
        customers = [self._a_customer(name)[1] for name in ("C08", "C09", "C10")]
        self._enter(handling, {intermediate.cost_object_id: handled})
        self._enter(urgent, dict(zip(customers, orders)))
        model, _activity = self._pool_model([("Handle the urgencies", handling, 12000, "batch")])
        return model, intermediate.cost_object_id, customers

    def test_ac12_intermediate_object_passes_to_the_customers(self):
        # FS-0403 AC-12: the urgencies reach who asked for them, 400 per urgent order
        model, urgent, (c08, c09, c10) = self._urgencies()
        self.assertRecordValues(urgent, [{"cost_role": "intermediate", "display_name": "Urgent orders", "company_id": self.company_a.id}])
        run = self._pool_run(model)
        self._assert_costs(run, {urgent: 12000.0, c08: 8000.0, c09: 4000.0})
        self.assertAlmostEqual(run.result_ids.filtered(lambda r: r.cost_object_id == urgent).forwarded_amount, 12000.0, places=2)
        self.assertNotIn(c10, run.result_ids.cost_object_id)
        self.assertAlmostEqual(run.total_object_cost, 12000.0, places=2)

    def test_computed_again_reads_the_corrected_quantities(self):
        # RN-177: edges read from the quantities follow them; an edge the user touched is the user's
        orders = self._a_driver("Orders", "F204RO", "transaction", "customer")
        (c1, c2) = (self._a_customer(name)[1] for name in ("R1", "R2"))
        facts = self._enter(orders, {c1: 50, c2: 50})
        model, _activity = self._pool_model([("Handle the orders", orders, 10000, "customer")])
        run = self._pool_run(model)
        self._assert_costs(run, {c1: 5000.0, c2: 5000.0})
        self.assertTrue(all(run.line_ids.mapped("prefilled")))
        facts[0].quantity, facts[1].quantity = 90, 30
        run.action_reset_to_draft()
        run.action_compute()
        self._assert_costs(run, {c1: 7500.0, c2: 2500.0})
        run.action_reset_to_draft()
        run.line_ids.filtered(lambda ln: ln.cost_object_id == c1).driver_qty = 10
        run.action_compute()
        self._assert_costs(run, {c1: 2500.0, c2: 7500.0})
        run.action_reset_to_draft()
        run.action_cmc_prefill_lines()
        run.line_ids.filtered(lambda ln: ln.cost_object_id == c1).unlink()
        run.action_compute()
        self._assert_costs(run, {c2: 10000.0})

    def test_edge_added_by_hand_freezes_its_activity(self):
        orders = self._a_driver("Orders", "F204RO", "transaction", "customer")
        (c1, c2) = (self._a_customer(name)[1] for name in ("R1", "R2"))
        self._enter(orders, {c1: 50})
        model, activity = self._pool_model([("Handle the orders", orders, 10000, "customer")])
        run = self._pool_run(model, compute=False)
        run.line_ids = [Command.create({"activity_id": activity.id, "cost_object_id": c2.id, "driver_qty": 150})]
        self.assertFalse(any(run.line_ids.mapped("prefilled")), "the mark says what Compute does")
        run.action_compute()
        self._assert_costs(run, {c1: 2500.0, c2: 7500.0})

    def test_compute_fills_the_activity_left_without_edges(self):
        calls, orders = (self._a_driver(name, "F204R%s" % name[0], "transaction", "customer") for name in ("Calls", "Orders"))
        (c1, c2) = (self._a_customer(name)[1] for name in ("R1", "R2"))
        self._enter(orders, {c1: 50, c2: 50})
        model, activities = self._pool_model([("Answer", calls, 1000, "customer"), ("Handle", orders, 10000, "customer")])
        run = self._pool_run(model, compute=False)
        run.line_ids = [Command.clear(), Command.create({"activity_id": activities[0].id, "cost_object_id": c1.id, "driver_qty": 7})]
        run.action_compute()
        self._assert_costs(run, {c1: 6000.0, c2: 5000.0})

    def test_cost_object_is_found_by_name(self):
        # the list of "To object" showed every object whatever the user typed
        (_p1, one), (_p2, two) = self._a_customer("Quercia Uno"), self._a_customer("Betulla Due")
        Objects = self.env(user=self.analyst)["cmc.cost.object"]
        self.assertEqual([key for key, _name in Objects.name_search("quercia")], one.ids)
        self.assertIn(two, Objects.search([("display_name", "not ilike", "quercia")]))
        self.assertNotIn(one, Objects.search([("display_name", "not ilike", "quercia")]))
        self.assertLessEqual(one | two, Objects.search([("display_name", "ilike", "")]))

    def test_computed_again_refreshes_the_intermediate_objects(self):
        model, urgent, (c08, c09, _c10) = self._urgencies()
        run = self._pool_run(model)
        self.env["cmc.measure.quantity"].search([("cost_object_id", "=", c09.id), ("driver_id.code", "=", "F204UO")]).quantity = 20
        run.action_reset_to_draft()
        run.action_compute()
        self._assert_costs(run, {urgent: 12000.0, c08: 6000.0, c09: 6000.0})

    def test_ac12_prefill_twice_keeps_the_edges(self):
        # FS-0403 AC-12: the object -> object edges are replaced, not appended
        run = self._pool_run(self._urgencies()[0], compute=False)
        self.assertEqual(len(run.line_ids), 3)
        run.action_cmc_prefill_lines()
        self.assertEqual(len(run.line_ids), 3)

    def test_ac12_intermediate_without_quantity_blocks(self):
        # FS-0403 par. 5.3: an intermediate object is no place for cost to rest: same block as AC-11
        run = self._pool_run(self._urgencies(orders=())[0], compute=False)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn(MSG_ZERO_OBJECT.partition("%(amount)s")[0] % {"driver": "Urgent orders", "cost_object": "Urgent orders"}, str(caught.exception))

    def test_ac12_intermediate_needs_its_driver(self):
        # FS-0403 par. 5.3: without the cost-object driver the cost would stop there
        with self.assertRaises(ValidationError):
            self.env["cmc.abc.intermediate"].create({"name": "Transport", "company_id": self.company_a.id, "cost_object_driver_id": False})
        with self.assertRaises(ValidationError):
            self.obj_p1.write({"cost_role": "intermediate", "cost_object_driver_id": False})

    def test_us05_object_hierarchy(self):
        # FS-0403 par. 5.3: customer -> channel -> market: a tree, never a loop
        parent, child = self._a_customer("Channel")[1], self._a_customer("Customer")[1]
        child.with_user(self.controller).parent_id = parent
        self.assertEqual(child.parent_id, parent)
        self.assertEqual(child.cost_role, "final")
        with self.assertRaises(ValidationError):
            parent.parent_id = child

    # ---- FS-0412 -----------------------------------------------------------

    def test_fs0412_ac06_versions_with_the_figures_of_the_spec(self):
        # FS-0412 AC-06: Model 0 by number, Model 1 by hours, on the same counted work orders: P1 50,000 -> 10,344.83, total unchanged
        self._a_workorders(self.p1, 100, 15)
        self._a_workorders(self.p2, 20, 360)
        self._count_from_documents(self.setups, self._setup_rule_vals())
        self._count_from_documents(self.setup_hours, self._setup_hours_vals())
        model, setup = self._pool_model([("Set up the machine", self.setups, 60000, "batch")], name="Model 0")
        self._approve(model)
        new = self._a_new_version(model)
        new.activity_ids.filtered(lambda a: a.origin_id == setup).with_user(self.controller).driver_id = self.setup_hours
        base, after = self._pool_run(model), self._pool_run(new)
        compare = self.env(user=self.analyst)["cmc.abc.version.compare"].create({"base_run_id": base.id, "new_run_id": after.id})
        compare.action_compute()
        for obj, before, now, percent in ((self.obj_p1, 50000.0, 10344.83, -79.31), (self.obj_p2, 10000.0, 49655.17, 396.55)):
            line = compare.line_ids.filtered(lambda row, obj=obj: row.cost_object_id == obj)
            self.assertAlmostEqual(line.base_amount, before, places=2)
            self.assertAlmostEqual(line.new_amount, now, places=2)
            self.assertAlmostEqual(line.difference_percent, percent, places=2)
        self.assertAlmostEqual(compare.base_total, 60000.0, places=2)
        self.assertAlmostEqual(compare.new_total, 60000.0, places=2)
        self.assertIn("driver changed: transaction → duration", "\n".join(compare.log_ids.mapped("description")))

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0403 par. 11: the Italian user reads the text of the spec
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0403Count(Fs0403Case):
    # ---- US-03: work orders ---------------------------------------------------

    def _setup_orders(self):
        """The work orders of AC-04 and the ones that must stay out: another phase, not finished, finished in February."""
        p1, p2 = self._a_workorders(self.p1, 100, 15), self._a_workorders(self.p2, 20, 360)
        self._a_workorders(self.p1, 1, 30, name="Run")
        self._a_workorders(self.p1, 1, 30, finish=False)
        self._a_workorders(self.p1, 1, 30, when="2027-02-10 10:00:00")
        self._count_from_documents(self.setups, self._setup_rule_vals())
        self._count_from_documents(self.setup_hours, self._setup_hours_vals())
        return p1, p2

    def test_ac04_count_from_the_work_orders(self):
        # FS-0403 AC-04: number and hours of the set-ups of January, by product
        self._setup_orders()
        self._count(self.setups | self.setup_hours)
        self.assertEqual(self._quantities(self.setups), {self.obj_p1: 100.0, self.obj_p2: 20.0})
        self.assertEqual(self._quantities(self.setup_hours), {self.obj_p1: 25.0, self.obj_p2: 120.0})
        facts = self._facts(self.setups) | self._facts(self.setup_hours)
        self.assertEqual(set(facts.mapped("origin")), {"automatic"})
        self.assertEqual(facts.company_id, self.company_a)

    def test_ac04_quantity_opens_its_documents(self):
        # FS-0403 AC-04 / par. 7.1 step 3: the 20 work orders of P2, for who may read them
        p1, p2 = self._setup_orders()
        self._count(self.setups | self.setup_hours)
        planner = self._a_user("f204_planner", "cmc_base.group_cmc_user,mrp.group_mrp_user")
        for driver in (self.setups, self.setup_hours):
            for obj, orders in ((self.obj_p1, p1), (self.obj_p2, p2)):
                fact = self._facts(driver).filtered(lambda f, obj=obj: f.cost_object_id == obj)
                action = fact.with_user(planner).action_cmc_open_documents()
                self.assertEqual(action["res_model"], "mrp.workorder")
                self.assertEqual(self.env["mrp.workorder"].with_user(planner).search(action["domain"]).sorted("id"), orders.sorted("id"))

    def test_ac04_documents_stay_closed_without_rights(self):
        # DL-368: the figure reaches the Analyst, the documents behind it do not (sales orders: a bridge may open the work orders to him)
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        self.assertFalse(self.env["sale.order"].with_user(self.analyst).has_access("read"))
        driver = self._document_driver()
        self._count(driver)
        fact = self._facts(driver).with_user(self.analyst)
        self.assertRecordValues(fact, [{"quantity": 1.0, "cost_object_id": customer.id}])
        with self.assertRaises(AccessError):
            fact.action_cmc_open_documents()

    def test_ac05_recount_after_a_cancelled_document(self):
        # FS-0403 AC-05: 20 -> 19 set-ups, 120 -> 114 hours, and the difference is there to read
        _p1, p2 = self._setup_orders()
        first = self._count(self.setups | self.setup_hours)
        self.assertFalse(any(first.line_ids.mapped("is_changed")), "the first count has nothing to differ from")
        p2[0].action_cancel()
        again = self._count(self.setups | self.setup_hours)
        self.assertEqual(self._quantities(self.setups)[self.obj_p2], 19.0)
        self.assertEqual(self._quantities(self.setup_hours)[self.obj_p2], 114.0)
        changed = again.line_ids.filtered("is_changed")
        self.assertEqual(changed.cost_object_id, self.obj_p2)
        self.assertRecordValues(changed.sorted(lambda line: line.quantity), [
            {"driver_id": self.setups.id, "date": JAN_FROM, "previous_quantity": 20.0, "quantity": 19.0, "difference": -1.0},
            {"driver_id": self.setup_hours.id, "date": JAN_FROM, "previous_quantity": 120.0, "quantity": 114.0, "difference": -6.0},
        ])

    def test_ac05_object_that_disappears(self):
        # FS-0403 AC-05: a quantity that goes to zero is a difference too, not a missing row
        self._need("sale.order")
        partner, customer = self._a_customer("C08")
        order = self._a_sale(partner)
        driver = self._document_driver()
        self._count(driver)
        order._action_cancel()
        line = self._count(driver).line_ids
        self.assertRecordValues(line, [{
            "cost_object_id": customer.id, "previous_quantity": 1.0, "quantity": 0.0, "difference": -1.0, "is_changed": True}])
        self.assertFalse(self._facts(driver))

    # ---- hand quantities and the lock ------------------------------------------

    def test_ac10_manual_quantity_has_author_and_date(self):
        # FS-0403 AC-10: 5,400 sales visits typed by the Analyst
        visits = self._a_driver("Sales visits", "F204SV", "transaction", "customer")
        fact = self._enter(visits, {self._a_customer("C08")[1]: 5400})
        self.assertRecordValues(fact, [{"quantity": 5400.0, "origin": "manual", "author_id": self.analyst.id}])
        self.assertTrue(fact.entered_on)

    def test_ac10_count_leaves_the_manual_quantities(self):
        # FS-0403 par. 5.2: a quantity somebody took over is not replaced by a count
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        driver = self._document_driver()
        self._enter(driver, {customer: 7})
        self._count(driver)
        self.assertEqual(self._quantities(driver), {customer: 7.0})

    def _confirmed_visits(self):
        visits = self._a_driver("Sales visits", "F204SV", "transaction", "customer")
        fact = self._enter(visits, {self._a_customer("C08")[1]: 5400})
        model, _activity = self._pool_model([("Visit the customers", visits, 972000, "customer")])
        self._approve(model)
        run = self._pool_run(model)
        return fact, run

    def test_ac14_confirmed_run_locks_its_quantities(self):
        # FS-0403 AC-14: neither the Analyst nor the Controller moves a quantity a confirmed run stands on
        fact, run = self._confirmed_visits()
        fact.quantity = 5300  # computed, not confirmed: still open
        fact.quantity = 5400
        run.with_user(self.controller).action_cmc_confirm()
        for user in (self.analyst, self.controller):
            with self.subTest(user=user.login):
                with self._a_refused(MSG_LOCKED):
                    fact.with_user(user).quantity = 5000
                with self._a_refused(MSG_LOCKED):
                    fact.with_user(user).unlink()
        self.assertAlmostEqual(fact.quantity, 5400.0)

    def test_ac14_reopened_run_frees_its_quantities(self):
        # FS-0403 AC-14: the way out the message points to
        fact, run = self._confirmed_visits()
        run.with_user(self.controller).action_cmc_confirm()
        run.with_user(self.controller).action_cmc_unconfirm()
        run.with_user(self.controller).action_reset_to_draft()
        fact.quantity = 5000
        self.assertAlmostEqual(fact.quantity, 5000.0)

    def test_ac14_other_periods_and_drivers_stay_open(self):
        # FS-0403 AC-14: the lock is the period and the drivers of the run, nothing more
        fact, run = self._confirmed_visits()
        run.with_user(self.controller).action_cmc_confirm()
        other = self._enter(self.pieces, {self.obj_p1: 3})
        other.quantity = 4
        february = fact.with_user(self.analyst).copy({"date": date(2027, 2, 1)})
        february.quantity = 10
        self.assertAlmostEqual(other.quantity, 4.0)
        self.assertAlmostEqual(february.quantity, 10.0)

    def test_ac14_count_of_a_confirmed_period(self):
        # FS-0403 AC-14: the count is refused; the nightly refresh passes by without failing and without moving the quantities
        partner, customer = self._a_customer("C08")
        order = self._a_sale(partner)
        driver = self._document_driver()
        model, _activity = self._pool_model([("Enter the orders", driver, 1000, "batch")])
        self._approve(model)
        self._pool_run(model).with_user(self.controller).action_cmc_confirm()
        order._action_cancel()
        with self._a_refused(MSG_LOCKED):
            self._count(driver)
        self.env["cmc.measure.quantity"]._cmc_refresh_feeders(JAN_FROM, JAN_TO, company=self.company_a)
        self.assertEqual(self._quantities(driver), {customer: 1.0})

    # ---- what a rule can count ---------------------------------------------------

    def test_order_is_shared_among_its_rows(self):
        # FS-0403 par. 5.4 / 15: an order of several products is one order, shared by rows and not by value
        partner = self._a_customer("C08")[0]
        self._a_sale(partner, [self.p1, self.p1, self.p1, self.p2])
        self._a_sale(partner, [self.p2])
        driver = self._document_driver(object_path="order_line.product_id")
        self._count(driver)
        self.assertEqual(self._quantities(driver), {self.obj_p1: 0.75, self.obj_p2: 1.25})

    def test_distinct_counts_an_object_once(self):
        # FS-0403 par. 5.4 "active customers": one per customer, however many documents
        c08, c09 = self._a_customer("C08"), self._a_customer("C09")
        for partner in (c08[0], c08[0], c08[0], c09[0]):
            self._a_sale(partner)
        driver = self._document_driver(count_kind="distinct")
        self._count(driver)
        self.assertEqual(self._quantities(driver), {c08[1]: 1.0, c09[1]: 1.0})

    def test_distinct_over_the_year(self):
        # FS-0403 par. 5.4 "active products": a product moved in January is still active in March; not the year after
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        driver = self._document_driver(count_kind="distinct", date_window="year")
        march = date(2027, 3, 1)
        self._count(driver, date_from=march, date_to=date(2027, 3, 31))
        self.assertEqual(self._quantities(driver, march), {customer: 1.0})
        self._count(driver, date_from=date(2028, 1, 1), date_to=date(2028, 1, 31))
        self.assertFalse(self._facts(driver, date(2028, 1, 1)))

    def test_all_on_one_object(self):
        # FS-0403 par. 7.1 step 5: the urgent orders of the month go to the intermediate object
        for name in ("C08", "C09"):
            self._a_sale(self._a_customer(name)[0])
        urgent = self.env["cmc.abc.intermediate"].create({
            "name": "Urgent orders", "company_id": self.company_a.id, "cost_object_driver_id": self.customer_orders.id})
        driver = self._document_driver(object_path=False, cost_object_id=urgent.cost_object_id.id)
        self._count(driver)
        self.assertEqual(self._quantities(driver), {urgent.cost_object_id: 2.0})

    def test_supplier_is_not_a_customer(self):
        # FS-0403 par. 5.4 "per supplier": the same partner can be both
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        driver = self._document_driver(object_type="supplier")
        self._count(driver)
        obj = self._facts(driver).cost_object_id
        self.assertEqual((obj.object_type, obj.res_id), ("supplier", partner.id))
        self.assertNotEqual(obj, customer)

    def test_rules_of_a_driver_add_up(self):
        # FS-0403 par. 5.4 "invoices / credit notes": two rules, one quantity
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        self._a_sale(partner, confirm=False)
        driver = self._document_driver()
        driver.count_rule_ids = [Command.create(self._rule_vals(document_domain="[('state', '=', 'draft')]"))]
        self._count(driver)
        self.assertEqual(self._quantities(driver), {customer: 2.0})

    def test_document_without_object_is_told(self):
        # FS-0403 par. 2 (traceable quantities): what cannot be attributed is not counted, and it is said
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        team = self.env["crm.team"].create({"name": "Shops", "company_id": self.company_a.id})
        order = self._a_sale(partner)
        order.team_id = team
        (self.env["sale.order"].search([("company_id", "=", self.company_a.id)]) - order).team_id = False
        driver = self._document_driver(object_path="team_id")
        count = self._count(driver)
        self.assertEqual(self._facts(driver).mapped("quantity"), [1.0])
        self.assertEqual(self._facts(driver).cost_object_id.object_type, "channel")
        self.assertIn("1", count.warning)

    def test_count_without_drivers_takes_all_the_active_ones(self):
        # FS-0403 par. 7.1 step 2: the Analyst picks the period only; an archived driver stays out
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        one, off = self._document_driver("F204D1"), self._document_driver("F204D2")
        off.active = False
        self._count()
        self.assertEqual(self._quantities(one), {customer: 1.0})
        self.assertFalse(self._facts(off))

    def test_count_of_two_months(self):
        # FS-0403 par. 5.2: a quantity belongs to its month
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        self._a_sale(partner, when="2027-02-10 10:00:00")
        driver = self._document_driver()
        self._count(driver, date_to=date(2027, 2, 28))
        for month in (JAN_FROM, date(2027, 2, 1)):
            self.assertEqual(self._quantities(driver, month), {customer: 1.0})

    def test_count_query_count(self):
        # access cost: documents grow with use: 40 orders of 40 customers cost what 3 cost
        def cost(size, code, day):
            partners = self.env["res.partner"].create([{"name": "%s %s" % (code, i)} for i in range(size)])
            with freeze_time(day):
                self.env["sale.order"].with_company(self.company_a).create([
                    {"partner_id": p.id, "company_id": self.company_a.id, "order_line": [Command.create({"product_id": self.p1.id})]} for p in partners])
            driver = self._document_driver(code, document_domain="[]", object_path="partner_id")
            month = date(day.year, day.month, 1)
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            self._count(driver, date_from=month, date_to=date(day.year, day.month, 28 if day.month == 2 else 31))
            self.env.flush_all()
            total = self.cr.sql_log_count - start
            self.assertEqual(len(self._facts(driver, month)), size)
            return total

        self._need("sale.order")
        cost(1, "F204Q0", datetime(2027, 5, 10))  # warm the caches of the registry
        small = cost(3, "F204Q1", datetime(2027, 1, 10))
        self.assertLessEqual(cost(40, "F204Q2", datetime(2027, 3, 10)), small + 10)

    def test_split_count_query_count(self):
        # access cost: sharing an order among its rows must not read the orders one by one
        self._need("sale.order")
        partner = self._a_customer("C08")[0]
        products = self.env["product.product"].create([{"name": "Q%s" % i} for i in range(40)])

        def cost(size, code, day):
            with freeze_time(day):
                self.env["sale.order"].with_company(self.company_a).create([
                    {"partner_id": partner.id, "company_id": self.company_a.id,
                     "order_line": [Command.create({"product_id": products[i].id}), Command.create({"product_id": self.p1.id})]} for i in range(size)])
            driver = self._document_driver(code, document_domain="[]", object_path="order_line.product_id")
            month = date(day.year, day.month, 1)
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            self._count(driver, date_from=month, date_to=date(day.year, day.month, 31))
            self.env.flush_all()
            total = self.cr.sql_log_count - start
            self.assertAlmostEqual(self._quantities(driver, month)[self.obj_p1], size / 2)
            return total

        cost(1, "F204Q0", datetime(2027, 5, 10))
        small = cost(3, "F204Q1", datetime(2027, 1, 10))
        self.assertLessEqual(cost(40, "F204Q2", datetime(2027, 3, 10)), small + 10)

    # ---- who does what -------------------------------------------------------------

    def test_role_only_the_controller_defines_the_rules(self):
        # FS-0403 par. 3 / DL-368: a rule decides what is read, so only the Controller writes one; everybody of CMC reads it
        self._need("sale.order")
        driver = self._document_driver()
        rule = driver.count_rule_ids
        for user in (self.analyst, self.direction, self.responsible):
            with self.subTest(user=user.login):
                self.assertEqual(rule.with_user(user).document_model, "sale.order")
                with self.assertRaises(AccessError):
                    self.env(user=user)["cmc.abc.count.rule"].create(self._rule_vals(driver_id=driver.id))
                with self.assertRaises(AccessError):
                    rule.with_user(user).document_domain = "[]"
                with self.assertRaises(AccessError):
                    rule.with_user(user).unlink()
                with self.assertRaises(AccessError):
                    driver.with_user(user).in_wish_list = True

    def test_role_intermediates_belong_to_the_controller(self):
        # FS-0403 par. 3: the Analyst uses the intermediate objects, he does not define them
        with self.assertRaises(AccessError):
            self.env(user=self.analyst)["cmc.abc.intermediate"].create(
                {"name": "Transport", "company_id": self.company_a.id, "cost_object_driver_id": self.customer_orders.id})

    def test_role_only_analyst_and_controller_count(self):
        # FS-0403 par. 3: Direction and center managers look at the quantities, they do not launch the count
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        driver = self._document_driver()
        for user in (self.direction, self.responsible):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self._count(driver, user=user)
        self._count(driver, user=self.controller)
        self.assertEqual(self._quantities(driver), {customer: 1.0})
        self.assertEqual(self._facts(driver).with_user(self.direction).quantity, 1.0)

    def test_role_responsible_sees_the_drivers_of_his_activities(self):
        # FS-0403 par. 3: Mario (Purchasing) reads the quantities of the drivers of his activities, not those of the Press department
        mine = self._enter(self.purchase_orders, {self.obj_p1: 5})
        other = self._enter(self.setup_hours, {self.obj_p1: 30})
        seen = self.env(user=self.responsible)["cmc.measure.quantity"].search([("id", "in", (mine | other).ids)])
        self.assertEqual(seen.ids, mine.ids)
        self.assertEqual(seen.quantity, 5.0)
        with self.assertRaises(AccessError):
            seen.quantity = 6

    def test_other_company_is_not_counted(self):
        # DL-368: the count reads with more rights than the user: the company of the count is the only limit left
        self._need("sale.order")
        company_b = self.env["res.company"].create({"name": "CMC F2-04 B"})
        partner, customer = self._a_customer("C08")
        self._a_sale(partner)
        self._a_sale(partner, company=company_b)
        driver = self._document_driver()
        self.controller.company_ids = [Command.link(company_b.id)]
        both = self.env(user=self.controller, context=dict(self.env.context, allowed_company_ids=(self.company_a | company_b).ids))
        both["cmc.abc.count"].create({
            "date_from": JAN_FROM, "date_to": JAN_TO, "company_id": self.company_a.id, "driver_ids": [Command.set(driver.ids)],
        }).action_cmc_count()
        self.assertEqual(self._quantities(driver), {customer: 1.0})
        self.assertEqual(self._facts(driver).company_id, self.company_a)

    def test_count_of_a_company_of_others_is_refused(self):
        # DL-368: an Analyst of A cannot have the documents of B counted for him
        self._need("sale.order")
        company_b = self.env["res.company"].create({"name": "CMC F2-04 B"})
        driver = self._document_driver()
        with self.assertRaises(UserError):
            self._count(driver, company_id=company_b.id)


@tagged("post_install", "-at_install")
class TestFs0403Reader(CompanyDayMixin, Fs0403Case):
    def _rule(self, **vals):
        self._need("sale.order")
        return self._document_driver(**vals).count_rule_ids

    # ---- which documents ----------------------------------------------------------

    def test_allow_list_is_closed(self):
        # DL-368: the installed types of the list and nothing else: no users, no employees, no settings
        mixin = self.env["cmc.abc.document.mixin"]
        self.assertTrue(mixin._abstract)
        models = {model for model, _label in mixin._cmc_document_models()}
        self.assertEqual(models, {model for model in DOCUMENT_MODELS if model in self.env})
        selection = self.env["cmc.abc.count.rule"].fields_get(["document_model"])["document_model"]["selection"]
        self.assertEqual({model for model, _label in selection}, models)

    def test_model_outside_the_list_is_refused(self):
        # DL-368: refused by the server, whatever the client sends (a Selection alone does not stop a create)
        for model in ("res.users", "ir.config_parameter", "no.such.model"):
            with self.subTest(model=model):
                self._assert_not_valid("The document type is not valid", document_model=model, document_domain="[]", date_field="create_date")

    def test_documents_of_the_span(self):
        # FS-0403 par. 5.1: the reference date decides, the last day is whole. DL-547: the days are those of the company (Italy)
        self._set_company_zone(self.company_a)
        partner = self._a_customer("C08")[0]
        inside = self._a_sale(partner, when="2026-12-31 23:00:00") | self._a_sale(partner, when="2027-01-31 22:59:59")
        self._a_sale(partner, when="2026-12-31 22:59:59")
        self._a_sale(partner, when="2027-01-31 23:00:00")
        documents = self._rule().with_user(self.analyst)._cmc_documents(JAN_FROM, JAN_TO, self.company_a)
        self.assertEqual(documents.ids and sorted(documents.ids), sorted(inside.ids))

    def test_count_does_not_depend_on_the_time_zone(self):
        # invariant 4: the same documents give the same months to everybody
        partner, customer = self._a_customer("C08")
        self._a_sale(partner, when="2027-01-01 02:00:00")
        driver = self._document_driver()
        self.analyst.tz = "America/New_York"
        self.env(user=self.analyst, context=dict(self.env.context, tz="America/New_York"))["cmc.abc.count"].create({
            "date_from": JAN_FROM, "date_to": JAN_TO, "company_id": self.company_a.id, "driver_ids": [Command.set(driver.ids)],
        }).action_cmc_count()
        self.assertEqual(self._quantities(driver), {customer: 1.0})

    def test_order_after_midnight_counts_in_the_month_of_the_company(self):
        # DL-547: 00:30 of 1 February and of 1 July in Italy, still the month before in UTC
        self._set_company_zone(self.company_a)
        partner, customer = self._a_customer("C08")
        driver = self._document_driver()
        self._a_sale(partner, when="2027-01-31 23:30:00")
        self._a_sale(partner, when="2027-06-30 22:30:00")
        for env in self._callers(self.analyst):
            env["cmc.abc.count"].create({
                "date_from": JAN_FROM, "date_to": date(2027, 7, 31), "company_id": self.company_a.id, "driver_ids": [Command.set(driver.ids)],
            }).action_cmc_count()
            counts = [self._quantities(driver, date(2027, month, 1)) for month in (1, 2, 6, 7)]
            self.assertEqual(counts, [{}, {customer: 1.0}, {}, {customer: 1.0}])

    def test_cancelled_documents_never_count(self):
        # FS-0403 par. 7.2: also with a filter that says nothing about the state
        partner = self._a_customer("C08")[0]
        kept, cancelled = self._a_sale(partner), self._a_sale(partner)
        cancelled._action_cancel()
        self.assertEqual(self._rule(document_domain="[]")._cmc_documents(JAN_FROM, JAN_TO, self.company_a).ids, kept.ids)
        lines = self._document_driver("F204LN", document_model="sale.order.line", document_domain="[]", date_field="order_id.date_order",
                                      object_path="product_id").count_rule_ids
        self.assertEqual(lines._cmc_documents(JAN_FROM, JAN_TO, self.company_a).ids, kept.order_line.ids)

    def test_object_of_a_document(self):
        # plan contract: a path leads to the cost object, created if it is the first time
        partner, customer = self._a_customer("C08")
        order = self._a_sale(partner)
        rule = self._rule()
        self.assertEqual(rule._cmc_document_object(order, "partner_id"), customer)
        self.assertEqual(rule._cmc_document_object(order.order_line, "order_id.partner_id"), customer)
        order.team_id = False
        self.assertFalse(rule._cmc_document_object(order, "team_id"))

    # ---- refused at save ------------------------------------------------------------

    def _assert_not_valid(self, start, **vals):
        with self.assertRaises(ValidationError) as caught:
            self._document_driver(**vals)
        self.assertTrue(str(caught.exception).startswith(start), str(caught.exception))

    def test_wrong_filter_is_refused(self):
        # DL-368: a broken filter is refused when it is written, not at the end of the month
        self._need("sale.order")
        for domain in ("[('state', '=', 'sale'", "state = sale", "{'state': 'sale'}", "[('state', 'is', 'sale')]", "[('no_such_field', '=', 1)]",
                       "[('partner_id.no_such_field', '=', 1)]", "['&', ('state', '=', 'sale')]", "__import__('os').getcwd()"):
            with self.subTest(domain=domain):
                self._assert_not_valid("The document filter is not valid", document_domain=domain)

    def test_filter_checked_again_when_the_document_changes(self):
        # DL-368: the filter of the orders does not fit the deliveries
        rule = self._rule(document_domain="[('order_line', '!=', False)]")
        self._need("stock.picking")
        with self.assertRaises(ValidationError):
            rule.write({"document_model": "stock.picking", "date_field": "date_done"})

    def test_filter_on_a_restricted_field_is_refused(self):
        # DL-368: the count reads with sudo: a filter must not answer questions the Controller may not ask
        self._need("sale.order")
        if not self.env["account.analytic.line"]._fields.get("employee_id"):
            self.skipTest("hr_timesheet is not installed")
        self.assertFalse(self.controller.has_group("hr.group_hr_user"))
        for domain in ("[('employee_id.private_phone', '!=', False)]", "[('employee_id', 'any', [('private_phone', '!=', False)])]",
                       "['!', ('employee_id.private_phone', '=', False)]"):
            with self.subTest(domain=domain):
                self._assert_not_valid(
                    "The document filter is not valid", document_model="account.analytic.line", date_field="date", document_domain=domain,
                    object_path="partner_id")

    def test_filter_that_hides_a_restricted_field_is_refused(self):
        # security: a tuple, an upper case operator or "id any" must not skip the check of the reserved fields: the filter runs in sudo
        self._need("sale.order")
        if not self.env["account.analytic.line"]._fields.get("employee_id"):
            self.skipTest("hr_timesheet is not installed")
        hidden = "('private_phone', '!=', False)"
        for domain in ("[('employee_id', 'any', (%s,))]", "[('employee_id', 'not any', (%s,))]", "[('employee_id', 'ANY', [%s])]",
                       "[('id', 'any', [('employee_id', 'any', [%s])])]", "[('employee_id', 'any', {%s: 1})]"):
            with self.subTest(domain=domain):
                self._assert_not_valid(
                    "The document filter is not valid", document_model="account.analytic.line", date_field="date", document_domain=domain % hidden,
                    object_path="partner_id")
        with self.subTest(domain="tuple on visible fields"):
            self._document_driver(
                "F204TU", document_model="account.analytic.line", date_field="date", object_path="partner_id",
                document_domain="[('employee_id', 'any', (('name', '!=', False),))]")

    def test_wrong_date_field_is_refused(self):
        # FS-0403 par. 5.1: a stored date or datetime of the document
        self._need("sale.order")
        for date_field in (False, "no_such_field", "name", "partner_id"):
            with self.subTest(date_field=date_field):
                self._assert_not_valid("The reference date is not valid", date_field=date_field)

    def test_wrong_sum_field_is_refused(self):
        # FS-0403 par. 5.1: a sum needs a stored number
        self._need("sale.order")
        for sum_field in (False, "no_such_field", "name", "partner_id"):
            with self.subTest(sum_field=sum_field):
                self._assert_not_valid("The field to add up is not valid", count_kind="sum", sum_field=sum_field)

    def test_wrong_path_is_refused(self):
        # FS-0403 par. 5.1: the path ends on something that is a cost object
        self._need("sale.order")
        for path in ("no_such_field", "partner_id.no_such_field", "name", "currency_id", "partner_id.name"):
            with self.subTest(path=path):
                self._assert_not_valid("The path to the cost object is not valid", object_path=path)

    def test_zero_divisor_is_refused(self):
        # FS-0403 par. 5.1: the unit conversion divides
        self._need("sale.order")
        for divisor in (0, -60):
            with self.subTest(divisor=divisor), self.assertRaises(ValidationError):
                self._document_driver(divisor=divisor)

    # ---- shipped drivers ----------------------------------------------------------------

    def _sample(self, xmlid):
        driver = self.env.ref("cmc_abc.%s" % xmlid, raise_if_not_found=False)
        self.assertTrue(driver, "missing contract: shipped driver cmc_abc.%s" % xmlid)
        return driver

    def test_samples_are_shipped_archived(self):
        # FS-0403 par. 5.4: the 14 rows of the catalogue, off until the Controller wants them
        for xmlid, (_model, measure_type, level, _object_type, _kind) in SAMPLES.items():
            with self.subTest(driver=xmlid):
                self.assertRecordValues(self._sample(xmlid), [{
                    "active": False, "company_id": False, "source": "documents", "measure_type": measure_type, "cmc_abc_level": level}])

    def test_samples_have_the_rule_of_the_installed_modules(self):
        # FS-0403 par. 5.4 / DL-368: ready to count where the module is there; no rule on documents that do not exist
        for xmlid, (model, _type, _level, object_type, kind) in SAMPLES.items():
            with self.subTest(driver=xmlid):
                rules = self._sample(xmlid).count_rule_ids
                if model not in self.env:
                    self.assertFalse(rules)
                    continue
                self.assertTrue(rules)
                self.assertEqual(set(rules.mapped("document_model")), {model})
                self.assertEqual(set(rules.mapped("object_type")), {object_type})
                self.assertEqual(set(rules.mapped("count_kind")), {kind})
                for rule in rules:
                    rule._cmc_documents(JAN_FROM, JAN_TO, self.company_a)

    def test_samples_can_be_activated_and_counted(self):
        # FS-0403 par. 7.1 step 1: the Controller switches them on and the count runs, documents or no documents
        drivers = self.env["cmc.cost.driver"]
        for xmlid, (model, *_rest) in SAMPLES.items():
            driver = self._sample(xmlid).with_user(self.controller)
            if model in self.env:
                driver.active = True
                drivers |= driver
            else:
                with self.subTest(driver=xmlid), self._a_refused(MSG_RULE):
                    driver.active = True
        self._count(drivers)
        self.assertFalse(self.env["cmc.measure.quantity"].search([("driver_id", "in", drivers.ids), ("company_id", "=", self.company_a.id)]))
        if "sale.order" in self.env:
            self._a_sale(self._a_customer("C08")[0], [self.p1, self.p2])
            self._count(drivers)
            self.assertEqual(self._quantities(self._sample("cmc_abc_driver_sale_orders")), {self.obj_p1: 0.5, self.obj_p2: 0.5})
            self.assertEqual(self._quantities(self._sample("cmc_abc_driver_sale_order_lines")), {self.obj_p1: 1.0, self.obj_p2: 1.0})

    def test_sample_gets_its_rule_when_the_module_arrives(self):
        # DL-368: a module installed after cmc_abc: switching the driver on creates the rule that could not be shipped
        self._need("sale.order")
        driver = self._sample("cmc_abc_driver_sale_orders")
        driver.count_rule_ids.unlink()
        driver.with_user(self.controller).active = True
        self.assertEqual(driver.count_rule_ids.document_model, "sale.order")

    def test_driver_list_query_count(self):
        # access cost: the list of the drivers shows the advice of each one: 40 drivers = 3 drivers
        def drivers_of(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            process = self._a_process(model)
            drivers = self.env["cmc.cost.driver"].create([
                {"name": "V%s" % i, "code": "F204V%s-%s" % (count, i), "measure_type": "duration", "cmc_abc_level": "batch", "company_id": self.company_a.id}
                for i in range(count)])
            self.env["cmc.abc.activity"].create([
                self._a_activity_vals(model, process, "Do work %s" % i, "V%03d" % i, driver=driver) for i, driver in enumerate(drivers)])
            return drivers.with_user(self.controller)

        def cost(drivers):
            self.env.flush_all()
            self.env.invalidate_all()
            start = self.cr.sql_log_count
            drivers.read(["name", "source", "choice_warning", "is_shared"])
            return self.cr.sql_log_count - start

        small, big = drivers_of(3, 2032), drivers_of(40, 2033)
        cost(small)
        self.assertLessEqual(cost(big), cost(small) + 3)
