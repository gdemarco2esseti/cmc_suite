"""Shared fixture of the time equations (FS-0406) and of the measured times (FS-0407).

CONTRACT (on top of docs/plans/2026-12-29-fase2-04-abc.md and of the cmc_abc tests: a_common, a_engine_common, test_a_fs0402 / 0403 / 0405).
``cmc_tdabc`` depends on ``cmc_abc`` (DL-367). Everything below is content of a model version: ``model_id`` required (DL-366), locked and copied with it.

``cmc.abc.time.group`` - resource group (FS-0406 par. 5.1). Figures of ONE month; a run takes them once per month it covers.
- ``name``, ``model_id``, ``company_id``, ``resource_ids`` (One2many: ``cmc.abc.resource.time_group_id``, so a resource is in one group), ``unit_count``
  (people or machines; proposed from the headcount of the resources), ``calendar_id``, ``theoretical_minutes`` per unit (proposed from the calendar: working
  minutes of the validity of the version / its months), ``practical_percent`` (default: ``res.company.cmc_practical_capacity_percent``),
  ``practical_minutes``, ``rate`` (cost per minute, 6 decimals), ``hourly_rate``, ``standard_cost`` (budget or standard cost of a month; empty: the
  actual cost of the resources), ``responsibility_id`` -> ``cmc.responsibility.center`` (owner of the unused capacity, required), ``equation_ids``,
  ``share_ids`` -> ``cmc.abc.time.share`` (``group_id``, ``activity_id``, ``percent`` of the practical capacity: the activities of the hybrid model).
``cmc.abc.time.equation`` - inherits ``cmc.abc.document.mixin`` (``document_model``, ``document_domain``, ``date_field``), whose list it widens with
  ``project.task``, ``helpdesk.ticket`` and ``crm.lead`` when installed (the list of the counting rules stays the one of FS-0403).
- ``name``, ``activity_id``, ``model_id`` / ``company_id`` (of the activity), ``group_id`` (required while active), ``object_path`` (from the document to
  the cost object), ``base_minutes``, ``term_ids``, ``version`` (1, 2...), ``date_from`` / ``date_to`` (default: the validity of the model version),
  ``previous_id``, ``base_source`` (estimate / timesheet / interval / event_log), ``base_source_date``, ``base_source_user_id``,
  ``validated_on`` / ``validated_by_id``. A document is timed by the version valid on its own date.
- ``_cmc_evaluate(documents)`` -> {document id: {"minutes": float, "terms": [{"name", "minutes"}, ...]}}: base first, only the terms that gave time.
- ``_cmc_try(document)`` -> {"minutes", "cost", "terms"}: the "Try on a document" box of the form.
- ``action_cmc_validate()`` (Responsible, own centres; a changed time drops the validation), ``action_cmc_new_version(date_from)`` (Controller).
``cmc.abc.time.term``: ``equation_id``, ``name``, ``kind`` quantity / condition / characteristic, ``minutes``, ``quantity_path`` (a number of the document, or
  a x2many: its rows are counted), ``condition_domain`` (literal domain on the document), ``characteristic_id`` -> ``cmc.tdabc.characteristic`` (minutes x
  its value on the product or the partner of the cost object), ``source``, ``source_date``, ``source_user_id``.
``cmc.abc.run`` gains the results ``time_cost_ids`` and ``time_capacity_ids``:
- ``cmc.abc.time.cost`` (one row per document, activity and cost object): ``run_id``, ``document_model``, ``document_id``, ``document_name``, ``date``,
  ``activity_id``, ``equation_id``, ``equation_version``, ``group_id``, ``cost_object_id``, ``minutes``, ``cost``, ``terms`` (Json, as ``_cmc_evaluate``),
  ``action_cmc_open_document()``. Cents spread (``spread``) from the group to its
  activities and from an activity to its documents: they add up, and no document is more than one cent away from minutes x rate.
- ``cmc.abc.time.capacity`` (one row per group): ``group_id``, ``responsibility_id``, ``unit_count``, ``rate``, ``supplied_cost``, ``practical_minutes``,
  ``equation_minutes`` / ``equation_cost``, ``share_minutes`` / ``share_cost``, ``used_minutes`` / ``used_cost`` (equations + shares), ``unused_minutes`` /
  ``unused_cost``, ``unused_percent``, ``utilization_rate``, ``used_fte`` / ``unused_fte``, ``over_minutes``, ``gap_note``, ``difference``.
- The resources of a group enter the run by themselves (no resource line, no survey). The activity rows, the results of the objects, ``unused_capacity_cost``,
  ``spending_variance`` (standard - actual) and ``volume_variance`` (charged above the supplied cost) of FS-0404 / 0405 include the groups.
``cmc.tdabc.carry`` (wizard, Controller): ``model_id``, ``activity_ids`` (empty: every active one of the company), ``responsibility_id``, ``document_model``,
  ``document_domain``, ``date_field``, ``object_path``; ``action_cmc_carry()`` writes groups, activities, equations and terms of the stand-alone TDABC in the version.
The names of FS-0407 are in test_a_fs0407.py.

FIXTURE (company A, January 2027, draft version "TDABC", validity 2027-2028)
  Group Warehouse people: 20 people x 10,560 minutes x 75 % = 158,400 minutes, 80,000 a month in the ledger and as standard: 0.505051 a minute. Owner: Logistics.
  Jobs = analytic lines without amount, the cheapest document of the list: name = the work, ``unit_amount`` = pieces, partner = customer.
"""

from datetime import date

from freezegun import freeze_time

from odoo import Command

from odoo.addons.cmc_abc.tests.a_common import JAN_DAY, JAN_FROM, JAN_TO, AbcModelCase
from odoo.addons.cmc_abc.tests.a_engine_common import EngineCases

GROUP, SHARE, EQUATION, TERM = "cmc.abc.time.group", "cmc.abc.time.share", "cmc.abc.time.equation", "cmc.abc.time.term"
COST, CAPACITY = "cmc.abc.time.cost", "cmc.abc.time.capacity"
RATE = 80000 / 158400


class TimeCase(EngineCases, AbcModelCase):
    CONTRACT = {
        "cmc.abc.model": ("activity_ids", "resource_ids"),
        "cmc.abc.resource": ("model_id", "time_group_id"),
        "cmc.abc.document.mixin": ("document_model", "document_domain", "date_field"),
        "cmc.abc.run": ("model_id", "check_ids", "spending_variance", "volume_variance", "time_cost_ids", "time_capacity_ids"),
        GROUP: (
            "name", "model_id", "company_id", "resource_ids", "unit_count", "calendar_id", "theoretical_minutes", "practical_percent", "practical_minutes",
            "rate", "hourly_rate", "standard_cost", "responsibility_id", "equation_ids", "share_ids",
        ),
        SHARE: ("group_id", "activity_id", "percent"),
        EQUATION: (
            "name", "activity_id", "model_id", "company_id", "group_id", "document_model", "document_domain", "date_field", "object_path", "base_minutes",
            "term_ids", "version", "date_from", "date_to", "previous_id", "base_source", "base_source_date", "base_source_user_id", "validated_on",
            "validated_by_id",
        ),
        TERM: (
            "equation_id", "name", "kind", "minutes", "quantity_path", "condition_domain", "characteristic_id", "source", "source_date", "source_user_id",
        ),
        COST: (
            "run_id", "document_model", "document_id", "document_name", "date", "activity_id", "equation_id", "equation_version", "group_id",
            "cost_object_id", "minutes", "cost", "terms",
        ),
        CAPACITY: (
            "run_id", "group_id", "responsibility_id", "unit_count", "rate", "supplied_cost", "practical_minutes", "equation_minutes", "equation_cost",
            "share_minutes", "share_cost", "used_minutes", "used_cost", "unused_minutes", "unused_cost", "unused_percent", "utilization_rate", "used_fte",
            "unused_fte", "over_minutes", "gap_note", "difference",
        ),
    }
    METHODS = {
        EQUATION: ("_cmc_evaluate", "_cmc_try", "action_cmc_validate", "action_cmc_new_version"),
        COST: ("action_cmc_open_document",),
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_company, cls.e_plan = cls.company_a, cls.plan
        cls.t_missing = cls._t_missing_contract()
        if cls.t_missing:
            return  # setUp() names the missing pieces, one red per test
        cls.model = cls._a_model("TDABC", date_to=date(2028, 12, 31))
        cls.logistics = cls.env["cmc.responsibility.center"].create({"name": "Logistics", "owner_id": cls.direction.id, "company_id": cls.company_a.id})
        cls.process = cls._a_process(cls.model, "Fulfil the orders", "P-FUL")
        cls.warehouse = cls._a_center("Warehouse")
        cls._a_cost(cls.warehouse, 80000)
        cls.people = cls._t_resource("Warehouse people", "F204WH", cls.warehouse, headcount=20)
        cls.group = cls._t_group("Warehouse people", cls.people, unit_count=20, theoretical_minutes=10560, practical_percent=75, standard_cost=80000)
        # the documents: no centre behind them, so nothing they say is a cost
        cls.work = cls.env["account.analytic.account"].create({"name": "Warehouse jobs", "plan_id": cls.plan.id, "company_id": cls.company_a.id})
        cls.customer_a, cls.customer_b = cls.env["res.partner"].create([{"name": "Customer A"}, {"name": "Customer B"}])
        cls.obj_a, cls.obj_b = cls.env["cmc.cost.object"]._cmc_ensure_objects(cls.customer_a | cls.customer_b, company=cls.company_a, object_type="customer")
        cls._t_build()

    @classmethod
    def _t_build(cls):
        """The fixture of the test class, built only when the contract is complete."""

    @classmethod
    def _t_missing_contract(cls):
        missing = [name for name in cls.CONTRACT if name not in cls.env]
        missing += [
            "%s.%s" % (name, fname) for name, fnames in cls.CONTRACT.items() if name in cls.env for fname in fnames if fname not in cls.env[name]._fields
        ]
        return missing + [
            "%s.%s()" % (name, method) for name, methods in cls.METHODS.items() if name in cls.env for method in methods if not hasattr(cls.env[name], method)
        ]

    def setUp(self):
        super().setUp()
        self.assertFalse(self.t_missing, "missing contract")

    def _need(self, model):
        if model not in self.env:
            self.skipTest("%s is not installed" % model)

    # ---- content of the version ---------------------------------------------

    @classmethod
    def _t_resource(cls, name, code, center, model=None, **vals):
        return cls.env["cmc.abc.resource"].create({
            "name": name, "code": code, "center_id": center.id, "model_id": (model or cls.model).id, "company_id": cls.company_a.id, **vals})

    @classmethod
    def _t_group(cls, name, resources, user=None, **vals):
        """A resource group, by the Controller."""
        return cls.env(user=user or cls.controller)[GROUP].create({
            "name": name, "model_id": cls.model.id, "resource_ids": [Command.set(resources.ids)], "responsibility_id": cls.logistics.id, **vals})

    @classmethod
    def _t_activity(cls, name, code, center=None, **vals):
        """An activity whose driver is its time equation: no activity driver."""
        return cls._a_activity(cls.model, cls.process, name, code, center=center or cls.warehouse, **vals)

    @classmethod
    def _t_equation(cls, activity, base=0.0, terms=(), user=None, env=None, **vals):
        """An equation on the jobs that carry the name of the activity, by the Controller."""
        return (env or cls.env(user=user or cls.controller))[EQUATION].create({
            "name": activity.name, "activity_id": activity.id, "group_id": cls.group.id, "base_minutes": base, "document_model": "account.analytic.line",
            "document_domain": "[('name', '=', '%s')]" % activity.name, "date_field": "date", "object_path": "partner_id",
            "term_ids": [Command.create(term) for term in terms], **vals,
        })

    @staticmethod
    def _t_quantity(minutes, path="unit_amount", name="per piece"):
        return {"name": name, "kind": "quantity", "minutes": minutes, "quantity_path": path}

    @staticmethod
    def _t_condition(minutes, domain, name="condition"):
        return {"name": name, "kind": "condition", "minutes": minutes, "condition_domain": domain}

    # ---- documents ------------------------------------------------------------

    @classmethod
    def _t_jobs(cls, name, count=1, partner=None, quantity=1, day=JAN_DAY, **vals):
        """``count`` jobs of ``quantity`` pieces for a customer."""
        partner = cls.customer_a if partner is None else partner
        return cls.env["account.analytic.line"].create([{
            "name": name, "account_id": cls.work.id, "company_id": cls.company_a.id, "date": day, "amount": 0.0, "unit_amount": quantity,
            "partner_id": partner.id, **vals,
        } for _i in range(count)])

    def _t_warehouse(self):
        """The warehouse of company A."""
        self._need("stock.picking")
        found = self.env["stock.warehouse"].search([("company_id", "=", self.company_a.id)], limit=1)
        return found or self.env["stock.warehouse"].create({"name": self.company_a.name, "code": "F204", "company_id": self.company_a.id})

    def _t_deliveries(self, partner, products, count=1, when="2027-01-15 10:00:00", done=True, flush=None):
        """Deliveries of one row per product, confirmed (ready: the goods are not storable) and validated by the buttons of the user.
        ``flush``: what to call between the creation and the confirmation (two transactions of the user)."""
        delivery = self._t_warehouse().out_type_id
        with freeze_time(when):
            pickings = self.env["stock.picking"].create([{
                "partner_id": partner.id, "picking_type_id": delivery.id, "location_id": delivery.default_location_src_id.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id, "company_id": self.company_a.id,
                "move_ids": [Command.create({
                    "product_id": product.id, "product_uom_qty": 1, "location_id": delivery.default_location_src_id.id,
                    "location_dest_id": self.env.ref("stock.stock_location_customers").id, "company_id": self.company_a.id,
                }) for product in products],
            } for _i in range(count)])
            if flush:
                flush()
            pickings.action_confirm()
            if done:
                self._t_validate(pickings)
        return pickings

    def _t_validate(self, pickings):
        pickings.move_ids.picked = True
        pickings.button_validate()
        self.assertEqual(set(pickings.mapped("state")), {"done"})

    # ---- runs -------------------------------------------------------------------

    def _t_run_vals(self, date_from=JAN_FROM, date_to=JAN_TO, **vals):
        return {"name": "TDABC run", "company_id": self.company_a.id, "model_id": self.model.id, "date_from": date_from, "date_to": date_to, **vals}

    def _t_run(self, user=None, **vals):
        """A run computed by the Analyst: the groups and the equations of the version are all it needs."""
        run = self.env(user=user or self.analyst)["cmc.abc.run"].create(self._t_run_vals(**vals))
        run.action_compute()
        return run

    def _t_approve(self):
        """The version TDABC in place of the approved one of the common fixture."""
        if self.approved_model.state == "approved":
            self.approved_model.with_user(self.controller).action_cmc_archive_version()
        self.model.with_user(self.controller).action_cmc_approve()

    def _t_capacity(self, run, group=None):
        row = run.time_capacity_ids.filtered(lambda r: r.group_id == (group or self.group))
        self.assertEqual(len(row), 1, "one capacity row per group")
        return row

    @staticmethod
    def _t_rows(run, activity):
        return run.time_cost_ids.filtered(lambda row: row.activity_id == activity)

    def _t_assert_conserved(self, run, entered):
        """What the ledger gave = objects + structure + unused + unallocated - variances (positive = favourable): invariant 1 of the plan."""
        self.assertAlmostEqual(run.total_resource_cost + run.total_traced_cost, entered, places=2)
        left = sum(r.amount - r.forwarded_amount for r in run.result_ids) + run.sustaining_cost + run.unused_capacity_cost + run.unallocated_amount
        self.assertAlmostEqual(left - run.spending_variance - run.volume_variance, entered, places=2)
        check = run.check_ids.filtered(lambda row: row.code == "conservation")
        self.assertRecordValues(check, [{"difference": 0.0, "status": "ok"}])
