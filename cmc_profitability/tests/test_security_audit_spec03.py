"""Security audit of spec 03: perimeter per company (W5) and caution label (W7), acting as the role."""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from .h4_common import H4Case

MODELS = ("cmc.profit.customer", "cmc.profit.channel", "cmc.profit.area", "cmc.profit.agent")


@tagged("post_install", "-at_install")
class TestAuditProfitability(H4Case):
    def _perimeter(self, company):
        return self.env["cmc.responsibility.center"].with_context(allowed_company_ids=company.ids).create({
            "name": "Audit %s" % company.name, "owner_id": self.responsible.id, "company_id": company.id,
            "profit_channel_ids": [Command.set(self.ecommerce.ids)], "profit_country_ids": [Command.set(self.italy.ids)],
            "profit_state_ids": [Command.set(self.rome.ids)], "profit_salesperson_ids": [Command.set(self.salesperson_1.ids)],
        })

    def _seen_in_both(self, run):
        self.env.invalidate_all()
        env = self.env(user=self.responsible, su=False, context={"allowed_company_ids": (self.company | self.company_b).ids})
        return {model: len(env[model].search([("run_id", "=", run.id)])) for model in MODELS}

    def test_w5_the_perimeter_of_a_company_does_not_open_another(self):
        run = self._h4_run()
        self.responsible.company_ids = [Command.link(self.company_b.id)]
        self._perimeter(self.company_b)
        self.assertEqual(self._seen_in_both(run), dict.fromkeys(MODELS, 0))
        own = self._perimeter(self.company)
        self.assertTrue(all(self._seen_in_both(run).values()))
        own.active = False
        self.assertEqual(self._seen_in_both(run), dict.fromkeys(MODELS, 0))

    def test_w7_label_closed_to_portal_and_to_plain_users(self):
        partner = self.partners["C5"]
        partner.cmc_caution_label = "new"
        portal = new_test_user(self.env, login="audit_portal", groups="base.group_portal")
        plain = self._h4_user("audit_plain", "base.group_partner_manager")
        for user in (portal, plain):
            with self.subTest(user=user.login):
                self.env.invalidate_all()
                with self.assertRaises(AccessError):
                    partner.with_user(user).read(["cmc_caution_label"])
        self.assertEqual(partner.with_user(self.responsible).cmc_caution_label, "new")

    def test_w7_label_not_set_through_the_context(self):
        plain = self._h4_user("audit_contacts", "base.group_partner_manager")
        Partner = self.env["res.partner"].with_user(plain)
        with self.assertRaises(AccessError):
            Partner.with_context(default_cmc_caution_label="strategic").create({"name": "Audit"})
        self.assertTrue(Partner.create({"name": "Audit plain"}))
