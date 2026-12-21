"""Lot D1, ronin round 15 - DL-121 / RN-041: the Direction opens and computes the reconciliation statement, nothing else transient."""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import DIRECTION

from . import test_f2_01h_statement as statement_tests
from .f2_01b_common import OCT, F201bCommon


@tagged("post_install", "-at_install")
class TestF201kRonin15Statement(F201bCommon):
    _october = statement_tests.TestF201hStatement._october

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self.direction = new_test_user(
            self.env, login="f2k_r15_direction", name="F2K R15 Direzione", groups="base.group_user,%s" % DIRECTION,
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)],
        )

    def test_rn041_statement_menu_is_visible(self):
        menu = self.env.ref("cmc_account.menu_cmc_coge_statement")
        self.assertIn(menu.id, self.env["ir.ui.menu"].with_user(self.direction)._visible_menu_ids())

    def test_rn041_direction_computes_the_statement_with_figures(self):
        self._october()
        statement = self.env["cmc.coge.statement"].with_user(self.direction).create({
            "company_id": self.company.id, "date_from": OCT, "date_to": OCT.replace(day=31),
        })
        statement.action_compute()
        statement.action_compute()  # the second run unlinks the rows it built
        ledger = statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == "A")
        self.assertEqual(round(sum(ledger.mapped("amount")), 2), 288500.00)

    def test_rn041_other_transients_stay_closed(self):
        for model in ("cmc.data.check.wizard", "cmc.reclassify.wizard", "cmc.cost.function.evaluate"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                self.env[model].with_user(self.direction).check_access("create")


@tagged("post_install", "-at_install")
class TestF201kCentreForm(F201bCommon):
    """DL-123: a CdG profile without accounting rights opens a cost centre (the core invoice counters are hidden)."""

    def test_direction_opens_a_centre_form(self):
        centre = self.env["account.analytic.account"].search(
            [("cmc_center_type", "!=", False), ("company_id", "in", [self.company.id, False])], limit=1
        )
        self.assertTrue(centre, "fixture: a cost centre")
        direction = new_test_user(
            self.env, login="f2k_r15_centre_direction", name="F2K Centre Direzione", groups="base.group_user,%s" % DIRECTION,
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)],
        )
        Centre = self.env["account.analytic.account"].with_user(direction)
        views = Centre.get_views([(False, "form")])
        view = views["views"]["form"]
        self.assertNotIn('name="invoice_count"', view["arch"])
        self.assertNotIn('name="vendor_bill_count"', view["arch"])
        # the web client asks only for the fields left in the arch after the groups are applied
        fields = views["models"]["account.analytic.account"]["fields"]
        spec = {
            name: {} for name, field in fields.items()
            if field.get("type") not in ("one2many", "many2many") and 'name="%s"' % name in view["arch"]
        }
        record = Centre.browse(centre.id).web_read(spec)
        self.assertEqual(record[0]["id"], centre.id)
