"""FS-0111 §3 / DL-112 / DL-117 (lot D1) - the profiles: group chain, Direction read-only, run commands by profile.

CONTRACT: see ``f2_01k_common``. Here:
- chain responsible < direction < user < manager (implied); accountant and project manager outside the chain;
- Direction reads every CdG model the Analyst reads (ACL 1,0,0,0), writes none (except the models the Responsible
  himself may write, i.e. the manual measures, restricted by the perimeter rule - Direction has no perimeter);
- Direction sees the whole company (it lifts the perimeter rules, as the 8 «all» rules moved to it);
- AC-07: Compute / Reset to Draft -> group_cmc_user, Confirm / Reopen -> group_cmc_manager on every run form; Direction
  reads the run register but has none of the commands and every command call is refused;
- the menus Direction reaches (ACTIONS_DIRECTION): the read menus of the Analyst, no wizard that writes, no Configuration.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import ALL_OCT, DIRECTION, OCT_FROM, OCT_TO, F201kMixin

RUN_BUTTONS = ("action_compute", "action_reset_to_draft", "action_cmc_confirm", "action_cmc_unconfirm",
               "action_confirm", "action_unconfirm")

# AC-07 / DL-117: what Direction must reach from the menu (read menus) ...
DIRECTION_MUST_REACH = {
    "cmc_base.action_cmc_run_register",
    "cmc_base.action_cmc_control_period",
    "cmc_base.action_cmc_center_cost_report",
    "cmc_base.action_cmc_cost_center",
    "cmc_base.action_cmc_analytic_lines",
    "cmc_base.action_cmc_plan_version",
    "cmc_base.action_cmc_closing_run",
    "cmc_base.action_cmc_cost_analysis",
    "cmc_base.action_cmc_responsibility_center",
}
# ... and what it must not reach: wizards that write, and the Configuration of the Controller
DIRECTION_MUST_NOT_REACH = {
    "cmc_base.action_cmc_data_check_wizard",
    "cmc_account.action_cmc_reclassify",
    "cmc_base.action_cmc_setup_guide",
    "cmc_base.action_cmc_cost_driver",
    "cmc_base.action_cmc_cost_function",
    "cmc_account.action_cmc_classification_rule",
}


@tagged("post_install", "-at_install")
class TestF201kProfiles(F201kMixin, TransactionCase):
    """FS-0111 US-03: each profile does what the matrix says, and Direction looks without touching."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KP")

    def _group(self, xmlid):
        return self.env.ref(xmlid, raise_if_not_found=False)

    def _cmc_models(self):
        """Non-transient models declared by a cmc_* module."""
        names = self.env["ir.model"].sudo().search([("transient", "=", False)]).filtered(
            lambda m: any(module.startswith("cmc_") for module in (m.modules or "").split(", "))
        ).mapped("model")
        return [name for name in names if name in self.env and not self.env[name]._abstract]

    def _acl(self, user, model, mode):
        return self.env["ir.model.access"].with_user(user).check(model, mode, raise_exception=False)

    def _closing(self, confirm=False):
        run = self.env["cmc.closing.run"].create(
            {"name": "F2KP closing", "date_from": OCT_FROM, "date_to": OCT_TO, "company_id": self.company.id, "method": "direct"}
        )
        run.with_user(self.analyst).action_compute()
        if confirm:
            run.with_user(self.controller).action_cmc_confirm()
        return run

    def _register(self, run):
        return self.env["cmc.run.register"].search([("res_model", "=", run._name), ("res_id", "=", run.id)])

    # ---- group chain (DL-112) ----------------------------------------------------------------------

    def test_direction_group_chain(self):
        # DL-112: responsible < direction < user < manager
        self._f2k_require(DIRECTION)
        direction = self._group(DIRECTION)
        self.assertIn(direction, self.env.ref("cmc_base.group_cmc_user").all_implied_ids)
        self.assertIn(direction, self.env.ref("cmc_base.group_cmc_manager").all_implied_ids)
        self.assertIn(self.env.ref("cmc_base.group_cmc_responsible"), direction.all_implied_ids)
        self.assertNotIn(self.env.ref("cmc_base.group_cmc_user"), direction.all_implied_ids)
        self.assertTrue(self.analyst.has_group(DIRECTION))
        self.assertFalse(self.direction.has_group("cmc_base.group_cmc_user"))

    def test_direction_same_privilege_as_the_chain(self):
        # DL-112: one selection «Controllo di gestione» on the user form for the main chain
        self._f2k_require(DIRECTION)
        self.assertEqual(self._group(DIRECTION).privilege_id, self.env.ref("cmc_base.group_cmc_user").privilege_id)

    # ---- Direction reads, never writes (DL-117) ----------------------------------------------------

    def test_direction_reads_every_cdg_model_the_analyst_reads(self):
        # DL-117: «lettura su ogni model che l'Analista legge»
        self._f2k_require(DIRECTION)
        # DL-428: the single observed events are not for the Direction, which reads their aggregates only
        missing = [m for m in self._cmc_models() if self._acl(self.analyst, m, "read") and not self._acl(self.direction, m, "read")
                   and m != "cmc.abc.time.observation"]
        self.assertFalse(missing, "Direction cannot read: %s" % ", ".join(sorted(missing)))

    def test_direction_writes_no_cdg_model(self):
        # DL-117: «nessuna modifica»; the models the Responsible may write (measures, own perimeter) are checked
        # on the records below, not on the ACL
        self._f2k_require(DIRECTION)
        responsible = self.bianchi
        writable = []
        for model in self._cmc_models():
            for mode in ("create", "write", "unlink"):
                if self._acl(self.direction, model, mode) and not self._acl(responsible, model, mode):
                    writable.append("%s:%s" % (model, mode))
        self.assertFalse(writable, "Direction may change: %s" % ", ".join(sorted(writable)))

    def test_direction_cannot_change_centers_versions_periods(self):
        # FS-0111 §3: Direction «L» on centers, versions, periods; the read succeeds first (no false green)
        self._f2k_require(DIRECTION)
        env = self.env(user=self.direction, su=False)
        self.assertEqual(env["account.analytic.account"].search([("id", "in", self.centers.ids)]), self.centers)
        with self.assertRaises(AccessError):
            self.mon.with_user(self.direction).write({"name": "renamed"})
        with self.assertRaises(AccessError):
            env["cmc.plan.version"].create({"name": "F2KP V", "company_id": self.company.id, "date_from": OCT_FROM, "date_to": OCT_TO})
        with self.assertRaises(AccessError):
            env["cmc.control.period"].create({"company_id": self.company.id, "date": OCT_FROM})
        with self.assertRaises(AccessError):
            env["cmc.cost.driver"].create({"name": "F2KP d", "code": "F2KPD", "company_id": self.company.id})

    def test_direction_cannot_enter_a_measure(self):
        # DL-117: Direction has no perimeter: the measure ACL it inherits from the Responsible writes nothing
        self._f2k_require(DIRECTION)
        driver = self.env["cmc.cost.driver"].create({"name": "F2KP m2", "code": "F2KPM2", "company_id": self.company.id})
        with self.assertRaises(UserError):  # AccessError is a UserError
            self.env(user=self.direction, su=False)["cmc.measure.quantity"].create({
                "driver_id": driver.id, "center_id": self.mag.id, "date": OCT_FROM, "quantity": 100.0, "company_id": self.company.id,
            })

    def test_direction_sees_the_whole_company(self):
        # FS-0111 §3: «Vede tutti i report ... dell'azienda»: Direction lifts the perimeter (DL-117)
        self._f2k_require(DIRECTION)
        oct_dom = [("date", ">=", OCT_FROM), ("date", "<=", OCT_TO), ("account_id", "in", self.centers.ids)]
        self.assertAlmostEqual(self._f2k_total(self.direction, oct_dom), ALL_OCT, places=2)
        visible = self.env(user=self.direction, su=False)["account.analytic.account"].search([("id", "in", self.centers.ids)])
        self.assertEqual(visible, self.centers)

    # ---- AC-07 run commands ------------------------------------------------------------------------

    def test_ac07_direction_reads_the_register_without_commands(self):
        # AC-07: Direction sees the confirmed run in the register, and has no Confirm / Remove Confirmation
        self._f2k_require(DIRECTION)
        run = self._closing(confirm=True)
        register = self._register(run)
        Register = self.env(user=self.direction, su=False)["cmc.run.register"]
        self.assertEqual(Register.search([("id", "=", register.id)]), register)
        arch = Register.get_views([(False, "form")])["views"]["form"]["arch"]
        for button in ("action_confirm", "action_unconfirm"):
            self.assertNotIn('name="%s"' % button, arch)
        with self.assertRaises(UserError):  # AccessError is a UserError
            register.with_user(self.direction).action_unconfirm()
        self.assertTrue(run.cmc_confirmed)

    def test_ac07_direction_cannot_compute_confirm_reset(self):
        # AC-07: no Calcola / Conferma / Riporta in bozza; the run is read first (no false green)
        self._f2k_require(DIRECTION)
        draft = self.env["cmc.closing.run"].create(
            {"name": "F2KP draft", "date_from": OCT_FROM, "date_to": OCT_TO, "company_id": self.company.id, "method": "direct"}
        )
        done = self._closing()
        Run = self.env(user=self.direction, su=False)["cmc.closing.run"]
        self.assertEqual(Run.search([("id", "in", (draft | done).ids)]), draft | done)
        with self.assertRaises(AccessError):
            draft.with_user(self.direction).action_compute()
        with self.assertRaises(AccessError):
            done.with_user(self.direction).action_cmc_confirm()
        with self.assertRaises(AccessError):
            done.with_user(self.direction).action_reset_to_draft()
        self.assertRecordValues(draft | done, [{"state": "draft", "cmc_confirmed": False}, {"state": "done", "cmc_confirmed": False}])

    def test_ac07_run_forms_hide_commands_from_direction(self):
        # AC-07 / DL-117: on every run form (models of cmc.run.mixin) Direction gets none of the commands
        self._f2k_require(DIRECTION)
        mixin = type(self.env["cmc.run.mixin"])
        run_models = [
            name for name in self.env.registry
            if not self.env[name]._abstract and not self.env[name]._transient and issubclass(type(self.env[name]), mixin)
        ]
        self.assertIn("cmc.closing.run", run_models, "precondition: the closing run is a run")
        for name in run_models:
            with self.subTest(model=name):
                try:
                    arch = self.env(user=self.direction, su=False)[name].get_views([(False, "form")])["views"]["form"]["arch"]
                except AccessError as error:
                    self.fail("Direction cannot open the form of %s: %s" % (name, error))
                shown = [button for button in RUN_BUTTONS if 'name="%s"' % button in arch]
                self.assertFalse(shown, "%s shows %s to Direction" % (name, shown))

    def test_ac07_analyst_keeps_compute_and_reset(self):
        # AC-07 / DL-117: Compute and Reset stay with the Analyst (positive control of the test above)
        arch = self.env(user=self.analyst, su=False)["cmc.closing.run"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="action_compute"', arch)
        self.assertIn('name="action_reset_to_draft"', arch)
        group = self.env["ir.ui.view"].sudo().search([("model", "=", "cmc.closing.run"), ("type", "=", "form")])
        raw = "".join(group.mapped("arch_db"))
        self.assertRegex(raw, r'name="action_compute"[^>]*groups="cmc_base\.group_cmc_user"|groups="cmc_base\.group_cmc_user"[^>]*name="action_compute"')

    # ---- menus (ACTIONS_DIRECTION) -----------------------------------------------------------------

    def _reachable_actions(self, user):
        root = self.env.ref("cmc_base.menu_cmc_root")
        menus = self.env["ir.ui.menu"].with_user(user).load_menus(False)
        actions = set()
        if root.id not in menus:
            return actions

        def walk(menu_id):
            menu = menus[menu_id]
            if menu.get("action_id"):
                action = self.env[menu["action_model"]].browse(menu["action_id"])
                actions.add(action.get_external_id().get(action.id) or "%s,%s" % (action._name, action.id))
            for child_id in menu["children"]:
                walk(child_id)

        walk(root.id)
        return actions

    def test_direction_menus(self):
        # DL-117 / contract: read menus open to Direction; between the Responsible's and the Analyst's
        self._f2k_require(DIRECTION)
        reached = self._reachable_actions(self.direction)
        must = {x for x in DIRECTION_MUST_REACH if self.env.ref(x, raise_if_not_found=False)}
        must_not = {x for x in DIRECTION_MUST_NOT_REACH if self.env.ref(x, raise_if_not_found=False)}
        self.assertFalse(must - reached, "Direction does not reach: %s" % sorted(must - reached))
        self.assertFalse(must_not & reached, "Direction reaches: %s" % sorted(must_not & reached))
        self.assertLessEqual(self._reachable_actions(self.bianchi), reached, "Direction reaches what the Responsible reaches")
        self.assertLessEqual(reached, self._reachable_actions(self.analyst), "Direction reaches nothing the Analyst does not")
