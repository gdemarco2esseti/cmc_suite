"""FS-0111 §7 / §10 / §11 - DL-113 .. DL-116 (lot D1): the perimeter of the Responsible of center.

CONTRACT: see ``f2_01k_common``. Here:
- perimeter = centers with ``cmc_manager_id`` = user + centers of the responsibility centers he owns + their
  sub-centers when ``res.company.cmc_perimeter_subcenters`` (default True); the CURRENT manager, with all the history;
- record rules (group_cmc_responsible) on ``account.analytic.line``: (no center) OR center (first in plan order,
  RN-003) in perimeter; on ``account.analytic.account``: not a center OR in perimeter; lists filter silently;
- a refused direct access says "You have no access to the data of center <code>" (DL-116);
- the rule cache is cleared when an input of the perimeter changes (AC-04);
- the Responsible reads the run register / snapshots of CONFIRMED runs only (DL-115); writes the manual measures of
  his own centers only (AC-08);
- cost of access: the perimeter rule on a table that grows with use (analytic lines) costs a number of queries that
  does not depend on the number of lines nor on the number of sub-centers of a level.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from .f2_01k_common import (
    ALL_OCT,
    CENTER_MSG,
    MANAGER_FIELD,
    MON_OCT,
    MON_SEP,
    NEUTRAL,
    OCT_DAY,
    OCT_FROM,
    OCT_TO,
    PERIMETER_CENTERS,
    SUBCENTERS,
    F201kMixin,
)

OCT_DOMAIN = [("date", ">=", OCT_FROM), ("date", "<=", OCT_TO)]


@tagged("post_install", "-at_install")
class TestF201kPerimeter(F201kMixin, TransactionCase):
    """FS-0111 US-01: each Responsible sees his own numbers, and only those."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KR")

    def _accounts_seen(self, user):
        self.env.invalidate_all()
        return self.env(user=user, su=False)["account.analytic.account"].search([("company_id", "=", self.company.id)])

    def _centers_seen(self, user):
        # only the centers: the neutral GEN account and the internal project account hr_timesheet creates for the
        # company are not centers and stay visible to everybody (rule: not a center OR in perimeter)
        return self._accounts_seen(user).filtered("cmc_center_type")

    def _oct_centers(self, user):
        # the centers of the October lines he sees: the neutral GEN line has no center and is visible to all
        # (test_line_without_center_is_visible), so it is left out here
        return self._f2k_lines(user, OCT_DOMAIN).mapped("account_id").filtered("cmc_center_type")

    # ---- perimeter computed on the user (§5.4, §7.1 #1-2) ------------------------------------------

    def test_perimeter_of_center_manager(self):
        # §7.1 #1: Bianchi manager of MON -> perimeter MON
        self._f2k_require(MANAGER_FIELD, PERIMETER_CENTERS)
        self.assertEqual(self.bianchi.cmc_perimeter_center_ids, self.mon)

    def test_perimeter_of_responsibility_owner(self):
        # §7.1 #2: Gialli owner of RESP-PROD -> MON, VER, MAN, MAG
        self._f2k_require(PERIMETER_CENTERS)
        self.assertEqual(self.gialli.cmc_perimeter_center_ids, self.centers)

    def test_perimeter_shown_on_the_user_form(self):
        # §5.4: «Perimetro calcolato», read-only, on the user form
        self._f2k_require(PERIMETER_CENTERS)
        field = self.env["res.users"]._fields["cmc_perimeter_center_ids"]
        self.assertFalse(field.store)
        self.assertTrue(field.readonly)
        # the full user form, not the simplified create dialog base.view_users_simple_form (priority 1)
        arch = self.env["res.users"].get_views([(self.env.ref("base.view_users_form").id, "form")])["views"]["form"]["arch"]
        self.assertIn('name="cmc_perimeter_center_ids"', arch)

    # ---- AC-01 / AC-02 -----------------------------------------------------------------------------

    def test_ac01_manager_sees_only_his_center(self):
        # AC-01: Bianchi sees only MON with 59,000.00 in October 2026
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._oct_centers(self.bianchi), self.mon)
        self.assertAlmostEqual(self._f2k_total(self.bianchi, OCT_DOMAIN + [("account_id", "in", self.centers.ids)]), MON_OCT, places=2)

    def test_ac01_manager_sees_only_his_center_in_the_center_list(self):
        # AC-01: «nessun altro centro» in the tree of the centers; accounts that are not centers stay visible
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._centers_seen(self.bianchi), self.mon)
        self.assertIn(self.neutral, self._accounts_seen(self.bianchi), "an account that is not a center stays visible")

    def test_ac02_owner_sees_the_four_centers(self):
        # AC-02: Gialli sees MON, VER, MAN, MAG and 115,000.00
        self.assertEqual(self._oct_centers(self.gialli), self.centers)
        self.assertAlmostEqual(self._f2k_total(self.gialli, OCT_DOMAIN + [("account_id", "in", self.centers.ids)]), ALL_OCT, places=2)
        self.assertEqual(self._centers_seen(self.gialli), self.centers)
        self.assertIn(self.neutral, self._accounts_seen(self.gialli))

    def test_responsible_without_perimeter_sees_no_center(self):
        # DL-113: Costa manages nothing (yet): no center line, no center
        self.assertFalse(self._f2k_lines(self.costa, [("account_id", "in", self.centers.ids)]))
        self.assertFalse(self._centers_seen(self.costa))
        self.assertIn(self.neutral, self._accounts_seen(self.costa))

    # ---- AC-03 direct access -----------------------------------------------------------------------

    def test_ac03_direct_link_to_a_line_of_another_center(self):
        # AC-03: Bianchi opens a line of VER -> «Non hai accesso ai dati del centro VER»
        self._f2k_require(MANAGER_FIELD)
        line = self.oct_lines.filtered(lambda line: line.account_id == self.ver)
        with self.assertRaisesRegex(UserError, CENTER_MSG % "VER"):  # AccessError is a UserError
            line.with_user(self.bianchi).read(["amount"])

    def test_ac03_direct_link_to_another_center(self):
        # AC-03 / DL-116: the same on the form of the center
        self._f2k_require(MANAGER_FIELD)
        with self.assertRaisesRegex(UserError, CENTER_MSG % "VER"):
            self.ver.with_user(self.bianchi).read(["name"])

    def test_ac03_own_line_readable(self):
        # AC-03 (positive side): his own line opens
        self._f2k_require(MANAGER_FIELD)
        line = self.oct_lines.filtered(lambda line: line.account_id == self.mon)[:1]
        self.assertEqual(line.with_user(self.bianchi).read(["amount"])[0]["amount"], line.amount)

    def test_responsible_cannot_change_a_line(self):
        # FS-0111 §3: «P» = reads in the perimeter, never writes the lines
        self._f2k_require(MANAGER_FIELD)
        line = self.oct_lines.filtered(lambda line: line.account_id == self.mon)[:1]
        self.assertTrue(self._f2k_lines(self.bianchi, [("id", "=", line.id)]), "precondition: he reads it")
        with self.assertRaises(UserError):  # AccessError is a UserError
            line.with_user(self.bianchi).write({"amount": -1.0})

    # ---- AC-04 change of manager -------------------------------------------------------------------

    def test_ac04_new_manager_sees_the_history_old_one_does_not(self):
        # AC-04: from 01/11/2026 MON goes to Costa: Costa sees October and September, Bianchi no more (rule cache)
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._oct_centers(self.bianchi), self.mon, "precondition: Bianchi sees MON (cache warm)")
        self.assertFalse(self._f2k_lines(self.costa, [("account_id", "=", self.mon.id)]), "precondition")
        self.mon.cmc_manager_id = self.costa
        self.assertAlmostEqual(self._f2k_total(self.costa, OCT_DOMAIN + [("account_id", "=", self.mon.id)]), MON_OCT, places=2)
        self.assertIn(self.mon_sep, self._f2k_lines(self.costa), "the whole history, September too")
        self.assertFalse(self._f2k_lines(self.bianchi, [("account_id", "=", self.mon.id)]))
        self.assertNotIn(self.mon, self._centers_seen(self.bianchi))

    def test_ac04_responsibility_owner_change(self):
        # DL-113: the owner of RESP-PROD changes -> the perimeter follows (rule cache)
        self.assertEqual(self._oct_centers(self.gialli), self.centers, "precondition (cache warm)")
        self.resp_prod.owner_id = self.costa
        self.assertFalse(self._f2k_lines(self.gialli, [("account_id", "in", self.centers.ids)]))
        self.assertEqual(self._oct_centers(self.costa), self.centers)

    def test_ac04_responsibility_centers_change(self):
        # DL-113: MAG leaves RESP-PROD -> Gialli no more sees MAG (rule cache)
        self.assertEqual(self._oct_centers(self.gialli), self.centers, "precondition (cache warm)")
        self.resp_prod.center_ids = [(3, self.mag.id)]
        self.assertEqual(self._oct_centers(self.gialli), self.mon | self.ver | self.man)

    # ---- sub-centers (§6 «Il responsabile vede i sottocentri») -------------------------------------

    def test_subcenters_seen_by_default(self):
        # DL-113: default yes: Bianchi sees MON-A, sub-center of MON, created after his first look (rule cache)
        self._f2k_require(MANAGER_FIELD, SUBCENTERS)
        self.assertTrue(self.company.cmc_perimeter_subcenters, "default True")
        self._oct_centers(self.bianchi)
        sub = self._f2k_center("MON-A", parent=self.mon)
        line = self._f2k_cost(sub, 1000.0, OCT_DAY)
        self.assertIn(line, self._f2k_lines(self.bianchi))
        self.assertIn(sub, self._centers_seen(self.bianchi))

    def test_subcenters_hidden_when_the_company_says_no(self):
        # DL-113: the setting off -> only the centers he manages
        self._f2k_require(MANAGER_FIELD, SUBCENTERS)
        sub = self._f2k_center("MON-A", parent=self.mon)
        line = self._f2k_cost(sub, 1000.0, OCT_DAY)
        self.assertIn(line, self._f2k_lines(self.bianchi), "precondition: on by default (cache warm)")
        self.company.cmc_perimeter_subcenters = False
        self.assertNotIn(line, self._f2k_lines(self.bianchi))
        self.assertEqual(self._oct_centers(self.bianchi), self.mon)

    def test_center_moved_under_mon_enters_the_perimeter(self):
        # DL-113: cmc_parent_id is an input of the perimeter (rule cache)
        self._f2k_require(MANAGER_FIELD)
        other = self._f2k_center("MON-B")
        line = self._f2k_cost(other, 300.0, OCT_DAY)
        self.assertNotIn(line, self._f2k_lines(self.bianchi), "precondition (cache warm)")
        other.cmc_parent_id = self.mon
        self.assertIn(line, self._f2k_lines(self.bianchi))

    # ---- neutral branch and two centers (DL-114) ---------------------------------------------------

    def test_line_without_center_is_visible(self):
        # DL-114: (no center and no job) is the neutral branch: visible to every Responsible
        self._f2k_require(MANAGER_FIELD)
        lines = self._f2k_lines(self.bianchi)
        self.assertIn(self.neutral_line, lines)
        self.assertAlmostEqual(-sum((lines & self.neutral_line).mapped("amount")), NEUTRAL, places=2)

    def test_line_with_two_centers_belongs_to_the_first(self):
        # DL-114 / RN-003: MON in the first plan column, VER2 in a second plan: the line is MON's only
        self._f2k_require(MANAGER_FIELD)
        roots = self.env["account.analytic.plan"].search([("parent_id", "=", False)])
        plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or self.env["account.analytic.plan"].create(
            {"name": "F2KR alt plan"}
        )
        ver2 = self._f2k_center("VER2", plan=plan_alt)
        self._f2k_set_manager(ver2, self.verdi)
        line = self._f2k_cost(self.mon, 250.0, OCT_DAY)
        line[plan_alt._column_name()] = ver2
        self.assertEqual(line.cmc_center_id, self.mon, "precondition: first center MON")
        self.assertIn(line, self._f2k_lines(self.bianchi))
        self.assertNotIn(line, self._f2k_lines(self.verdi))

    # ---- results only confirmed (DL-115) -----------------------------------------------------------

    def _closing(self, confirm=False):
        run = self.env["cmc.closing.run"].create(
            {"name": "F2KR closing", "date_from": OCT_FROM, "date_to": OCT_TO, "company_id": self.company.id, "method": "direct"}
        )
        run.with_user(self.analyst).action_compute()
        if confirm:
            run.with_user(self.controller).action_cmc_confirm()
        return self.env["cmc.run.register"].search([("res_model", "=", run._name), ("res_id", "=", run.id)])

    def test_responsible_reads_only_confirmed_registers(self):
        # FS-0111 §3: «P (confermate)»: the confirmed run is listed, the computed one is not
        confirmed = self._closing(confirm=True)
        computed = self._closing()
        self.assertRecordValues(confirmed | computed, [{"state": "confirmed"}, {"state": "done"}])
        Register = self.env(user=self.gialli, su=False)["cmc.run.register"]
        self.assertEqual(Register.search([("id", "in", (confirmed | computed).ids)]), confirmed)
        with self.assertRaises(UserError):  # AccessError is a UserError
            computed.with_user(self.gialli).read(["state"])

    def test_responsible_reads_only_confirmed_snapshots(self):
        # DL-115: the input snapshot of a computed run is closed as its register
        confirmed = self._closing(confirm=True)
        computed = self._closing()
        snapshots = (confirmed | computed).snapshot_ids
        self.assertTrue(computed.snapshot_ids, "precondition: the computed run has a snapshot")
        Snapshot = self.env(user=self.gialli, su=False)["cmc.run.snapshot"]
        self.assertEqual(Snapshot.search([("id", "in", snapshots.ids)]), confirmed.snapshot_ids.filtered(lambda row: row.center_id in self.centers))

    def test_responsible_reads_only_the_snapshot_rows_of_his_centers(self):
        # DL-290 corrects DL-115: the confirmed snapshot holds the costs of every center, the perimeter still applies
        confirmed = self._closing(confirm=True)
        self.assertGreater(len(confirmed.snapshot_ids.center_id), 1, "precondition: more centers than his")
        self.env.invalidate_all()
        mine = self.env(user=self.bianchi, su=False)["cmc.run.register"].browse(confirmed.id)
        self.assertEqual(mine.snapshot_ids.center_id, self.mon)
        for fname in ("snapshot_total", "input_delta"):
            with self.subTest(field=fname):
                self.assertNotIn(fname, mine.fields_get())
                with self.assertRaises(AccessError):
                    mine.read([fname])
        self.assertTrue(mine.read(["state", "upstream_changed"]))

    def test_direction_reads_the_whole_confirmed_snapshot(self):
        confirmed = self._closing(confirm=True)
        computed = self._closing()
        direction = new_test_user(
            self.env, login="audit_direction", groups="base.group_user,cmc_base.group_cmc_direction",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        self.env.invalidate_all()
        env = self.env(user=direction, su=False)
        self.assertEqual(env["cmc.run.snapshot"].search([("id", "in", (confirmed | computed).snapshot_ids.ids)]), confirmed.snapshot_ids)
        self.assertEqual(env["cmc.run.register"].browse(confirmed.id).snapshot_total, confirmed.snapshot_total)
        self.assertEqual(env["cmc.run.register"].browse(confirmed.id).input_delta, 0.0)

    # ---- AC-08 manual measures ---------------------------------------------------------------------

    def _measure(self, user, center):
        driver = self.env["cmc.cost.driver"].search([("code", "=", "F2KRM2")]) or self.env["cmc.cost.driver"].create(
            {"name": "F2KR m2", "code": "F2KRM2", "company_id": self.company.id}
        )
        return self.env(user=user, su=False)["cmc.measure.quantity"].create({
            "driver_id": driver.id, "center_id": center.id, "date": OCT_FROM, "quantity": 1200.0, "company_id": self.company.id,
            "note": "Floor plan",
        })

    def test_ac08_responsible_enters_the_measure_of_his_center(self):
        # AC-08: Neri, manager of MAG, saves the m2 of MAG
        self._f2k_require(MANAGER_FIELD)
        measure = self._measure(self.neri, self.mag)
        self.assertRecordValues(measure.sudo(), [{"center_id": self.mag.id, "quantity": 1200.0}])
        measure.with_user(self.neri).write({"quantity": 1250.0})
        self.assertEqual(measure.sudo().quantity, 1250.0)

    def test_ac08_measure_of_another_center_refused(self):
        # AC-08: the m2 of VER -> «Non hai accesso ai dati del centro VER»
        self._f2k_require(MANAGER_FIELD)
        with self.assertRaisesRegex(UserError, CENTER_MSG % "VER"):
            self._measure(self.neri, self.ver)

    def test_ac08_measure_without_source_on_another_center_reveals_nothing(self):
        # the missing source is refused before the perimeter: the message must say nothing about the center
        self._f2k_require(MANAGER_FIELD)
        driver = self.env["cmc.cost.driver"].create({"name": "F2KR kg", "code": "F2KRKG", "company_id": self.company.id})
        with self.env.cr.savepoint(), self.assertRaises(UserError) as error:
            self.env(user=self.neri, su=False)["cmc.measure.quantity"].create({
                "driver_id": driver.id, "center_id": self.ver.id, "date": OCT_FROM, "quantity": 1.0, "company_id": self.company.id,
            })
        self.assertEqual(str(error.exception), "Indicate the source of the data (e.g. floor plan, meter reading).")

    # ---- cost of access (unbounded table: analytic lines) -----------------------------------------

    def _bianchi_list(self):
        Line = self.env(user=self.bianchi, su=False)["account.analytic.line"]
        Line.search([("company_id", "=", self.company.id)], limit=80)
        Line._read_group([("company_id", "=", self.company.id)], ["account_id"], ["amount:sum"])

    def test_perimeter_cost_does_not_grow_with_the_lines(self):
        # cost of access: the list of Bianchi with 7 lines and with 600 more costs the same number of queries
        self._f2k_require(MANAGER_FIELD)
        self._bianchi_list()  # warm the rule cache
        small = self._f2k_queries(self._bianchi_list)
        vals = [{"name": "F2KR vol", "account_id": center.id, "amount": -1.0, "date": OCT_DAY, "company_id": self.company.id,
                 "cmc_behavior": "fixed"} for center in (self.mon, self.ver) for _i in range(300)]
        self.env["account.analytic.line"].create(vals)
        self._bianchi_list()
        large = self._f2k_queries(self._bianchi_list)
        self.assertEqual(large, small, "the perimeter costs queries per line")

    def test_perimeter_cost_does_not_grow_with_the_subcenters(self):
        # cost of access: the perimeter of a manager with 2 or 40 sub-centers on one level costs the same (cold cache)
        self._f2k_require(MANAGER_FIELD)
        for i in range(2):
            self._f2k_center("MON-S%02d" % i, parent=self.mon)

        def cold():
            self.env.registry.clear_cache()
            self._bianchi_list()

        # one-off warm-up (group ids, env.companies of a fresh env) that clear_cache does not reset: paid once
        # here so that both measurements below differ only by the cold rule domain and the number of sub-centers
        self._bianchi_list()
        few = self._f2k_queries(cold)
        for i in range(2, 40):
            self._f2k_center("MON-S%02d" % i, parent=self.mon)
        many = self._f2k_queries(cold)
        self.assertEqual(many, few, "the perimeter costs queries per sub-center")
