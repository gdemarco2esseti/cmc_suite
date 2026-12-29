"""RN-135 / RN-136a (DL-225) and the Evaluate Quantity button."""

from ast import literal_eval

from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import OCT_DAY, OCT_FROM, F201kMixin

ONLY_ANALYST = "Only the Analyst"


@tagged("post_install", "-at_install")
class TestF201kRonin16(F201kMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2K16")
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "F2K16 m2", "code": "F2K16M2", "company_id": cls.company.id})

    def _fact(self, center, origin="manual", quantity=100.0):
        fact = self.env["cmc.measure.quantity"].create({
            "driver_id": self.driver.id, "center_id": center.id, "date": OCT_FROM, "quantity": quantity, "origin": origin,
            "note": "Floor plan", "company_id": self.company.id,
        })
        fact.write({"quantity": quantity + 1})
        return fact

    def test_responsible_reads_the_form_of_his_measure_with_its_history(self):
        fact = self._fact(self.mag)
        _arch, spec = self._f2k_form(self.neri, "cmc.measure.quantity")
        self.assertIn("history_ids", spec)
        [values] = fact.with_user(self.neri).web_read(spec)
        self.assertEqual(len(values["history_ids"]), 1)

    def test_history_of_another_center_hidden(self):
        mine, other = self._fact(self.mag), self._fact(self.ver)
        History = self.env(user=self.neri, su=False)["cmc.measure.quantity.history"]
        found = History.search([("measure_id", "in", (mine + other).ids)])
        self.assertEqual(found.measure_id.ids, mine.ids)
        Direction = self.env(user=self.direction, su=False)["cmc.measure.quantity.history"]
        self.assertEqual(Direction.search_count([("measure_id", "in", (mine + other).ids)]), 2)

    def test_responsible_cannot_change_an_automatic_measure(self):
        fact = self._fact(self.mag, origin="automatic").with_user(self.neri)
        for vals in ({"quantity": 5.0}, {"origin": "manual", "note": "mine"}, {"note": "mine"}):
            with self.env.cr.savepoint(), self.assertRaisesRegex(UserError, ONLY_ANALYST):
                fact.write(vals)
        with self.env.cr.savepoint(), self.assertRaisesRegex(UserError, ONLY_ANALYST):
            self.env(user=self.neri, su=False)["cmc.measure.quantity"].create({
                "driver_id": self.driver.id, "center_id": self.mag.id, "date": OCT_DAY.replace(month=11, day=1),
                "quantity": 1.0, "origin": "automatic", "company_id": self.company.id,
            })
        fact.with_user(self.analyst).write({"origin": "manual", "note": "converted"})
        self.assertEqual(fact.sudo().origin, "manual")

    def test_responsible_has_a_menu_to_his_measures(self):
        menu = self.env.ref("cmc_base.menu_cmc_measure_quantity_responsible")
        visible = self.env["ir.ui.menu"].with_user(self.neri)._visible_menu_ids()
        self.assertIn(menu.id, visible)
        self.assertEqual(menu.action, self.env.ref("cmc_base.action_cmc_measure_quantity"))

    def test_group_nature_report_reads_the_cost_base(self):
        element = self.env["cmc.cost.element"].create(
            {"name": "F2K16 figurativo", "code": "N.FIG.16", "company_id": self.company.id, "cmc_kind": "figurative"}
        )
        figurative = self._f2k_cost(self.mon, 7.0, OCT_DAY, cmc_cost_element_id=element.id)
        real = self._f2k_cost(self.mon, 8.0, OCT_DAY)
        action = self.env.ref("cmc_base.action_cmc_group_nature_costs")
        domain = Domain(literal_eval(action.domain))
        found = self.env["account.analytic.line"].search(domain & Domain("id", "in", (figurative + real).ids))
        self.assertEqual(found, real)
        for user, shown in ((self.direction, True), (self.neri, False)):
            visible = self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
            self.assertEqual(self.env.ref("cmc_base.menu_cmc_group_nature_costs").id in visible, shown, user.login)

    def test_evaluate_quantity_button_is_for_cdg_users(self):
        for user, shown in ((self.direction, False), (self.analyst, True)):
            arch, _spec = self._f2k_form(user, "cmc.cost.function")
            self.assertEqual(bool(arch.xpath("//button[@name='action_cmc_evaluate_quantity']")), shown, user.login)
