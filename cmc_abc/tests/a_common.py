"""Shared fixture of the spec 04 (ABC, ABM, TDABC) tests: company, roles, centers, drivers, model versions.

CONTRACT (names beyond docs/plans/2026-12-29-fase2-04-abc.md, fixed by the lot A1 tests)
- ``cmc.abc.model``: ``date_from`` / ``date_to`` required; ``max_activity_count`` (default 60 strategic, 300 operational);
  ``approval_warning`` (Text, computed) and ``approval_confirmed`` (Boolean, DL-370); ``macro_ids``; ``action_cmc_load_sample()``.
  ``state`` moves through the actions only.
- ``cmc.abc.macro``: ``name``, ``model_id``, ``company_id``, ``activity_ids``.
- ``cmc.abc.activity.process_id`` -> ``cmc.abc.activity`` with ``node_type = process``: the same link as ``parent_id`` of an activity,
  so the engine roll-up does not change. ``dictionary_warning`` (Text, computed): non-blocking advice.
- ``cmc.abc.activity.attribute_log_ids`` -> ``cmc.abc.attribute.log``: ``activity_id``, ``attribute_id``, ``value_id``, ``user_id``, ``date``.
- ``cmc.abc.resource.model_id``: code and overlap rules are per version.
- ``cmc.abc.activity.cost``: + ``center_id``, ``macro_id``, ``center_share`` (%, aggregator sum), ``materiality_warning`` (Char).
- ``cmc.abc.campaign`` / ``cmc.abc.campaign.line`` and ``cmc.abc.version.compare``: see the two test files.
- Shipped attributes (company-less, on ``cmc.abc.activity``): VA_CLASS + VA1..VA4 next to VA / BVA / NVA; IMPORTANCE critical / essential /
  necessary / deferrable; PERFORMANCE exceeds / meets / below; IMPROVEMENT I1..I5 (weights 1..5); VARIABILITY flexible / committed.

FIXTURE (company A, January 2027)
  Purchasing (manager Mario) 10,000: CHASE 71 %, RECEIVE 20 %, FILE 3 %, CUSTREC 2 %, ITEMREC 4 % (the last two in one macro-activity).
  Press department 60,000: SETUP 88 % = 52,800, HR 7 % = 4,200 (secondary, all to SETUP), GL 5 % = 3,000 (facility, sustaining).
  SETUP 57,000 by hours P1 30 / P2 144 -> P1 9,827.59; the purchasing activities half and half (5,000 each).
  Objects: P1 14,827.59 + P2 52,172.41 = 67,000 + sustaining 3,000 = 70,000.
"""

from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import mute_logger

JAN_FROM = date(2027, 1, 1)
JAN_TO = date(2027, 1, 31)
JAN_DAY = date(2027, 1, 15)


class AbcModelCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env["res.company"].create({"name": "CMC F2-04 A"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company_a.ids))
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]
        cls.salaries = cls.env["cmc.cost.element"].create({"name": "F2-04 salaries", "code": "F204SAL", "company_id": cls.company_a.id})
        # ---- the four profiles; Mario answers for Purchasing only
        cls.responsible = cls._a_user("f204_mario", "cmc_base.group_cmc_responsible", name="Mario")
        cls.direction = cls._a_user("f204_direction", "cmc_base.group_cmc_direction")
        cls.analyst = cls._a_user("f204_analyst", "cmc_base.group_cmc_user")
        cls.controller = cls._a_user("f204_controller", "cmc_base.group_cmc_manager")
        cls.purchasing = cls._a_center("Purchasing office", manager=cls.responsible)
        cls.press = cls._a_center("Press department")
        # ---- drivers
        cls.setup_hours = cls._a_driver("Setup hours", "F204SH", "duration", "batch")
        cls.setups = cls._a_driver("Number of setups", "F204SN", "transaction", "batch")
        cls.purchase_orders = cls._a_driver("Purchase orders", "F204PO", "transaction", "batch")
        cls.master_records = cls._a_driver("Master data changes", "F204MD", "transaction", "product")
        cls.pieces = cls._a_driver("Pieces inspected", "F204PC", "transaction", "unit")
        cls.customer_orders = cls._a_driver("Customer orders", "F204CO", "transaction", "customer")
        cls.headcount = cls._a_driver("Headcount", "F204HC", "transaction")
        # ---- cost objects and ledger
        cls.p1, cls.p2 = cls.env["product.product"].create([{"name": "F2-04 P1"}, {"name": "F2-04 P2"}])
        cls.obj_p1, cls.obj_p2 = cls.env["cmc.cost.object"]._cmc_ensure_objects(cls.p1 | cls.p2, company=cls.company_a)
        cls._a_cost(cls.purchasing, 10000)
        cls._a_cost(cls.press, 60000)
        if "cmc.abc.model" not in cls.env:
            return  # setUp() names the missing piece, one red per test
        cls.draft_model = cls._a_model("Model 0", kind="strategic")
        cls.approved_model = cls._a_model("Model 1", kind="strategic")
        cls.content = cls._a_content(cls.approved_model)
        cls.approved_model.with_user(cls.controller).action_cmc_approve()

    def setUp(self):
        super().setUp()
        self.assertIn("cmc.abc.model", self.env, "missing contract: model version cmc.abc.model")

    # ---- builders ---------------------------------------------------------

    @classmethod
    def _a_user(cls, login, group, name=None, company=None):
        company = company or cls.company_a
        return new_test_user(
            cls.env, login=login, name=name or login, groups="base.group_user,%s" % group, company_id=company.id, company_ids=[Command.set(company.ids)],
        )

    @classmethod
    def _a_center(cls, name, manager=None):
        return cls.env["account.analytic.account"].create({
            "name": name, "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company_a.id,
            "cmc_manager_id": manager.id if manager else False,
        })

    @classmethod
    def _a_driver(cls, name, code, mtype, level=False):
        return cls.env["cmc.cost.driver"].create({
            "name": name, "code": code, "measure_type": mtype, "cmc_abc_level": level, "company_id": cls.company_a.id,
        })

    @classmethod
    def _a_cost(cls, center, amount, day=JAN_DAY):
        # AD-005: a cost is a negative analytic amount
        return cls.env["account.analytic.line"].create({
            "name": "F2-04 cost", "account_id": center.id, "amount": -amount, "company_id": cls.company_a.id, "date": day,
            "cmc_cost_element_id": cls.salaries.id, "cmc_behavior": "fixed",
        })

    @classmethod
    def _a_model(cls, name, year=2027, **vals):
        return cls.env["cmc.abc.model"].create({
            "name": name, "company_id": cls.company_a.id, "kind": "strategic", "date_from": date(year, 1, 1), "date_to": date(year, 12, 31),
            "assumptions": "5 productive hours out of 8; one average salary", **vals,
        })

    @classmethod
    def _a_process(cls, model, name="Produce", code="P-PROD", **vals):
        return cls.env["cmc.abc.activity"].create({
            "name": name, "code": code, "node_type": "process", "model_id": model.id, "company_id": cls.company_a.id, **vals,
        })

    @classmethod
    def _a_activity_vals(cls, model, process, name, code, center=None, level="batch", driver=None, **vals):
        return {
            "name": name, "code": code, "model_id": model.id, "company_id": cls.company_a.id, "process_id": process.id,
            "center_id": (center or cls.press).id, "activity_type": "primary", "cost_level": level, "driver_id": driver.id if driver else False, **vals,
        }

    @classmethod
    def _a_activity(cls, *args, env=None, **kwargs):
        return (env or cls.env)["cmc.abc.activity"].create(cls._a_activity_vals(*args, **kwargs))

    @classmethod
    def _a_content(cls, model):
        """The dictionary and the resources of the module docstring, in ``model``."""
        c = SimpleNamespace(model=model)
        c.produce = cls._a_process(model)
        c.purchase = cls._a_process(model, "Purchase", "P-PURCH")
        c.setup = cls._a_activity(model, c.produce, "Set up the machine", "A-ATT-01", driver=cls.setup_hours)
        c.hr = cls._a_activity(model, c.produce, "Manage the staff", "A-ATT-02", activity_type="secondary", reassign_driver_id=cls.headcount.id)
        c.ledger = cls._a_activity(model, c.produce, "Keep the general ledger", "A-ATT-03", level="facility")
        buy = {"center": cls.purchasing, "driver": cls.purchase_orders}
        c.chase = cls._a_activity(model, c.purchase, "Chase suppliers", "A-ACQ-01", **buy)
        c.receive = cls._a_activity(model, c.purchase, "Receive goods", "A-ACQ-02", **buy)
        c.file = cls._a_activity(model, c.purchase, "File documents", "A-ACQ-03", **buy)
        c.macro = cls.env["cmc.abc.macro"].create({"name": "Keep the master data", "model_id": model.id, "company_id": cls.company_a.id})
        records = {"center": cls.purchasing, "driver": cls.master_records, "level": "product", "macro_id": c.macro.id}
        c.custrec = cls._a_activity(model, c.purchase, "Keep customer master data", "A-ACQ-04", **records)
        c.itemrec = cls._a_activity(model, c.purchase, "Keep warehouse master data", "A-ACQ-05", **records)
        c.res_press, c.res_purchasing = cls.env["cmc.abc.resource"].create([
            {"name": "Press people", "code": "F204R1", "center_id": cls.press.id, "model_id": model.id, "company_id": cls.company_a.id},
            {"name": "Purchasing people", "code": "F204R2", "center_id": cls.purchasing.id, "model_id": model.id, "company_id": cls.company_a.id},
        ])
        return c

    @classmethod
    def _a_copy_content(cls, content, model):
        """The content of a new version, read through ``origin_id`` (activities) and code (resources)."""
        copy = SimpleNamespace(model=model)
        for key, record in vars(content).items():
            if key == "model":
                continue
            if record._name == "cmc.abc.activity":
                found = model.activity_ids.filtered(lambda a, record=record: a.origin_id == record)
            elif record._name == "cmc.abc.resource":
                found = model.resource_ids.filtered(lambda r, record=record: r.code == record.code)
            else:
                found = model.macro_ids.filtered(lambda m, record=record: m.name == record.name)
            setattr(copy, key, found)
        return copy

    # ---- runs -------------------------------------------------------------

    def _a_run_vals(self, c, setup_qty=(30, 144)):
        def edge(activity, obj, qty):
            return Command.create({"activity_id": activity.id, "cost_object_id": obj.id, "driver_id": activity.driver_id.id, "driver_qty": qty})

        shares = [(c.res_press, {c.setup: 88, c.hr: 7, c.ledger: 5}),
                  (c.res_purchasing, {c.chase: 71, c.receive: 20, c.file: 3, c.custrec: 2, c.itemrec: 4})]
        edges = [edge(c.setup, self.obj_p1, setup_qty[0]), edge(c.setup, self.obj_p2, setup_qty[1]),
                 Command.create({"activity_id": c.hr.id, "target_activity_id": c.setup.id, "driver_id": self.headcount.id, "driver_qty": 1})]
        for activity in (c.chase, c.receive, c.file, c.custrec, c.itemrec):
            edges += [edge(activity, self.obj_p1, 1), edge(activity, self.obj_p2, 1)]
        return {
            "name": "F2-04 run", "company_id": self.company_a.id, "model_id": c.model.id, "date_from": JAN_FROM, "date_to": JAN_TO,
            "resource_line_ids": [
                Command.create({"resource_id": resource.id, "activity_id": activity.id, "percent": percent})
                for resource, split in shares for activity, percent in split.items()
            ],
            "line_ids": edges,
        }

    def _a_run(self, content=None, user=None, confirm=False, setup_qty=(30, 144)):
        """A computed run of January, by the Analyst unless told otherwise; confirmed by the Controller."""
        env = self.env(user=user or self.analyst)
        run = env["cmc.abc.run"].create(self._a_run_vals(content or self.content, setup_qty))
        run.action_compute()
        if confirm:
            run.with_user(self.controller).action_cmc_confirm()
        return run

    def _a_new_version(self, model):
        """The version that Copy to New Version creates, found by its origin (whatever the button returns)."""
        before = self.env["cmc.abc.model"].search([("origin_id", "=", model.id)])
        model.with_user(self.controller).action_cmc_new_version()
        return self.env["cmc.abc.model"].search([("origin_id", "=", model.id)]) - before

    def _a_value(self, attribute, code):
        """A shipped attribute value, by code: where the record is declared is free."""
        value = self.env["cmc.attribute.value"].search(
            [("attribute_id.code", "=", attribute), ("attribute_id.company_id", "=", False), ("code", "=", code)])
        self.assertEqual(len(value), 1, "shipped attribute value %s / %s" % (attribute, code))
        return value

    # ---- assertions -------------------------------------------------------

    @contextmanager
    def _a_refused(self, message):
        """The action is refused with that text (ValidationError and AccessError are UserErrors)."""
        # why not assertRaisesRegex: only Odoo's assertRaises rolls the refused write back
        with self.assertRaises(UserError) as caught:
            yield
        self.assertIn(message, str(caught.exception))

    def _a_unique_refused(self, message, model, vals):
        """A duplicate is refused by the database and the user reads ``message``."""
        with self.assertRaises(IntegrityError) as caught, mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.env[model].create(vals)
        self.assertEqual(self.env[model]._sql_error_to_message(caught.exception), message)
