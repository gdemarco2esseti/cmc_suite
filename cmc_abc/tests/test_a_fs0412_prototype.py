"""FS-0412 US-01, US-03, US-06, US-07 - rapid prototype, profiled groups, distribution in a family, sensitivity, representative branches.

CONTRACT (names in ``CONTRACT`` and ``METHODS``)
Prototype, ``cmc.abc.prototype``: ``name``, ``company_id``, ``date_from``, ``date_to``, ``average_salary`` (a year, the same for all), ``model_id``.
- Created by the Controller, it opens its own draft version, kind ``prototype``, "Model 0 - 2026". The Analyst fills it in and computes it.
- ``group_ids`` -> ``cmc.abc.prototype.group``: ``name``, ``headcount``, ``center_id``, ``cost`` = headcount x salary x months / 12, ``line_ids``.
- ``cmc.abc.prototype.line``: ``name``, ``percent``, ``ideal_object_code`` A..E, ``driver_id``, ``driver_qty`` (estimate), ``pool_amount``, ``rate``, ``warning`` (advice:
  the text of the dictionary, lot A1, about meetings and supervision; it never stops the save).
- ``action_compute()``: at most 3 lines a group, steps of 5 %, no line at 80 % or more, 100 % in all (parameters and texts of the time surveys, lot A2);
  code D stays at the facility level. ``total_cost`` = ``object_cost`` + ``structure_cost``; ``total_spending`` = cost base of the company in the period.
- ``registry_headcount``: proposed by the hook ``_cmc_registry_headcount()`` (0 = unknown; ``hr`` is not a dependency), editable; ``warning``.
- ``action_cmc_build_model()`` (Controller) writes the groups in the version: one process, one resource (with ``headcount``) and the activities of each
  group that has a center; again = update, never a second copy.
- ``basis_ids`` -> ``cmc.abc.prototype.basis``: ``name``, ``first_label``, ``second_label``. ``customer_ids`` -> ``cmc.abc.prototype.customer``: ``partner_id``
  (once per prototype), ``second_basis_ids`` = the bases on which he is at the second extreme, ``profile_id``. ``volume_driver_id``.
- ``action_cmc_generate_groups()`` -> ``profile_ids`` (``cmc.abc.prototype.profile``: ``name``, ``second_basis_ids``, ``intermediate_id``): 2 x 2 x 2 intermediate
  objects of lot A3 driven by ``volume_driver_id``; again = the same eight, with the customers of today.
Family, ``cmc.abc.intermediate.member_ids`` (cost objects): when set, the prefill sends the intermediate to its members only, by the quantity of its driver.
Sensitivity, ``cmc.abc.sensitivity`` (transient): ``run_id``, ``line_ids`` (``activity_id``, ``change_percent``), ``result_ids`` (``cost_object_id``,
  ``base_amount``, ``new_amount``, ``difference``, ``difference_percent``), ``base_total``, ``new_total``; ``action_compute()``. Created without lines it proposes the
  activities of Pareto class A at ``cmc.abc.model.sensitivity_pct`` (10). The change follows the secondary activities; the run is not written.
Branches: ``cmc.abc.branch.type`` (``name``, ``company_id``, ``cost_object_id`` created with it, ``branch_ids``) and ``cmc.abc.branch`` (``name``, ``type_id``, ``active``).
- A type is modelled once: the cost of its object is the cost of ONE branch. ``run.branch_cost_ids`` (``cmc.abc.branch.cost``: ``branch_id``, ``type_id``,
  ``amount``), ``run.branch_count``, ``run.branch_total_cost``: the network, outside the conservation of the run (its ledger holds the sample only).
"""

from datetime import date
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged
from odoo.tools import mute_logger

from .a_abm_common import JAN, A8Case
from .test_a_fs0401 import MSG_PROTOTYPE

YEAR = (date(2026, 1, 1), date(2026, 12, 31))
MSG_HEADCOUNT = "The headcount of the prototype is %(included)s people out of %(total)s: some functions are left out."
ITALIAN = {MSG_HEADCOUNT: "L'organico del prototipo è %(included)s persone su %(total)s: alcune funzioni sono escluse."}


@tagged("post_install", "-at_install")
class TestFs0412Prototype(A8Case):
    CONTRACT = {
        "cmc.abc.prototype": (
            "name", "company_id", "date_from", "date_to", "average_salary", "model_id", "group_ids", "registry_headcount", "warning", "total_cost",
            "object_cost", "structure_cost", "total_spending", "basis_ids", "customer_ids", "profile_ids", "volume_driver_id"),
        "cmc.abc.prototype.group": ("name", "headcount", "center_id", "cost", "line_ids"),
        "cmc.abc.prototype.line": ("name", "percent", "ideal_object_code", "driver_id", "driver_qty", "pool_amount", "rate", "warning"),
        "cmc.abc.prototype.basis": ("name", "first_label", "second_label"),
        "cmc.abc.prototype.customer": ("partner_id", "second_basis_ids", "profile_id"),
        "cmc.abc.prototype.profile": ("name", "second_basis_ids", "intermediate_id"),
        "cmc.abc.intermediate": ("cost_object_id", "cost_object_driver_id", "member_ids"),
        "cmc.abc.resource": ("headcount",),
    }
    METHODS = {"cmc.abc.prototype": ("action_compute", "action_cmc_build_model", "action_cmc_generate_groups", "_cmc_registry_headcount")}

    @classmethod
    def _e_build(cls):
        super()._e_build()
        cls.visits = cls._e_driver("A8VIS", "customer", name="Sales visits")
        cls.disputes = cls._e_driver("A8DIS", "customer", name="Disputes")
        cls.volume = cls._e_driver("A8VOL", "unit", name="Volume")
        cls.sales = cls._a_center("Sales", manager=cls.responsible)

    def _salesmen(self, shares=(45, 35, 20), **vals):
        """Cokins 14.2: 45 people; visits 45 % (C), disputes 35 % (C), strategies 20 % (D)."""
        lines = [
            {"name": "Make sales visits", "ideal_object_code": "C", "driver_id": self.visits.id, "driver_qty": 5400},
            {"name": "Handle the customer disputes", "ideal_object_code": "C", "driver_id": self.disputes.id, "driver_qty": 1200},
            {"name": "Define the strategies", "ideal_object_code": "D"},
        ]
        return Command.create({"name": "Salesmen", "headcount": 45, "center_id": self.sales.id, "line_ids": [
            Command.create({**line, "percent": share}) for line, share in zip(lines, shares)], **vals})

    def _prototype(self, *groups, user=None, **vals):
        return self.env(user=user or self.controller)["cmc.abc.prototype"].create({
            "company_id": self.company_a.id, "date_from": YEAR[0], "date_to": YEAR[1], "average_salary": 48000,
            "group_ids": list(groups or [self._salesmen()]), **vals})

    # ---- US-01 ------------------------------------------------------------

    def test_ac01_opens_the_model_zero(self):
        # FS-0412 par. 7.1 step 1: the wizard opens "Model 0 - 2026", a draft of kind prototype
        self.assertRecordValues(self._prototype().model_id, [{
            "name": "Model 0 - 2026", "kind": "prototype", "state": "draft", "date_from": YEAR[0], "date_to": YEAR[1], "company_id": self.company_a.id}])

    def test_ac01_pools_from_people_and_salary(self):
        # FS-0412 AC-01: 45 people at 48,000 = 2,160,000: pools 972,000 / 756,000 / 432,000
        prototype = self._prototype()
        prototype.action_compute()
        self.assertAlmostEqual(prototype.group_ids.cost, 2160000.0, places=2)
        self.assertEqual([round(amount, 2) for amount in prototype.group_ids.line_ids.mapped("pool_amount")], [972000.0, 756000.0, 432000.0])

    def test_ac01_salary_is_annual(self):
        # FS-0412 par. 5.2: the salary is a yearly one: a half-year prototype costs half
        prototype = self._prototype(date_to=date(2026, 6, 30))
        prototype.action_compute()
        self.assertAlmostEqual(prototype.total_cost, 1080000.0, places=2)

    def test_ac02_rates_and_structure(self):
        # FS-0412 AC-02: 180 a visit, 630 a dispute; the 432,000 of the strategies (code D) stay with the structure; the Analyst may compute
        prototype = self._prototype().with_user(self.analyst)
        prototype.action_compute()
        self.assertEqual([round(rate, 2) for rate in prototype.group_ids.line_ids.mapped("rate")], [180.0, 630.0, 0.0])
        self._money(prototype, {"total_cost": 2160000, "object_cost": 1728000, "structure_cost": 432000})

    def test_ac02_spending_of_the_period_from_the_ledger(self):
        # FS-0412 par. 5.2: the total spending is the one datum read from the ledger, to see how much the prototype leaves out
        self._a_cost(self.press, 3000000, date(2026, 6, 15))
        prototype = self._prototype()
        prototype.action_compute()
        self.assertAlmostEqual(prototype.total_spending, 3000000.0, places=2)

    def test_ac02_shares_of_a_group(self):
        # FS-0412 par. 6: steps of 5 %, nothing at 80 % or more, 100 % in all: the texts of the time surveys
        for shares, message in (
            ((42, 38, 20), "Use shares in steps of 5%."), ((80, 10, 10), "An activity at 80% or more must be split into two activities."),
            ((45, 35, 10), "The shares add up to 90%: they must be 100%."),
        ):
            with self.subTest(shares=shares), self._a_refused(message):
                self._prototype(self._salesmen(shares)).action_compute()

    def test_ac02_at_most_three_activities(self):
        # FS-0412 par. 5.2: up to three activities a group: a prototype, not a dictionary
        prototype = self._prototype(self._salesmen((40, 30, 20)))
        prototype.group_ids.line_ids = [Command.create({"name": "Visit the fairs", "percent": 10, "ideal_object_code": "D"})]
        with self.assertRaises(UserError):
            prototype.action_compute()

    def test_ac03_meetings_are_advised_against(self):
        # FS-0412 AC-03: "Attend meetings" is saved with the advice; work that serves an object has none
        lines = [("Attend meetings", True), ("Partecipare a riunioni", True), ("Supervise the staff", True), ("Make sales visits", False)]
        prototype = self._prototype(Command.create({"name": "Salesmen", "headcount": 1, "line_ids": [
            Command.create({"name": name, "percent": 25, "ideal_object_code": "C"}) for name, _advised in lines]}))
        for line, (name, advised) in zip(prototype.group_ids.line_ids, lines):
            with self.subTest(name=name):
                self.assertEqual(MSG_PROTOTYPE in (line.warning or ""), advised)

    def test_ac04_incomplete_headcount(self):
        # FS-0412 AC-04: 105 people out of 120: some functions are left out; 120 out of 120: nothing to say
        clerks = Command.create({"name": "Clerks", "headcount": 60, "line_ids": [
            Command.create({"name": name, "percent": 50, "ideal_object_code": "D"}) for name in ("Keep the ledger", "Pay the staff")]})
        prototype = self._prototype(self._salesmen(), clerks, registry_headcount=120)
        prototype.action_compute()
        self.assertIn(MSG_HEADCOUNT % {"included": 105, "total": 120}, prototype.warning)
        prototype.group_ids[1].headcount = 75
        prototype.action_compute()
        self.assertFalse(prototype.warning)

    def test_ac04_headcount_of_the_registry(self):
        # FS-0412 AC-04: the total is proposed by the module that owns the employees; without one it is unknown and nothing is claimed
        Prototype = type(self.env["cmc.abc.prototype"])
        # why a patch: the employees are not a dependency of cmc_abc, their module extends this hook
        with patch.object(Prototype, "_cmc_registry_headcount", lambda self: 0):
            prototype = self._prototype()
            prototype.action_compute()
            self.assertFalse(prototype.warning)
        with patch.object(Prototype, "_cmc_registry_headcount", lambda self: 120):
            prototype = self._prototype(date_from=date(2025, 1, 1), date_to=date(2025, 12, 31))
            self.assertEqual(prototype.registry_headcount, 120)

    def test_us01_content_of_the_version(self):
        # FS-0412 par. 7.1: the draft version gets the dictionary of the prototype, once, and can be approved as the base
        prototype = self._prototype()
        prototype.action_compute()
        prototype.action_cmc_build_model()
        prototype.group_ids.headcount = 50
        prototype.action_compute()
        prototype.action_cmc_build_model()
        model = prototype.model_id
        activities = model.activity_ids.filtered(lambda a: a.node_type == "activity").sorted("id")
        self.assertRecordValues(activities, [
            {"name": "Make sales visits", "cost_level": "customer", "driver_id": self.visits.id, "center_id": self.sales.id, "ideal_object_code": "C"},
            {"name": "Handle the customer disputes", "cost_level": "customer", "driver_id": self.disputes.id, "center_id": self.sales.id, "ideal_object_code": "C"},
            {"name": "Define the strategies", "cost_level": "facility", "driver_id": False, "center_id": self.sales.id, "ideal_object_code": "D"},
        ])
        self.assertTrue(activities.process_id)
        self.assertRecordValues(model.resource_ids, [{"name": "Salesmen", "center_id": self.sales.id, "headcount": 50.0}])
        with self._a_refused("Document the assumptions of the model before approving it."):
            self._e_approve(model)
        model.with_user(self.controller).assumptions = "One average salary; 5 productive hours out of 8"
        self._e_approve(model)
        self.assertEqual(model.state, "approved")

    def test_us01_roles(self):
        # FS-0412 par. 3: only the Controller opens a version and writes in it; Direction reads
        with self.assertRaises(AccessError):
            self._prototype(user=self.analyst)
        prototype = self._prototype()
        prototype.with_user(self.analyst).action_compute()
        with self.assertRaises(AccessError):
            prototype.with_user(self.analyst).action_cmc_build_model()
        self.assertAlmostEqual(prototype.with_user(self.direction).total_cost, 2160000.0, places=2)
        with self.assertRaises(AccessError):
            prototype.with_user(self.direction).write({"average_salary": 1})
        with self.assertRaises(AccessError):
            prototype.with_user(self.responsible).read(["average_salary"])

    def test_us01_other_company(self):
        prototype = self._prototype()
        company_b = self.env["res.company"].create({"name": "CMC F2-04 prototype B"})
        user_b = self._a_user("f204_proto_b", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=user_b, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        for records in (prototype, prototype.group_ids, prototype.group_ids.line_ids):
            self.assertFalse(env_b[records._name].search([("id", "in", records.ids)]), records._name)

    # ---- US-03 ------------------------------------------------------------

    def _profiled(self, count=10):
        """Near / far, standard / special, rare / frequent; customer i is at the second extreme of the bases set in the bits of i."""
        prototype = self._prototype(volume_driver_id=self.volume.id, basis_ids=[
            Command.create({"name": name, "first_label": first, "second_label": second})
            for name, first, second in (("Distance", "near", "far"), ("Request", "standard", "special"), ("Frequency", "rare", "frequent"))])
        partners = self.env["res.partner"].create([{"name": "Customer %02d" % index} for index in range(count)])
        prototype.customer_ids = [
            Command.create({"partner_id": partner.id, "second_basis_ids": [
                Command.set([basis.id for bit, basis in enumerate(prototype.basis_ids) if index >> bit & 1])]})
            for index, partner in enumerate(partners)
        ]
        return prototype, partners

    def _objects(self, partners):
        return self.env["cmc.cost.object"]._cmc_ensure_objects(partners, company=self.company_a)

    def test_ac10_eight_groups(self):
        # FS-0412 AC-10: 2 x 2 x 2 = 8 intermediate objects, generated by the Analyst; every customer is in exactly one
        prototype, partners = self._profiled()
        prototype.with_user(self.analyst).action_cmc_generate_groups()
        profiles = prototype.profile_ids
        self.assertEqual(len(profiles), 8)
        self.assertEqual(len(profiles.intermediate_id.cost_object_id), 8)
        self.assertEqual(set(profiles.intermediate_id.cost_object_id.mapped("cost_role")), {"intermediate"})
        self.assertEqual(profiles.intermediate_id.cost_object_driver_id, self.volume)
        self.assertEqual(len(set(profiles.mapped("name"))), 8)
        members = [obj for profile in profiles for obj in profile.intermediate_id.member_ids]
        self.assertEqual(len(members), 10)
        self.assertEqual(self.env["cmc.cost.object"].union(*members), self._objects(partners))
        # customers 0 and 8 are near, standard and rare; customer 1 is far
        first, second = prototype.customer_ids[0].profile_id, prototype.customer_ids[1].profile_id
        self.assertEqual(first.intermediate_id.member_ids, self._objects(partners[0] | partners[8]))
        self.assertEqual(second.second_basis_ids.mapped("name"), ["Distance"])
        self.assertIn("far", second.name)

    def test_ac10_generated_again(self):
        # FS-0412 AC-10: pressing again keeps the eight groups; a customer who changed profile leaves the old one
        prototype, partners = self._profiled()
        prototype.action_cmc_generate_groups()
        intermediates = prototype.profile_ids.intermediate_id
        prototype.customer_ids[0].second_basis_ids = prototype.basis_ids
        prototype.action_cmc_generate_groups()
        self.assertEqual(prototype.profile_ids.intermediate_id, intermediates)
        moved = self._objects(partners[0])
        holders = intermediates.filtered(lambda i: moved in i.member_ids)
        self.assertEqual(len(holders), 1)
        self.assertEqual(holders.member_ids, moved | self._objects(partners[7]))

    def test_ac10_customer_only_once(self):
        # FS-0412 AC-10: a customer listed twice would be in two groups
        prototype, partners = self._profiled(1)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.env["cmc.abc.prototype.customer"].create({"prototype_id": prototype.id, "partner_id": partners.id})

    def test_ac10_query_count(self):
        # access cost: the customers are the whole registry: 200 of them cost about as many queries as 8
        small, big = self._profiled(8)[0], self._profiled(200)[0]
        few, many = self._count_queries(small.action_cmc_generate_groups), self._count_queries(big.action_cmc_generate_groups)
        self.assertEqual(len(big.profile_ids.intermediate_id.member_ids), 200)
        self.assertLessEqual(many, few + 10)

    def test_ac11_distribution_in_the_family_by_volume(self):
        # FS-0412 AC-11: 12,000 of "Special pens" on 100, 200 and 300 pieces: 2,000 / 4,000 / 6,000; a product outside the family gets nothing
        products = self.env["product.product"].create([{"name": name} for name in ("Pen 1", "Pen 2", "Pen 3", "Pencil")])
        pens = self.env["cmc.cost.object"]._cmc_ensure_objects(products, company=self.company_a)
        for obj, volume in zip(pens, (100, 200, 300, 400)):
            self._e_fact(self.volume, volume, JAN[0], obj)
        family = self.env(user=self.controller)["cmc.abc.intermediate"].create({
            "name": "Special pens", "company_id": self.company_a.id, "cost_object_driver_id": self.volume.id, "member_ids": [Command.set(pens[:3].ids)]})
        self._e_fact(self.setups, 1, JAN[0], family.cost_object_id)
        run = self.env(user=self.analyst)["cmc.abc.run"].create({
            **self._run_vals([self._work("Assemble the pens", [(self.press, 12000)])]), "line_ids": []})
        run.action_cmc_prefill_lines()
        run.action_compute()
        for pen, amount in zip(pens, (2000, 4000, 6000)):
            self.assertAlmostEqual(self._e_result(run, pen).amount, amount, places=2)
        self.assertFalse(self._e_result(run, pens[3]))
        self.assertAlmostEqual(run.total_object_cost, 12000.0, places=2)

    def test_messages_have_the_italian_of_the_spec(self):
        self._assert_italian(ITALIAN)

    def test_screens_open(self):
        # FS-0412 par. 6: the entries of the ABC menu open for the Controller and for the Analyst
        for user in (self.controller, self.analyst):
            self._assert_screens(user, "action_cmc_abc_prototype", "action_cmc_abc_sensitivity", "action_cmc_abc_branch")


@tagged("post_install", "-at_install")
class TestFs0412Sensitivity(A8Case):
    CONTRACT = {
        "cmc.abc.model": ("sensitivity_pct",),
        "cmc.abc.sensitivity": ("run_id", "line_ids", "result_ids", "base_total", "new_total"),
        "cmc.abc.sensitivity.line": ("activity_id", "change_percent"),
        "cmc.abc.sensitivity.result": ("cost_object_id", "base_amount", "new_amount", "difference", "difference_percent"),
    }
    METHODS = {"cmc.abc.sensitivity": ("action_compute",)}

    def _sensitivity(self, run, changes):
        wizard = self.env(user=self.analyst)["cmc.abc.sensitivity"].create({"run_id": run.id, "line_ids": [
            Command.create({"activity_id": activity.id, "change_percent": change}) for activity, change in changes.items()]})
        wizard.action_compute()
        return wizard

    def _assert_result(self, wizard, expected):
        self.assertEqual(wizard.result_ids.cost_object_id, self.env["cmc.cost.object"].union(*expected))
        for obj, (base, new, percent) in expected.items():
            row = wizard.result_ids.filtered(lambda r, obj=obj: r.cost_object_id == obj)
            self._money(row, {"base_amount": base, "new_amount": new, "difference": new - base, "difference_percent": percent})

    def test_ac16_errors_are_dampened(self):
        # FS-0412 AC-16: A +10 % and B -10 %: P1 100 -> 102 (+2 %), P2 100 -> 98 (-2 %), total 200; the run does not move
        a, b = self._work("Do A", [(self.press, 100)]), self._work("Do B", [(self.press, 100)])
        run = self._e_compute(self._run_vals([a, b], quantities={
            a[0]: [(self.obj_p1, 60), (self.obj_p2, 40)], b[0]: [(self.obj_p1, 40), (self.obj_p2, 60)]}))
        wizard = self._sensitivity(run, {a[0]: 10, b[0]: -10})
        self._assert_result(wizard, {self.obj_p1: (100, 102, 2), self.obj_p2: (100, 98, -2)})
        self._money(wizard, {"base_total": 200, "new_total": 200})
        self.assertAlmostEqual(self._e_result(run, self.obj_p1).amount, 100.0, places=2)

    def test_ac16_change_follows_the_secondary_activities(self):
        # FS-0412 US-06: HR 4,200 is charged to the setup: +10 % = 420 reaches P1 and P2 by the setup hours, 30 and 144
        run = self._a_run()
        wizard = self._sensitivity(run, {self.content.hr: 10})
        got = {row.cost_object_id: round(row.difference, 2) for row in wizard.result_ids if row.difference}
        self.assertEqual(got, {self.obj_p1: 72.41, self.obj_p2: 347.59})

    def test_ac16_proposes_the_heavy_activities(self):
        # FS-0412 US-06: the estimates that weigh most (class A: the setup, 75 % of the cost) at the percentage of the version
        run = self._a_run()
        self.assertEqual(self.approved_model.sensitivity_pct, 10.0)
        wizard = self.env(user=self.analyst)["cmc.abc.sensitivity"].create({"run_id": run.id})
        self.assertRecordValues(wizard.line_ids, [{"activity_id": self.content.setup.id, "change_percent": 10.0}])

    def test_ac16_draft_run_is_refused(self):
        run = self.env(user=self.analyst)["cmc.abc.run"].create(self._a_run_vals(self.content))
        with self.assertRaises(UserError):
            self._sensitivity(run, {self.content.setup: 10})


@tagged("post_install", "-at_install")
class TestFs0412Branches(A8Case):
    CONTRACT = {
        "cmc.abc.branch.type": ("name", "company_id", "cost_object_id", "branch_ids"),
        "cmc.abc.branch": ("name", "type_id", "company_id", "active"),
        "cmc.abc.branch.cost": ("run_id", "branch_id", "type_id", "amount"),
        "cmc.abc.run": ("branch_cost_ids", "branch_count", "branch_total_cost"),
    }

    def _network(self, *counts):
        """Types A, B, C at 3,000 / 2,000 / 1,000 a branch, with ``counts`` branches in the registry."""
        types = self.env(user=self.controller)["cmc.abc.branch.type"].create([
            {"name": "Type %s" % letter, "company_id": self.company_a.id, "branch_ids": [
                Command.create({"name": "Branch %s%02d" % (letter, index)}) for index in range(count)]}
            for letter, count in zip("ABC", counts)])
        work = self._work("Serve the counter", [(self.press, 6000)])
        vals = self._run_vals([work], quantities={work[0]: list(zip(types.cost_object_id, (3, 2, 1)))})
        return types, self.env(user=self.analyst)["cmc.abc.run"].create(vals)

    def test_ac17_branches_get_the_cost_of_their_type(self):
        # FS-0412 AC-17: 14 + 23 + 16 = 53 branches, each at the cost of its type; the run itself stays at the 6,000 it read
        types, run = self._network(14, 23, 16)
        run.action_compute()
        self.assertEqual((run.branch_count, len(run.branch_cost_ids), len(run.branch_cost_ids.branch_id)), (53, 53, 53))
        for branch_type, count, amount in zip(types, (14, 23, 16), (3000, 2000, 1000)):
            rows = run.branch_cost_ids.filtered(lambda row, t=branch_type: row.type_id == t)
            self.assertEqual([round(value, 2) for value in rows.mapped("amount")], [amount] * count)
        self.assertAlmostEqual(run.branch_total_cost, 14 * 3000 + 23 * 2000 + 16 * 1000, places=2)
        self.assertAlmostEqual(run.total_object_cost, 6000.0, places=2)

    def test_ac17_closed_branch_and_reset(self):
        # FS-0412 AC-17: a closed branch (archived) does not count; a computed run keeps its count until it is reset
        types, run = self._network(2, 2, 2)
        types[0].branch_ids[0].active = False
        run.action_compute()
        self.assertEqual(run.branch_count, 5)
        types[1].branch_ids[0].active = False
        self.assertEqual((run.branch_count, len(run.branch_cost_ids)), (5, 5))
        run.action_reset_to_draft()
        self.assertEqual((run.branch_count, run.branch_total_cost, len(run.branch_cost_ids)), (0, 0.0, 0))

    def test_ac17_roles(self):
        # FS-0412 par. 3: the registry of the branches is configuration: the Controller writes it, the Analyst reads it
        types, _run = self._network(1, 1, 1)
        self.assertEqual(len(types.with_user(self.analyst).branch_ids), 3)
        with self.assertRaises(AccessError):
            types[0].branch_ids.with_user(self.analyst).write({"name": "Mine"})

    def test_ac17_query_count(self):
        # access cost: a large network: 300 branches are written together, as 3
        small = self._network(1, 1, 1)[1]
        few = self._count_queries(small.action_compute)
        # every resource of a version takes part in its runs (lot A4): the first network leaves before the second is computed
        self.model.resource_ids.active = False
        big = self._network(100, 100, 100)[1]
        many = self._count_queries(big.action_compute)
        self.assertEqual(big.branch_count, 300)
        self.assertLessEqual(many, few + 5)
