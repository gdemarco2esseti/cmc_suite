"""FS-0404 - ABC run on several stages inside a model version, with its checks and its bill of activities.

CONTRACT (names in ``AbcRunCase.CONTRACT``; a run without ``model_id`` keeps figures, errors and screens of today, DL-366)
- ``cmc.abc.run.upper_levels``: ``keep`` (default) / ``descend``. ``keep``: an object -> object edge that goes DOWN the hierarchy (product / order <
  customer < channel) is not followed, the cost stays on the upper object; edges that go up (product -> customer) are always followed.
  ``descend`` follows them all. ``trace_direct`` is the "include the direct costs" of the spec.
- Reciprocal activities (activities in a loop, model version only): simultaneous equations; ``total_cost`` = own + received, as in the spec.
  No way out of the loop -> UserError. Objects in a loop stay an error.
- ``cmc.abc.check`` (``check_ids``, a result field: ``code``, ``label``, ``message``, ``expected``, ``actual``, ``difference`` = expected - actual,
  ``status`` ok / warning / error). Codes: ``conservation`` (expected = resources + direct; actual = objects + structure + unused capacity - variances;
  ``message`` spells the three amounts), ``stage_resources`` (resources = activities), ``stage_secondary`` (given = received by the activities),
  ``stage_objects`` (charged = received by the objects), ``reciprocal`` (only with a loop: ``message`` names the activities).
- A difference above ``res.company.cmc_abc_tolerance`` (1.00) does NOT raise: ``action_compute`` leaves the run in draft with the red check and no
  other result, and the text in the check. Up to the tolerance the residual goes to the largest row.
- ``recompute_summary`` (Text output, survives the reset): what moved since the previous compute of the same run.
- ``result.action_cmc_bill_of_activities()`` -> act_window on rows with ``activity_id``, ``cost_element_id``, ``cost_level``, ``driver_qty``, ``rate``,
  ``amount``: one per direct cost element and one per activity, with what comes through the intermediate objects brought back to its activity.
  ``row.action_cmc_open_pool()`` -> act_window on the ``cmc.abc.activity.cost`` of the row; ``pool.action_cmc_bill_of_costs()`` -> act_window on
  ``cmc.abc.flow``; ``flow.action_cmc_open_entries()`` -> act_window on the analytic lines of the resource.
- A Responsible reads the runs and the ``cmc.abc.activity.cost`` / ``cmc.abc.flow`` rows of the activities of his centres (not while a blind campaign
  is open on the version, FS-0401 AC-08).
"""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polib

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged
from odoo.tools import formatLang

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .a_common import AbcModelCase
from .a_engine_common import GAME_POOLS, GAME_RATES, AbcRunCase, EngineCases

CENT = 0.011  # FS-0404 par. 6: one cent a row of rounding (each market is split on its own, see test_a_oracles)
MSG_DIFFERENCE = "The assigned total differs from the resource total by %s."
MSG_LOOP = "Circular reassignment without a solution between the activities %(names)s."
ITALIAN = {
    MSG_DIFFERENCE: "Il totale assegnato differisce dal totale delle risorse di %s.",
    MSG_LOOP: "Ribaltamento circolare senza soluzione tra le attività %(names)s.",
}


@tagged("post_install", "-at_install")
class TestFs0404Game(AbcRunCase):
    @classmethod
    def _e_build(cls):
        cls.game_model = cls._a_model("GAME Model 1", year=2026)
        cls.game = cls._e_game(cls.game_model)
        cls._e_approve(cls.game_model)

    def _game_run(self, user=None, **vals):
        return self._e_compute(self._e_game_run_vals(self.game, **{"upper_levels": "descend", **vals}), user)

    def _bill(self, run, cost_object, user=None):
        user = user or self.direction
        return self._e_opened(self._e_result(run, cost_object).with_user(user).action_cmc_bill_of_activities(), user)

    # ---- figures ----------------------------------------------------------

    def test_ac01_pools(self):
        # FS-0404 AC-01: the percent matrix of the book gives the five pools and the structure
        run = self._game_run()
        self.assertEqual(run.state, "done")
        for key, pool in GAME_POOLS.items():
            self.assertAlmostEqual(self._e_row(run, self.game.activities[key]).total_cost, pool, places=2, msg=key)
        self.assertAlmostEqual(run.total_resource_cost, 33000000.0, places=2)
        self.assertAlmostEqual(run.sustaining_cost, 1995000.0, places=2)

    def test_ac02_rates(self):
        # FS-0404 AC-02: rate = pool / driver quantity, six decimals; no capacity sheet: the actual quantity is the base
        run = self._game_run()
        quantities = {"robotics": 2000000, "setup": 1200, "support": 1101000, "design": 2, "campaign": 3}
        for key, rate in GAME_RATES.items():
            row = self._e_row(run, self.game.activities[key])
            self.assertAlmostEqual(row.rate, rate, places=6, msg=key)
            self.assertAlmostEqual(row.used_qty, quantities[key], places=2, msg=key)

    def test_ac03_caplayer(self):
        # FS-0404 AC-03: direct costs, five activities and half of two markets: 49,406,908.27, 54.90 each
        result = self._e_result(self._game_run(), self.game.cap)
        self.assertAlmostEqual(result.amount, 49406908.27, delta=CENT)
        self.assertAlmostEqual(result.traced_cost, 37000000.0, places=2)
        self.assertAlmostEqual(result.unit_cost, 54.90, places=2)

    def test_ac04_glassesong(self):
        # FS-0404 AC-04: 64,598,091.73, 58.73 each
        result = self._e_result(self._game_run(), self.game.glass)
        self.assertAlmostEqual(result.amount, 64598091.73, delta=CENT)
        self.assertAlmostEqual(result.unit_cost, 58.73, places=2)

    def test_ac09_support_squares_to_the_cent(self):
        # FS-0404 AC-09: 908.27 + 999,091.73 = 1,000,000.00
        run = self._game_run()
        flows = self._e_flows(run, "object").filtered(lambda f: f.source_activity_id == self.game.activities["support"])
        self.assertAlmostEqual(sum(flows.filtered(lambda f: f.target_object_id == self.game.cap).mapped("amount")), 908.27, places=2)
        self.assertAlmostEqual(sum(flows.filtered(lambda f: f.target_object_id == self.game.glass).mapped("amount")), 999091.73, places=2)
        self.assertAlmostEqual(sum(flows.mapped("amount")), 1000000.0, places=2)

    # ---- upper levels -----------------------------------------------------

    def test_upper_levels_stay_by_default(self):
        # FS-0404 par. 11: a market campaign is not a cost of the product unless the header says so
        vals = self._e_game_run_vals(self.game)
        self.assertNotIn("upper_levels", vals)
        run = self._e_compute(vals)
        self.assertEqual(run.upper_levels, "keep")
        self.assertAlmostEqual(self._e_result(run, self.game.cap).amount, 48170241.60, places=2)
        markets = run.result_ids.filtered(lambda r: r.cost_object_id in (self.game.americas | self.game.europe | self.game.asia))
        self.assertAlmostEqual(sum(markets.mapped("amount")), 3710000.0, places=2)
        self.assertAlmostEqual(sum(markets.mapped("forwarded_amount")), 0.0, places=2)
        self._e_assert_conserved(run)

    def test_upper_levels_do_not_stop_the_way_up(self):
        # FS-0404 US-01: products still reach the customer that buys them: only the way down is a choice
        customer = self.env["cmc.cost.object"]._cmc_ensure_objects(self.env["res.partner"].create({"name": "Golf club"}), company=self.company_a, object_type="customer")
        vals = self._e_game_run_vals(self.game)
        vals["line_ids"].append(self._e_edge(self.game.cap, customer, 1))
        run = self._e_compute(vals)
        self.assertAlmostEqual(self._e_result(run, customer).amount, 48170241.60, places=2)
        self._e_assert_conserved(run)

    # ---- checks -----------------------------------------------------------

    def test_ac07_conservation_check(self):
        # FS-0404 AC-07: 116,000,000 = 114,005,000 + 1,995,000 + 0, green
        run = self._game_run()
        check = self._e_check(run).with_user(self.analyst)
        self.assertRecordValues(check, [{"expected": 116000000.0, "actual": 116000000.0, "difference": 0.0, "status": "ok"}])
        self.assertTrue(check.label)
        for amount in ("114,005,000.00", "1,995,000.00"):
            self.assertIn(amount, check.message)
        self._e_assert_conserved(run)

    def test_ac07_every_stage_is_checked(self):
        # FS-0404 par. 11: conservation holds stage by stage, not only at the end
        run = self._game_run()
        self.assertEqual(set(run.check_ids.mapped("status")), {"ok"})
        for code, amount in (("stage_resources", 33000000.0), ("stage_secondary", 0.0), ("stage_objects", 31005000.0)):
            check = self._e_check(run, code)
            self.assertAlmostEqual(check.expected, amount, places=2, msg=code)
            self.assertAlmostEqual(check.actual, amount, places=2, msg=code)

    def _short_run(self, resource, activity, percent):
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_game_run_vals(self.game, upper_levels="descend"))
        line = run.resource_line_ids.filtered(lambda ln: ln.resource_id == self.game.resources[resource] and ln.activity_id == self.game.activities[activity])
        line.percent = percent
        return run, line

    def test_ac08_matrix_row_below_one_hundred(self):
        # FS-0404 AC-08: indirect labour spread for 95 %: the run stays in draft, the check is red and says 100,000.00
        run, line = self._short_run("Indirect labour", "robotics", 35)
        run.action_compute()
        self.assertEqual(run.state, "draft")
        check = self._e_check(run)
        self.assertEqual(check.status, "error")
        self.assertAlmostEqual(check.difference, 100000.0, places=2)
        self.assertEqual(check.message, MSG_DIFFERENCE % formatLang(self.env, 100000.0, currency_obj=self.company_a.currency_id))
        self.assertFalse(run.result_ids | run.env["cmc.abc.result"].search([("run_id", "=", run.id)]), "no figure to read next to a red check")
        self.assertFalse(run.activity_cost_ids)
        # the row is put right: the same run goes through and the red check is gone
        line.percent = 40
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertEqual(self._e_check(run).status, "ok")

    def test_tolerance_of_the_run(self):
        # FS-0404 par. 6: 0.40 lost on the office rent is inside the 1.00 of a run and goes to the largest row; a tighter company refuses it
        self.assertAlmostEqual(self.company_a.cmc_abc_tolerance, 1.0)
        run, _line = self._short_run("Office rent", "support", 34.9998)
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(run.total_resource_cost, 33000000.0, places=2)
        self._e_assert_conserved(run)
        run.action_reset_to_draft()
        self.company_a.cmc_abc_tolerance = 0.1
        run.action_compute()
        self.assertEqual(run.state, "draft")
        self.assertAlmostEqual(self._e_check(run).difference, 0.40, places=2)

    # ---- bill of activities -----------------------------------------------

    def test_ac10_bill_of_activities(self):
        # FS-0404 AC-10: the Direction reads seven rows; the campaign is one row, whatever markets it came through
        run = self._game_run()
        rows = self._bill(run, self.game.cap)
        self.assertEqual(len(rows), 7)
        for element, amount in ((self.game.material, 30000000.0), (self.game.labour, 7000000.0)):
            self.assertAlmostEqual(rows.filtered(lambda r, element=element: r.cost_element_id == element).amount, amount, places=2)
        for key, level, qty, amount in (
            ("robotics", "unit", 900000, 10172250.0), ("setup", "batch", 100, 169583.33), ("support", "customer", 1000, 908.27),
            ("design", "product", 1, 827500.0), ("campaign", "customer", 1, 1236666.67),
        ):
            row = rows.filtered(lambda r, key=key: r.activity_id == self.game.activities[key])
            self.assertEqual(row.cost_level, level, key)
            self.assertAlmostEqual(row.driver_qty, qty, places=2, msg=key)
            self.assertAlmostEqual(row.rate, GAME_RATES[key], places=6, msg=key)
            self.assertAlmostEqual(row.amount, amount, delta=CENT, msg=key)
        self.assertAlmostEqual(sum(rows.mapped("amount")), self._e_result(run, self.game.cap).amount, places=2)

    def test_ac10_structure_is_in_no_bill(self):
        # FS-0404 par. 11: what serves nobody is in the bill of nobody
        run = self._game_run()
        for obj in (self.game.cap, self.game.glass):
            self.assertNotIn(self.game.activities["structure"], self._bill(run, obj).activity_id)

    def test_ac11_from_the_bill_to_the_pool(self):
        # FS-0404 AC-11: 100 setups at 1,695.833333, then the pool of 2,035,000 and the resources it is made of
        run = self._game_run()
        row = self._bill(run, self.game.cap).filtered(lambda r: r.activity_id == self.game.activities["setup"])
        pool = self._e_opened(row.action_cmc_open_pool(), self.direction)
        self.assertEqual(pool, self._e_row(run, self.game.activities["setup"]))
        self.assertAlmostEqual(pool.total_cost, 2035000.0, places=2)
        costs = self._e_opened(pool.action_cmc_bill_of_costs(), self.direction)
        self.assertAlmostEqual(sum(costs.mapped("amount")), 2035000.0, places=2)
        labour = costs.filtered(lambda f: f.source_resource_id == self.game.resources["Indirect labour"])
        self.assertAlmostEqual(labour.amount, 400000.0, places=2)
        self.assertNotIn(self.game.resources["Robot lease"], costs.source_resource_id)

    def test_ac11_from_the_resource_to_its_entries(self):
        # FS-0404 par. 8.4: the last step of the drill-down are the analytic lines of the resource in the period
        run = self._game_run()
        flow = self._e_flows(run, "resource").filtered(
            lambda f: f.source_resource_id == self.game.resources["Indirect labour"] and f.target_activity_id == self.game.activities["setup"])
        lines = self._e_opened(flow.with_user(self.analyst).action_cmc_open_entries())
        self.assertEqual(lines._name, "account.analytic.line")
        self.assertEqual(lines.cmc_cost_element_id, self.game.elements["Indirect labour"])
        self.assertAlmostEqual(sum(lines.mapped("amount")), -2000000.0, places=2)

    # ---- confirmation -----------------------------------------------------

    def test_ac12_confirmed_run_is_frozen(self):
        # FS-0404 AC-12: after the Controller confirms, neither an input nor a result moves, not even for him
        run = self._game_run().with_user(self.controller)
        run.action_cmc_confirm()
        self.assertTrue(run.cmc_confirmed)
        edits = {
            "direct": lambda: run.write({"trace_direct": False}),
            "rate type": lambda: run.write({"rate_type": "budget"}),
            "upper levels": lambda: run.write({"upper_levels": "keep"}),
            "resource driver": lambda: run.resource_line_ids[0].write({"percent": 1}),
            "edge": lambda: run.line_ids[0].write({"driver_qty": 1}),
            "capacity": lambda: run.write({"capacity_line_ids": [Command.create({"activity_id": self.game.activities["setup"].id, "practical_capacity": 9})]}),
            "result": lambda: run.result_ids[0].write({"amount": 1}),
            "pool": lambda: run.activity_cost_ids[0].write({"total_cost": 1}),
            "check": lambda: run.check_ids[0].write({"status": "ok"}),
        }
        for label, edit in edits.items():
            with self.subTest(edit=label), self.assertRaises(UserError):
                edit()

    def test_ac12_only_the_controller_confirms_and_reopens(self):
        # FS-0404 par. 3: the Analyst computes; confirming and reopening are the Controller's
        run = self._game_run()
        with self.assertRaises(AccessError):
            run.action_cmc_confirm()
        run.with_user(self.controller).action_cmc_confirm()
        with self.assertRaises(AccessError):
            run.action_reset_to_draft()
        run.with_user(self.controller).action_reset_to_draft()
        self.assertEqual(run.state, "draft")
        self.assertFalse(run.check_ids)

    def test_ac13_used_by_a_confirmed_run(self):
        # FS-0404 AC-13: the profitability of the customers reads this run: it cannot be reopened under it
        run = self._game_run()
        downstream = self._game_run(name="Customer profitability 2026")
        # what the engine of the consumer does while it computes (order and customer profitability live in another module)
        downstream.with_context(cmc_run_state=CMC_RUN_STATE)._cmc_record_usage(run)
        run.with_user(self.controller).action_cmc_confirm()
        downstream.with_user(self.controller).action_cmc_confirm()
        for method in ("action_reset_to_draft", "action_cmc_unconfirm"):
            with self.subTest(method=method), self._a_refused("Customer profitability 2026"):
                getattr(run.with_user(self.controller), method)()
        self.assertTrue(run.cmc_confirmed)
        self.assertEqual(run.state, "done")

    def test_ac14_closed_period(self):
        # FS-0404 AC-14: December 2026 closed for the Actual: no run of the year is computed
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_game_run_vals(self.game))
        self.env["cmc.control.period"].create({"company_id": self.company_a.id, "date": date(2026, 12, 1)}).with_user(self.controller).action_close()
        with self._a_refused("is closed for version Actual"):
            run.action_compute()
        self.assertEqual(run.state, "draft")

    def test_recompute_says_what_moved(self):
        # FS-0404 par. 7.2: the sources changed and the run is computed again: the difference from the previous compute is written
        run = self._game_run()
        self.assertFalse(run.recompute_summary)
        run.action_reset_to_draft()
        self._e_cost(self.game.center, 72000, self.game.elements["Engineering"], self.game.day)
        run.action_compute()
        self.assertIn("72,000.00", run.recompute_summary)
        self.assertAlmostEqual(run.total_resource_cost, 33072000.0, places=2)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0404 par. 11, read from the catalogue
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0404Secondary(AbcRunCase):
    """Small networks: every activity has its own centre and its own resource."""

    @classmethod
    def _e_build(cls):
        cls.staff_model = cls._a_model("Secondary activities", year=2028)
        cls.process = cls._e_process("ESP", cls.staff_model)
        cls.work_driver = cls._e_driver("ESD", "batch", name="Jobs")
        partner = cls.env["res.partner"].create({"name": "FS-0404 customer"})
        cls.customer = cls.env["cmc.cost.object"]._cmc_ensure_objects(partner, company=cls.company_a, object_type="customer")

    def _activity(self, name, code, amount, kind="primary", level="batch"):
        """An activity with its pool: the resource of a centre that has exactly that cost."""
        a = SimpleNamespace(name=name)
        center = self._e_center("Centre %s" % code)
        vals = {"activity_type": kind}
        if kind == "secondary":
            vals["reassign_driver_id"] = self.headcount.id
        a.activity = self._e_activity(
            name, code, self.process, center, level, self.work_driver if kind == "primary" and level != "facility" else None, self.staff_model, **vals)
        resource = self._e_resource("People %s" % code, "R%s" % code, center, model=self.staff_model)
        if amount:
            self._e_cost(center, amount, self.salaries, date(2028, 1, 15))
        a.line = Command.create({"resource_id": resource.id, "activity_id": a.activity.id, "percent": 100})
        return a

    def _run_vals(self, activities, edges, **vals):
        """``edges``: (activity, activity or None = the customer, quantity)."""
        return {
            "name": "Secondary", "company_id": self.company_a.id, "model_id": self.staff_model.id, "date_from": date(2028, 1, 1), "date_to": date(2028, 1, 31),
            "resource_line_ids": [a.line for a in activities],
            "line_ids": [self._e_edge(source.activity, target.activity if target else self.customer, qty) for source, target, qty in edges], **vals,
        }

    def _reciprocal(self, maintenance_cost=10000, computing_cost=5000, suffix=""):
        """Maintenance 20 % to Computing, Computing 10 % to Maintenance; the rest to two primary activities."""
        maintenance = self._activity("Maintain the machines", "S-MNT%s" % suffix, maintenance_cost, "secondary")
        computing = self._activity("Run the information systems", "S-ICT%s" % suffix, computing_cost, "secondary")
        press, pack = self._activity("Run the press", "P-PRS%s" % suffix, 0), self._activity("Pack the goods", "P-PCK%s" % suffix, 0)
        edges = [
            (maintenance, computing, 20), (maintenance, press, 50), (maintenance, pack, 30), (computing, maintenance, 10), (computing, press, 60),
            (computing, pack, 30), (press, None, 7), (pack, None, 3),
        ]
        return SimpleNamespace(all=[maintenance, computing, press, pack], edges=edges, maintenance=maintenance, computing=computing, press=press, pack=pack)

    def _received(self, run, source, target):
        return sum(self._e_flows(run, "activity").filtered(
            lambda f: f.source_activity_id == source.activity and f.target_activity_id == target.activity).mapped("amount"))

    def test_ac05_secondary_before_primary(self):
        # FS-0404 AC-05: 30,000 of staff management by headcount 4 / 6 / 5, then to the objects; the bill of the object does not show it
        staff = self._activity("Manage the staff", "S-HR", 30000, "secondary")
        receive, setup, ship = (self._activity(name, code, 1000) for name, code in (
            ("Receive the orders", "P-RCV"), ("Set up the machine", "P-SET"), ("Ship the goods", "P-SHP")))
        run = self._e_compute(self._run_vals(
            [staff, receive, setup, ship],
            [(staff, receive, 4), (staff, setup, 6), (staff, ship, 5), (receive, None, 1), (setup, None, 1), (ship, None, 1)],
        ))
        for primary, amount in ((receive, 8000.0), (setup, 12000.0), (ship, 10000.0)):
            row = self._e_row(run, primary.activity)
            self.assertAlmostEqual(row.received_cost, amount, places=2, msg=primary.name)
            self.assertAlmostEqual(row.total_cost, amount + 1000.0, places=2, msg=primary.name)
            costs = self._e_opened(row.action_cmc_bill_of_costs())
            self.assertAlmostEqual(costs.filtered(lambda f: f.source_activity_id == staff.activity).amount, amount, places=2, msg=primary.name)
        result = self._e_result(run, self.customer)
        self.assertAlmostEqual(result.amount, 33000.0, places=2)
        self.assertEqual(self._e_opened(result.action_cmc_bill_of_activities()).activity_id, receive.activity | setup.activity | ship.activity)
        self.assertAlmostEqual(self._e_check(run, "stage_secondary").expected, 30000.0, places=2)
        self._e_assert_conserved(run)

    def test_ac06_activity_that_serves_nobody(self):
        # FS-0404 AC-06: charity is a structure activity: its 5,000 stay there
        charity = self._activity("Give to charity", "F-CHA", 5000, level="facility")
        press = self._activity("Run the press", "P-PRS", 1000)
        run = self._e_compute(self._run_vals([charity, press], [(press, None, 1)]))
        self.assertAlmostEqual(run.sustaining_cost, 5000.0, places=2)
        self.assertAlmostEqual(run.unallocated_amount, 0.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.customer).amount, 1000.0, places=2)
        self._e_assert_conserved(run)

    def test_ac06_secondary_without_receivers(self):
        # FS-0404 par. 11: a secondary activity nobody uses in the period is not pushed anywhere: structure
        idle = self._activity("Train the staff", "S-TRN", 5000, "secondary")
        press = self._activity("Run the press", "P-PRS", 1000)
        run = self._e_compute(self._run_vals([idle, press], [(press, None, 1)]))
        self.assertAlmostEqual(run.sustaining_cost, 5000.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.customer).amount, 1000.0, places=2)
        self._e_assert_conserved(run)

    def test_ac15_reciprocal_activities(self):
        # FS-0404 AC-15: M = 10,000 + 10 % C and C = 5,000 + 20 % M: 10,714.29 and 7,142.86; 8,571.43 + 6,428.57 reach the primaries
        r = self._reciprocal()
        run = self._e_compute(self._run_vals(r.all, r.edges))
        self.assertAlmostEqual(self._e_row(run, r.maintenance.activity).total_cost, 10714.29, places=2)
        self.assertAlmostEqual(self._e_row(run, r.computing.activity).total_cost, 7142.86, places=2)
        self.assertAlmostEqual(self._received(run, r.maintenance, r.press) + self._received(run, r.maintenance, r.pack), 8571.43, places=2)
        self.assertAlmostEqual(self._received(run, r.computing, r.press) + self._received(run, r.computing, r.pack), 6428.57, places=2)
        self.assertAlmostEqual(self._e_row(run, r.press.activity).received_cost + self._e_row(run, r.pack.activity).received_cost, 15000.0, places=2)
        self.assertAlmostEqual(self._e_result(run, self.customer).amount, 15000.0, places=2)
        # own cost is counted once, whatever goes round the loop
        self.assertAlmostEqual(run.total_activity_cost, 15000.0, places=2)
        self._e_assert_conserved(run)

    def test_ac15_reciprocal_note_in_the_checks(self):
        # FS-0404 par. 7.2: who reads the run knows the equations were used, and between whom
        r = self._reciprocal()
        note = self._e_check(self._e_compute(self._run_vals(r.all, r.edges)), "reciprocal")
        self.assertEqual(note.status, "ok")
        self.assertIn("Maintain the machines", note.message)
        self.assertIn("Run the information systems", note.message)

    def test_ac15_reciprocal_conserves_awkward_amounts(self):
        # plan invariant 1: cents that do not divide are neither created nor lost in the loop
        for index, amounts in enumerate(((0.01, 0.0), (1000.03, 0.01), (3333.33, 6666.67))):
            with self.subTest(amounts=amounts):
                self.staff_model.resource_ids.active = False  # each case has its own people
                r = self._reciprocal(*amounts, suffix=str(index))
                run = self._e_compute(self._run_vals(r.all, r.edges))
                self.assertAlmostEqual(self._e_result(run, self.customer).amount, sum(amounts), places=2)
                self._e_assert_conserved(run)
                for a in r.all:
                    row = self._e_row(run, a.activity)
                    given = sum(run.flow_ids.filtered(lambda f, a=a: f.source_activity_id == a.activity).mapped("amount"))
                    self.assertAlmostEqual(given, row.total_cost, places=2, msg=a.name)

    def test_ac15_reciprocal_with_unused_capacity(self):
        # FS-0405 par. 8.6 with a loop: maintenance can give 125 and gives 100: a fifth of its solved cost is unused, nothing is lost
        r = self._reciprocal()
        run = self._e_compute(self._run_vals(r.all, r.edges, capacity_line_ids=[
            Command.create({"activity_id": r.maintenance.activity.id, "practical_capacity": 125})]))
        # M = 10,000 + 10 % C, C = 5,000 + 16 % M -> M = 10,500 / 0.984
        self.assertAlmostEqual(self._e_row(run, r.maintenance.activity).total_cost, 10670.73, delta=CENT)
        self.assertAlmostEqual(run.unused_capacity_cost, 2134.15, delta=CENT)
        self.assertAlmostEqual(self._e_result(run, self.customer).amount, 12865.85, delta=2 * CENT)
        self._e_assert_conserved(run)

    def test_ac15_loop_without_a_way_out(self):
        # FS-0404 par. 11: two activities that serve only each other have no solution
        maintenance = self._activity("Maintain the machines", "S-MNT", 10000, "secondary")
        computing = self._activity("Run the information systems", "S-ICT", 5000, "secondary")
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._run_vals([maintenance, computing], [(maintenance, computing, 1), (computing, maintenance, 1)]))
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        for text in ("Circular reassignment without a solution between the activities", "Maintain the machines", "Run the information systems"):
            self.assertIn(text, str(caught.exception))
        self.assertEqual(run.state, "draft")

    def test_objects_in_a_loop_stay_refused(self):
        # AD-118: the reciprocal method is for activities; two cost objects that feed each other are a mistake
        press = self._activity("Run the press", "P-PRS", 1000)
        vals = self._run_vals([press], [(press, None, 1)], upper_levels="descend")
        vals["line_ids"] += [self._e_edge(self.customer, self.obj_p1, 1), self._e_edge(self.obj_p1, self.customer, 1)]
        run = self.env(user=self.analyst)["cmc.abc.run"].create(vals)
        with self.assertRaises(UserError):
            run.action_compute()

    # ---- roles ------------------------------------------------------------

    def test_role_only_analyst_and_controller_compute(self):
        # FS-0404 par. 3: Direction and Responsible read
        press = self._activity("Run the press", "P-PRS", 1000)
        vals = self._run_vals([press], [(press, None, 1)])
        run = self.env(user=self.analyst)["cmc.abc.run"].create(vals)
        for user in (self.direction, self.responsible):
            with self.subTest(user=user.login):
                with self.assertRaises(AccessError):
                    run.with_user(user).action_compute()
                with self.assertRaises(AccessError):
                    self.env(user=user)["cmc.abc.run"].create(vals)

    def test_role_responsible_reads_his_pools(self):
        # FS-0404 par. 3: Mario opens the pools of Purchasing and their bill of costs, nothing of the Press department
        run = self._a_run()
        c = self.content
        rows = self.env(user=self.responsible)["cmc.abc.activity.cost"].search([("run_id", "=", run.id)])
        self.assertEqual(rows.activity_id, c.chase | c.receive | c.file | c.custrec | c.itemrec)
        chase = rows.filtered(lambda row: row.activity_id == c.chase)
        costs = self._e_opened(chase.action_cmc_bill_of_costs(), self.responsible)
        self.assertAlmostEqual(sum(costs.mapped("amount")), 7100.0, places=2)
        with self.assertRaises(AccessError):
            self._e_row(run, c.setup).with_user(self.responsible).action_cmc_bill_of_costs()

    # ---- access cost ------------------------------------------------------

    def _ring_vals(self, size):
        """``size`` secondary activities, each serving the next one and its own primary."""
        secondary = [self._activity("Serve %s" % index, "V%s-S%02d" % (size, index), 100 + index, "secondary") for index in range(size)]
        primary = [self._activity("Do %s" % index, "V%s-P%02d" % (size, index), 50) for index in range(size)]
        edges = [(s, secondary[(index + 1) % size], 1) for index, s in enumerate(secondary)]
        edges += [(s, primary[index], 4) for index, s in enumerate(secondary)] + [(p, None, 1) for p in primary]
        return self._run_vals(secondary + primary, edges)

    def _queries(self, action):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        action()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def test_compute_and_bill_query_count(self):
        # access cost: the loop, the results and the bill of 40 + 40 activities cost about the queries of 3 + 3
        # an activity without edges: Compute looks for its quantities in both runs, a fixed cost that is not the one measured here
        self._activity("Without edges", "V-IDLE", 0)
        computed, opened = [], []
        for size in (3, 40):
            self.staff_model.resource_ids.active = False
            run = self.env(user=self.analyst)["cmc.abc.run"].create(self._ring_vals(size))
            computed.append(self._queries(run.action_compute))
            result = self._e_result(run, self.customer)
            opened.append(self._queries(lambda result=result: self._e_opened(result.action_cmc_bill_of_activities()).mapped("amount")))
            self.assertAlmostEqual(result.amount, sum(100 + index for index in range(size)) + 50 * size, places=2)
        self.assertLess(computed[1] - computed[0], 40)
        self.assertLess(opened[1] - opened[0], 10)


@tagged("post_install", "-at_install")
class TestFs0404NoVersion(EngineCases, AbcModelCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e_company, cls.e_plan = cls.company_a, cls.plan

    def setUp(self):
        super().setUp()
        self.assertIn("check_ids", self.env["cmc.abc.run"]._fields, "missing contract")

    def test_run_without_version_has_no_new_check(self):
        # DL-366 / plan invariant 3: no version, no change: no checks tab, no note, the figures of the oracles
        desk = self._e_desk(cost=280000)
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_desk_run_vals(desk, (3000, 1000)))
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertRecordValues(run, [{"check_ids": [], "rate_note": False, "spending_variance": 0.0, "volume_variance": 0.0, "compute_warning": False}])
        self.assertAlmostEqual(self._e_row(run, desk.activity).rate, 70.0, places=6)

    def test_percent_row_still_raises_without_version(self):
        # DL-366: a resource spread for 95 % stays an error, not a red check
        desk = self._e_desk(cost=280000)
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._e_desk_run_vals(desk, (3000, 1000)))
        run.resource_line_ids.percent = 95
        with self._a_refused("its drivers add up to 95"):
            run.action_compute()
