"""Textbook cases of the ABC engine, with or without a model version: used by the oracles and by the FS-0404 / FS-0405 tests.

GAME Company (Bookboon, FS-0404 par. 8), year 2026
  Direct cost 83,000,000 stamped on the products; twelve overhead resources 33,000,000 spread with the percent matrix of the book.
  Pools: Robotics 22,605,000 / Setup 2,035,000 / Support 1,000,000 / Design 1,655,000 / Campaign 3,710,000 / Not allocated 1,995,000.
  The campaign reaches three markets (channel objects): Americas and Europe half and half to the two products, Asia to GLASSESong only.
  CAPlayer 49,406,908.27 (54.90 each), GLASSESong 64,598,091.73 (58.73 each), structure 1,995,000 = 116,000,000.
ORDER DESK (Kaplan & Cooper K1, FS-0405 par. 7.1), January 2028
  Practical capacity 5,000 orders, two customers (three orders out of four are of the first one).
"""

from datetime import date
from types import SimpleNamespace

from odoo import Command

from .a_common import AbcModelCase

GAME_FROM, GAME_TO = date(2026, 1, 1), date(2026, 12, 31)
GAME_POOLS = {"robotics": 22605000, "setup": 2035000, "support": 1000000, "design": 1655000, "campaign": 3710000, "structure": 1995000}
GAME_RATES = {"robotics": 11.3025, "setup": 1695.833333, "support": 0.908265, "design": 827500.0, "campaign": 1236666.666667}
GAME_ACTIVITIES = ("robotics", "setup", "support", "design", "campaign", "structure")
# resource -> (amount, percent on GAME_ACTIVITIES)
GAME_MATRIX = {
    "Indirect labour": (2000000, (40, 20, 10, 15, 0, 15)),
    "Indirect material": (1000000, (20, 35, 5, 20, 5, 15)),
    "Maintenance": (1500000, (25, 30, 0, 5, 0, 40)),
    "Robot lease": (20000000, (100, 0, 0, 0, 0, 0)),
    "Insurance": (700000, (25, 20, 10, 0, 0, 45)),
    "Other factory cost": (1800000, (50, 30, 10, 5, 5, 0)),
    "Management salaries": (800000, (10, 10, 20, 20, 25, 15)),
    "Selling": (500000, (0, 0, 15, 15, 60, 10)),
    "Engineering": (900000, (5, 5, 15, 75, 0, 0)),
    "Advertising": (3000000, (0, 0, 0, 0, 100, 0)),
    "Office rent": (200000, (0, 0, 35, 25, 5, 35)),
    "Accounting": (600000, (5, 5, 10, 5, 10, 65)),
}


class EngineCases:
    """Builders on ``cls.env``; the test class sets ``cls.e_company`` and ``cls.e_plan``. With ``model`` the content belongs to that version."""

    # ---- small builders ---------------------------------------------------

    @classmethod
    def _e_center(cls, name, **vals):
        return cls.env["account.analytic.account"].create({
            "name": name, "plan_id": cls.e_plan.id, "cmc_center_type": "final", "company_id": cls.e_company.id, **vals,
        })

    @classmethod
    def _e_driver(cls, code, level=False, kind="allocation", mtype="transaction", name=None):
        return cls.env["cmc.cost.driver"].create({
            "name": name or "Driver %s" % code, "code": code, "measure_kind": kind, "measure_type": mtype, "cmc_abc_level": level,
            "company_id": cls.e_company.id,
        })

    @classmethod
    def _e_element(cls, name, code):
        return cls.env["cmc.cost.element"].create({"name": name, "code": code, "company_id": cls.e_company.id})

    @classmethod
    def _e_cost(cls, center, amount, element, day, behavior="fixed", cost_object=None):
        vals = {
            "name": "Engine case cost", "account_id": center.id, "amount": -amount, "company_id": cls.e_company.id, "date": day,
            "cmc_cost_element_id": element.id, "cmc_behavior": behavior,
        }
        if cost_object:
            vals.update(cmc_cost_object_id=cost_object.id, cmc_directness="direct")
        return cls.env["account.analytic.line"].create(vals)

    @classmethod
    def _e_fact(cls, driver, qty, day, cost_object=None, version=None):
        return cls.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "date": day, "company_id": cls.e_company.id, "cost_object_id": cost_object.id if cost_object else False,
            "quantity": qty, "version_id": version.id if version else False, "note": "Engine case",
        })

    @classmethod
    def _e_process(cls, code, model=None):
        return cls.env["cmc.abc.activity"].create({
            "name": "Process %s" % code, "code": code, "node_type": "process", "company_id": cls.e_company.id, **({"model_id": model.id} if model else {}),
        })

    @classmethod
    def _e_activity(cls, name, code, process, center, level, driver=None, model=None, **vals):
        """An activity; the attributes FS-0401 wants in a model version are written only there."""
        base = {
            "name": name, "code": code, "company_id": cls.e_company.id, "parent_id": process.id, "cost_level": level,
            "driver_id": driver.id if driver else False,
        }
        if model:
            base.pop("parent_id")
            base.update(model_id=model.id, process_id=process.id, center_id=center.id, activity_type="primary")
        return cls.env["cmc.abc.activity"].create({**base, **vals})

    @classmethod
    def _e_resource(cls, name, code, center, elements=None, model=None):
        return cls.env["cmc.abc.resource"].create({
            "name": name, "code": code, "center_id": center.id, "company_id": cls.e_company.id,
            "cost_element_ids": [Command.set(elements.ids if elements else [])], **({"model_id": model.id} if model else {}),
        })

    @classmethod
    def _e_channels(cls, *names):
        """Markets and segments: values of an attribute of the customers."""
        attribute = cls.env["cmc.attribute"].create({"name": "Market %s" % names[0], "code": "E%s" % names[0].upper().replace(" ", "")[:12], "company_id": cls.e_company.id})
        values = cls.env["cmc.attribute.value"].create([
            {"name": name, "code": "E%s" % index, "attribute_id": attribute.id} for index, name in enumerate(names)
        ])
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(values, company=cls.e_company, object_type="channel")

    @staticmethod
    def _e_edge(source, target, qty):
        """Command of a network edge between activities and cost objects."""
        vals = {"driver_qty": qty}
        if source._name == "cmc.abc.activity":
            # a secondary activity of a model version has the basis that charges it, not an activity driver
            basis = source.driver_id or ("reassign_driver_id" in source._fields and source.reassign_driver_id)
            vals.update(activity_id=source.id, driver_id=basis.id if basis else False)
        else:
            vals["source_object_id"] = source.id
        vals["target_activity_id" if target._name == "cmc.abc.activity" else "cost_object_id"] = target.id
        return Command.create(vals)

    # ---- GAME Company -----------------------------------------------------

    @classmethod
    def _e_game(cls, model=None):
        g = SimpleNamespace(model=model, day=date(2026, 6, 15))
        g.center = cls._e_center("GAME factory")
        g.units = cls._e_driver("EGUNITS", kind="statistical", name="Units produced and sold")
        g.drivers = {
            "robotics": cls._e_driver("EGROB", "unit", name="Units"), "setup": cls._e_driver("EGSET", "batch", name="Setups"),
            "support": cls._e_driver("EGCALL", "customer", name="Calls"), "design": cls._e_driver("EGPROD", "product", name="Products"),
            "campaign": cls._e_driver("EGMKT", "customer", name="Markets"),
        }
        process = cls._e_process("EGP", model)
        g.activities = {
            key: cls._e_activity(name, "EG-%s" % key.upper(), process, g.center, level, g.drivers.get(key), model)
            for key, name, level in (
                ("robotics", "Robotics", "unit"), ("setup", "Set up the robots", "batch"), ("support", "Technical support", "customer"),
                ("design", "Design the product", "product"), ("campaign", "Advertising campaign", "customer"), ("structure", "Not allocated", "facility"),
            )
        }
        g.material, g.labour = cls._e_element("Direct materials", "EGDM"), cls._e_element("Direct labour", "EGDL")
        products = cls.env["product.product"].create([{"name": "CAPlayer"}, {"name": "GLASSESong"}])
        g.cap, g.glass = cls.env["cmc.cost.object"]._cmc_ensure_objects(products, company=cls.e_company)
        g.americas, g.europe, g.asia = cls._e_channels("Americas", "Europe", "Asia")
        for obj, material, labour, units in ((g.cap, 30000000, 7000000, 900000), (g.glass, 44000000, 2000000, 1100000)):
            cls._e_cost(g.center, material, g.material, g.day, "variable", obj)
            cls._e_cost(g.center, labour, g.labour, g.day, "variable", obj)
            cls._e_fact(g.units, units, g.day, obj)
        g.elements, g.resources = {}, {}
        for index, (name, (amount, _shares)) in enumerate(GAME_MATRIX.items()):
            g.elements[name] = cls._e_element(name, "EG%02d" % index)
            g.resources[name] = cls._e_resource(name, "EGR%02d" % index, g.center, g.elements[name], model)
            cls._e_cost(g.center, amount, g.elements[name], g.day)
        return g

    @classmethod
    def _e_game_run_vals(cls, g, **vals):
        edges = [
            ("robotics", g.cap, 900000), ("robotics", g.glass, 1100000), ("setup", g.cap, 100), ("setup", g.glass, 1100),
            ("support", g.cap, 1000), ("support", g.glass, 1100000), ("design", g.cap, 1), ("design", g.glass, 1),
            ("campaign", g.americas, 1), ("campaign", g.europe, 1), ("campaign", g.asia, 1),
        ]
        markets = [(g.americas, g.cap, 1), (g.americas, g.glass, 1), (g.europe, g.cap, 1), (g.europe, g.glass, 1), (g.asia, g.glass, 1)]
        return {
            "name": "2026 - Actual", "company_id": cls.e_company.id, "date_from": GAME_FROM, "date_to": GAME_TO, "trace_direct": True,
            "output_measure_id": g.units.id, **({"model_id": g.model.id} if g.model else {}),
            "resource_line_ids": [
                Command.create({"resource_id": g.resources[name].id, "activity_id": g.activities[key].id, "percent": percent})
                for name, (_amount, shares) in GAME_MATRIX.items() for key, percent in zip(GAME_ACTIVITIES, shares) if percent
            ],
            "line_ids": [cls._e_edge(g.activities[key], obj, qty) for key, obj, qty in edges] + [cls._e_edge(*edge) for edge in markets],
            **vals,
        }

    # ---- one activity with a capacity -------------------------------------

    @classmethod
    def _e_desk(cls, name="Handle the customer order", code="ED", day=date(2028, 1, 15), cost=273600, variable=0, level="customer", model=None, mtype="transaction"):
        """An activity fed by the whole cost of its own centre, used by two customers."""
        d = SimpleNamespace(model=model, day=day)
        d.center = cls._e_center("Centre %s" % code)
        d.element = cls._e_element("Element %s" % code, "%sEL" % code)
        d.driver = cls._e_driver("%sDRV" % code, level, mtype=mtype)
        d.process = cls._e_process("%sP" % code, model)
        d.activity = cls._e_activity(name, "%s-01" % code, d.process, d.center, level, d.driver, model)
        d.resource = cls._e_resource("People %s" % code, "%sR" % code, d.center, model=model)
        partners = cls.env["res.partner"].create([{"name": "%s first" % code}, {"name": "%s second" % code}])
        d.first, d.second = cls.env["cmc.cost.object"]._cmc_ensure_objects(partners, company=cls.e_company, object_type="customer")
        if cost:
            cls._e_cost(d.center, cost, d.element, day)
        if variable:
            cls._e_cost(d.center, variable, d.element, day, "variable")
        return d

    @classmethod
    def _e_desk_run_vals(cls, d, quantities, capacity=None, **vals):
        """``capacity`` = the capacity line typed on the run (the way without a model version)."""
        return {
            "name": "Order desk", "company_id": cls.e_company.id, "date_from": date(2028, 1, 1), "date_to": date(2028, 1, 31),
            **({"model_id": d.model.id} if d.model else {}),
            "resource_line_ids": [Command.create({"resource_id": d.resource.id, "activity_id": d.activity.id, "percent": 100})],
            "line_ids": [cls._e_edge(d.activity, obj, qty) for obj, qty in zip((d.first, d.second), quantities) if qty],
            **({"capacity_line_ids": [Command.create({"activity_id": d.activity.id, "practical_capacity": capacity})]} if capacity else {}),
            **vals,
        }

    # ---- readers ----------------------------------------------------------

    @staticmethod
    def _e_row(run, activity):
        return run.activity_cost_ids.filtered(lambda row: row.activity_id == activity)

    @staticmethod
    def _e_result(run, cost_object):
        return run.result_ids.filtered(lambda row: row.cost_object_id == cost_object)

    @staticmethod
    def _e_flows(run, *stages):
        return run.flow_ids.filtered(lambda flow: flow.stage in stages)


class AbcRunCase(EngineCases, AbcModelCase):
    """Runs of a model version. CONTRACT = what lot A4 adds, on top of the lot A1 names (see a_common); the meaning is in the two test files."""

    CONTRACT = {
        "cmc.abc.model": ("activity_ids", "resource_ids", "origin_id", "state"),
        "cmc.abc.activity": ("model_id", "process_id", "center_id", "activity_type", "reassign_driver_id"),
        "cmc.abc.resource": ("model_id",),
        "res.company": ("cmc_abc_tolerance",),
        "cmc.abc.run": (
            "model_id", "rate_type", "upper_levels", "check_ids", "rate_note", "recompute_summary", "spending_variance", "volume_variance",
            "segment_capacity_cost",
        ),
        "cmc.abc.check": ("run_id", "code", "label", "message", "expected", "actual", "difference", "status"),
        "cmc.abc.activity.cost": (
            "center_id", "responsibility_id", "supplied_cost", "unused_planned_cost", "unused_unplanned_cost", "spending_variance", "volume_variance",
            "utilization_rate", "rate_note",
        ),
        "cmc.abc.result": ("capacity_cost", "rate_note"),
        "cmc.abc.capacity.sheet": (
            "model_id", "company_id", "activity_id", "resource_id", "period_months", "capacity_theoretical", "practical_method", "practical_percent",
            "capacity_practical", "manual_reason", "practical_peak_month", "practical_peak_warning", "capacity_normal", "budget_version_id",
            "capacity_budget", "budget_cost", "historical_qty", "historical_cost", "rate_historical", "rate_budget", "rate_practical",
            "responsibility_id", "unused_assignment", "extra_reason", "peak_qty", "peak_object_ids",
        ),
        "cmc.abc.cam.report": (
            "resource_id", "company_id", "date_from", "date_to", "capacity_theoretical", "line_ids", "total_cost", "productive_amount",
            "non_productive_amount", "idle_amount", "unclassified_hours", "unclassified_amount", "unclassified_label",
        ),
        "cmc.abc.cam.line": ("report_id", "state", "reason", "hours", "amount", "assignment"),
    }
    METHODS = {
        "cmc.abc.result": ("action_cmc_bill_of_activities",),
        "cmc.abc.activity.cost": ("action_cmc_bill_of_costs",),
        "cmc.abc.flow": ("action_cmc_open_entries",),
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_company, cls.e_plan = cls.company_a, cls.plan
        cls.e_missing = cls._e_missing_contract()
        if not cls.e_missing:
            cls._e_build()

    @classmethod
    def _e_build(cls):
        """The fixture of the test class, built only when the contract is complete."""

    @classmethod
    def _e_missing_contract(cls):
        missing = [name for name in cls.CONTRACT if name not in cls.env]
        missing += [
            "%s.%s" % (name, fname) for name, fnames in cls.CONTRACT.items() if name in cls.env
            for fname in fnames if fname not in cls.env[name]._fields
        ]
        missing += ["%s.%s()" % (name, method) for name, methods in cls.METHODS.items() for method in methods if not hasattr(cls.env[name], method)]
        return missing

    def setUp(self):
        super().setUp()
        self.assertFalse(self.e_missing, "missing contract")

    @classmethod
    def _e_approve(cls, model):
        model.with_user(cls.controller).action_cmc_approve()

    def _e_compute(self, vals, user=None):
        run = self.env(user=user or self.analyst)["cmc.abc.run"].create(vals)
        run.action_compute()
        return run

    def _e_check(self, run, code="conservation"):
        check = run.check_ids.filtered(lambda row: row.code == code)
        self.assertEqual(len(check), 1, "check %s" % code)
        return check

    def _e_opened(self, action, user=None):
        """The records a drill-down button shows to ``user``, whatever model holds them."""
        self.assertEqual(action["type"], "ir.actions.act_window")
        rows = self.env(user=user or self.analyst)[action["res_model"]]
        return rows.browse(action["res_id"]) if action.get("res_id") else rows.search(action["domain"])

    def _e_assert_conserved(self, run):
        """What entered the run (actual cost) = what left it. Reference cost = actual cost + spending variance, so the variances close the sum:
        resources + direct = objects + structure + unused + unallocated - spending variance - volume variance (positive = favourable)."""
        entered = run.total_resource_cost + run.total_traced_cost
        left = sum(r.amount - r.forwarded_amount for r in run.result_ids) + run.sustaining_cost + run.unused_capacity_cost + run.unallocated_amount
        self.assertAlmostEqual(entered, left - run.spending_variance - run.volume_variance, places=2)
        check = self._e_check(run)
        self.assertAlmostEqual(check.expected, entered, places=2)
        self.assertAlmostEqual(check.actual, entered, places=2)
        self.assertRecordValues(check, [{"difference": 0.0, "status": "ok"}])
        final = self._e_flows(run, "object").filtered(lambda f: f.source_activity_id and f.target_object_id)
        out = final | self._e_flows(run, "trace", "sustaining", "unused", "unallocated", "peak", "spending_variance", "volume_variance")
        self.assertAlmostEqual(sum(out.mapped("amount")), entered, places=2, msg="the flows tell the same story")
