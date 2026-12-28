"""Lot F10 in cmc_base, after the browser check: the one drill-down helper, the starter plan button, the result of the measure import, the
name of a behavior.

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after the browser check", points 1, 6 and 7. Fixed here where the contract
leaves it open:
- the helper ``account.analytic.line._cmc_open_lines_action(name, domain)`` gives explicit ``views`` (cost list first) and the context
  ``create: False``;
- the refresh after the load is the ``next`` of the notification (``soft_reload`` or ``reload``);
- the start date in the name of a behavior is in the format of the language of the user.
The Italian texts are read from the .po of the module, loaded with overwrite inside the test: an update without
``--i18n-overwrite`` does not replace a translation a database already has.
"""

from datetime import date

from odoo.tests.common import TransactionCase, tagged

from .e2_common import E2Mixin
from .f10_common import F10Mixin
from .f2_01_common import OCT, OCT_DAY


@tagged("post_install", "-at_install")
class TestF10Base(F10Mixin, E2Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("F10b")

    def _italian(self):
        self.env["res.lang"]._activate_lang("it_IT")
        self.env["ir.module.module"]._load_module_terms(["cmc_base"], ["it_IT"], overwrite=True)

    # ---- point 1: the drill-down ----------------------------------------------------------------------------------------

    def test_helper_opens_the_cost_list(self):
        """Point 1: the helper opens the lines of the domain in the cost list, with the name given."""
        line = self._f201_cost(300.0, OCT_DAY, center=self.mon)
        self._f201_cost(200.0, OCT_DAY, center=self.ver)
        action = self.env["account.analytic.line"].with_user(self.analyst)._cmc_open_lines_action(
            "F10 lines", [("cmc_center_id", "=", self.mon.id), ("company_id", "=", self.company.id)],
        )
        self.assertEqual(action["name"], "F10 lines")
        self._assert_cost_list(action, self.analyst)
        self.assertEqual(self._records(action, self.analyst), line)

    def test_quality_check_opens_the_cost_list(self):
        """Point 1: QC-13 (a line on an archived center) opens its line in the cost list, for the Analyst and the Controller."""
        closed = self.env["account.analytic.account"].create({
            "name": "F10 chiuso", "plan_id": self.plan.id, "company_id": self.company.id, "cmc_center_type": "final",
        })
        line = self._f201_cost(300.0, OCT_DAY, center=closed)
        closed.active = False
        period = self._f201_period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-13")
        self.assertEqual(result.state, "blocking", "precondition")
        for user in (self.analyst, self.manager):
            with self.subTest(user=user.login):
                action = result.with_user(user).action_open_lines()
                self._assert_cost_list(action, user)
                self.assertEqual(self._records(action, user), line)

    # ---- point 6: starter plan and import ---------------------------------------------------------------------------------

    def test_starter_plan_refreshes_the_list(self):
        """Point 6: the Controller loads the plan: the message, then the list reads the new natures."""
        action = self.env["cmc.cost.element"].with_user(self.manager).action_load_starter_plan([])
        self.assertEqual(action["tag"], "display_notification")
        following = action["params"].get("next") or {}
        self.assertEqual(following.get("type"), "ir.actions.client")
        self.assertIn(following.get("tag"), ("soft_reload", "reload"))

    def _import(self, **context):
        """One good row and one with an unknown center, imported by the Analyst: (wizard, action)."""
        wizard = self.env["cmc.measure.import"].with_user(self.analyst).with_context(**context).create({
            "company_id": self.company.id, "date": OCT, "filename": "f10.csv",
            "file": self._csv([(self.m2.code, "MON", 10, "F10"), (self.m2.code, "F10-NO", 20, "F10")]),
        })
        action = wizard.action_import()
        self.assertEqual((wizard.imported_count, wizard.rejected_count), (1, 1), "precondition")
        return wizard, action

    def _label(self, arch, name, **context):
        node = arch.xpath("//field[@name='%s']" % name)[0]
        description = self.env["cmc.measure.import"].with_user(self.analyst).with_context(**context).fields_get([name], ["string"])
        return node.get("string") or description[name]["string"]

    def test_import_result_title_and_labels(self):
        """Point 6: the result opens as a dialog «Import Measures» with «Rows imported» and «Rows rejected»."""
        wizard, action = self._import(lang="en_US")
        self.assertEqual((action["target"], action["res_id"]), ("new", wizard.id))
        self.assertEqual(action.get("name"), "Import Measures")
        arch = self._arch("cmc.measure.import", self.analyst, view_id=self.env.ref("cmc_base.view_cmc_measure_import_form").id)
        self.assertEqual(self._label(arch, "imported_count", lang="en_US"), "Rows imported")
        self.assertEqual(self._label(arch, "rejected_count", lang="en_US"), "Rows rejected")

    def test_import_in_italian(self):
        """Point 6: the button is «Importa», the title of the result «Importa misure», the two labels are translated."""
        self._italian()
        _wizard, action = self._import(lang="it_IT")
        self.assertEqual(action.get("name"), "Importa misure")
        arch = self._arch("cmc.measure.import", self.analyst, view_id=self.env.ref("cmc_base.view_cmc_measure_import_form").id, lang="it_IT")
        self.assertEqual(arch.xpath("//button[@name='action_import']")[0].get("string"), "Importa")
        for name in ("imported_count", "rejected_count"):
            self.assertRegex(self._label(arch, name, lang="it_IT"), "^Righe ")

    # ---- point 7: the name of a behavior ------------------------------------------------------------------------------------

    def _behaviors(self, count):
        natures = self.env["cmc.cost.element"].create([
            {"name": "F10 Natura %s" % index, "code": "F10N%s" % index, "company_id": self.company.id} for index in range(count)
        ])
        return self.env["cmc.cost.behavior"].create([
            {"element_id": nature.id, "behavior": "fixed", "date_from": OCT, "company_id": self.company.id} for nature in natures
        ])

    def test_behavior_name_is_nature_and_start_date(self):
        """Point 7: nature and start date, in the format of the user; two behaviors of one nature are told apart."""
        self._italian()
        first = self._behaviors(1)
        first.date_to = date(2026, 10, 31)
        second = first.copy({"date_from": date(2026, 11, 1), "date_to": False})
        for user in (self.analyst, self.manager):
            for lang, day in (("en_US", "10/01/2026"), ("it_IT", "01/10/2026")):
                with self.subTest(user=user.login, lang=lang):
                    name = first.with_user(user).with_context(lang=lang).display_name
                    self.assertIn("F10 Natura 0", name)
                    self.assertIn(day, name)
                    self.assertNotIn("cmc.cost.behavior", name)
        self.assertNotEqual(first.display_name, second.display_name)

    def test_behavior_not_saved_has_a_name(self):
        """Point 7: a behavior being typed, still empty, has no technical name and raises nothing."""
        name = self.env["cmc.cost.behavior"].with_user(self.manager).new({}).display_name
        self.assertNotIn("cmc.cost.behavior", name or "")

    def test_behavior_names_cost_the_same_queries(self):
        """NFR: the names of 20 behaviors cost the queries of 2 (+1)."""
        behaviors = self._behaviors(22).with_user(self.analyst)
        self.assertIn("F10 Natura", behaviors[0].display_name)
        few = self._count_queries(lambda: behaviors[:2].mapped("display_name"))
        many = self._count_queries(lambda: behaviors[2:].mapped("display_name"))
        self.assertLessEqual(many, few + 1)
